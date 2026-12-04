# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Shared fixtures for the app's tests.

The tax maths is exercised on *unsaved* documents: ERPNext's
``calculate_taxes_and_totals`` runs happily without a customer, an item or an
accounting ledger, which keeps these tests fast and free of chart-of-accounts
assumptions. Only ``test_sales_invoice`` inserts a real invoice.
"""

import contextlib

import frappe
from frappe.utils import flt

from transaction_base_tax.taxes.currency import get_tax_rounding_precision
from transaction_base_tax.taxes.rows import PURCHASE_DOCTYPES
from transaction_base_tax.taxes.policies import (
	POLICY_ROUND_TAX,
	SETTINGS_DOCTYPE,
	TRANSACTION_BASE,
	clear_cache,
)

DEFAULT_ITEM_AMOUNTS = (33.33, 33.33, 33.33)

_tax_account = None


def get_company():
	company = frappe.defaults.get_global_default("company") or frappe.db.get_value("Company", {}, "name")
	if not company:
		frappe.throw("These tests need at least one Company on the site.")
	return company


def get_tax_accounts(count=1):
	"""Return `count` distinct leaf Liability accounts usable as tax accounts.

	Distinct accounts matter: ERPNext applies the last row's rate to two rows that
	share an ``account_head``, which is not the behaviour under test here.
	"""
	company = get_company()
	names = frappe.get_all(
		"Account",
		filters={"company": company, "is_group": 0, "account_type": "Tax"},
		pluck="name",
		limit=max(count, 1),
	)
	if len(names) < count:
		names += [
			name
			for name in frappe.get_all(
				"Account",
				filters={"company": company, "is_group": 0, "root_type": "Liability"},
				pluck="name",
				limit=count,
			)
			if name not in names
		]

	if not names:
		frappe.throw("These tests need a leaf Liability account to use as a tax account.")

	while len(names) < count:
		names.append(names[0])

	global _tax_account
	_tax_account = names[0]
	return names[:count]


def get_tax_account():
	"""Return any leaf tax account, preferring one flagged as ``account_type`` Tax."""
	global _tax_account
	if _tax_account:
		return _tax_account
	return get_tax_accounts(1)[0]


@contextlib.contextmanager
def settings(**overrides):
	"""Temporarily configure the app and restore the previous settings after."""
	values = {
		"enabled": 1,
		"default_calculation_base": TRANSACTION_BASE,
		"net_total_policy": POLICY_ROUND_TAX,
		"net_total_search_window": 5,
		"move_actual_rows_to_end": 0,
		"reconcile_base_currency_rows": 0,
		"skip_single_item_and_tax_row": 0,
		"enable_debug": 0,
	}
	values.update(overrides)

	snapshot = {field: frappe.db.get_single_value(SETTINGS_DOCTYPE, field) for field in values}
	try:
		for field, value in values.items():
			frappe.db.set_single_value(SETTINGS_DOCTYPE, field, value)
		clear_cache()
		yield values
	finally:
		for field, value in snapshot.items():
			frappe.db.set_single_value(SETTINGS_DOCTYPE, field, value)
		clear_cache()


@contextlib.contextmanager
def applicable_document_types(*doctypes):
	"""Temporarily restrict the pass to `doctypes`.

	Clearing the table falls back to the settings default (``Sales Invoice``), so
	doctypes outside `doctypes` are excluded either way.
	"""
	settings_doc = frappe.get_single(SETTINGS_DOCTYPE)
	snapshot = [
		{"document_type": row.document_type, "enabled": row.enabled}
		for row in settings_doc.get("applicable_document_types") or []
	]

	def write(rows):
		# Re-read first: a test inside the block may have saved the singleton, which
		# would leave this stale instance with an outdated `modified`.
		settings_doc.reload()
		settings_doc.set("applicable_document_types", [])
		for row in rows:
			settings_doc.append("applicable_document_types", dict(row))
		settings_doc.flags.ignore_permissions = True
		settings_doc.save()
		clear_cache()

	try:
		write([{"document_type": doctype, "enabled": 1} for doctype in doctypes])
		yield
	finally:
		write(snapshot)


@contextlib.contextmanager
def currency_fraction(currency, value):
	"""Temporarily change a currency's smallest fraction (``1`` == no minor unit)."""
	previous = frappe.db.get_value("Currency", currency, "smallest_currency_fraction_value")
	try:
		frappe.db.set_value("Currency", currency, "smallest_currency_fraction_value", value)
		frappe.clear_cache()
		yield
	finally:
		frappe.db.set_value("Currency", currency, "smallest_currency_fraction_value", previous)
		frappe.clear_cache()


def tax_row(
	base=TRANSACTION_BASE,
	rate=5.0,
	charge_type="On Net Total",
	description=None,
	account=None,
	**kwargs,
):
	row = {
		"charge_type": charge_type,
		"account_head": account or get_tax_account(),
		"rate": rate,
		"description": description or f"{charge_type} {rate}",
		"custom_tax_calculation_base": base,
		# The ledger and the totals both ignore a tax row whose category is empty
		# (`make_tax_gl_entries` only posts `Total` / `Valuation*` rows), so the
		# fixtures mirror the field default instead of leaving it blank.
		"category": "Total",
	}
	row.update(kwargs)
	return row


def make_invoice(taxes, amounts=DEFAULT_ITEM_AMOUNTS, calculate=True, **kwargs):
	"""Build a Sales Invoice, run the calculator and return the document."""
	company = get_company()
	doc = frappe.new_doc("Sales Invoice")
	doc.company = company
	doc.customer = "_Transaction Base Tax Test Customer"
	doc.currency = kwargs.pop("currency", frappe.get_cached_value("Company", company, "default_currency"))
	doc.conversion_rate = kwargs.pop("conversion_rate", 1)
	doc.posting_date = kwargs.pop("posting_date", "2026-01-31")
	doc.due_date = doc.posting_date

	for fieldname, value in kwargs.items():
		doc.set(fieldname, value)

	for amount in amounts:
		doc.append("items", {"item_name": "Line", "qty": 1, "rate": amount})

	for tax in taxes:
		doc.append("taxes", tax)

	if calculate:
		doc.run_method("calculate_taxes_and_totals")

	return doc


def item_wise(doc, tax):
	"""Return the transient item-wise allocation records belonging to ``tax``."""
	return [rec for rec in getattr(doc, "_item_wise_tax_details", None) or [] if rec.get("tax") is tax]


def assert_invariants(case, doc):
	"""Assert every accounting identity the app guarantees for this document."""
	precision = get_tax_rounding_precision(doc)
	tolerance = (0.5 / (10 ** max(precision, 0))) + 1e-6

	case.assertAlmostEqual(
		flt(doc.net_total) + flt(doc.total_taxes_and_charges),
		flt(doc.grand_total),
		delta=tolerance,
		msg="net_total + total_taxes_and_charges must equal grand_total",
	)

	taxes_precision = doc.precision("tax_amount", "taxes")
	for tax in doc.taxes:
		allocated = flt(
			sum(flt(rec.get("amount")) for rec in item_wise(doc, tax)), taxes_precision
		)
		# A `Deduct` row is allocated with its sign while `tax_amount` stays
		# positive, exactly as ERPNext's own item-wise details do.
		expected = flt(tax.tax_amount, taxes_precision)
		if doc.doctype in PURCHASE_DOCTYPES and tax.get("add_deduct_tax") == "Deduct":
			expected = -expected
		case.assertAlmostEqual(
			allocated,
			expected,
			delta=tolerance,
			msg=f"item-wise tax for row {tax.idx} must equal the row tax amount",
		)

		if tax.charge_type == "On Net Total":
			taxable = flt(
				sum(flt(rec.get("taxable_amount")) for rec in item_wise(doc, tax)),
				taxes_precision,
			)
			case.assertAlmostEqual(
				taxable,
				flt(tax.net_amount, taxes_precision),
				delta=tolerance,
				msg=f"item-wise taxable base for row {tax.idx} must equal the row net amount",
			)

	if doc.meta.get_field("rounded_total") and doc.get("rounded_total"):
		case.assertAlmostEqual(
			flt(doc.grand_total) + flt(doc.rounding_adjustment),
			flt(doc.rounded_total),
			delta=tolerance,
			msg="grand_total + rounding_adjustment must equal rounded_total",
		)


def summarize(doc):
	"""Compact tuple used for idempotence comparisons."""
	return (
		flt(doc.net_total, 2),
		flt(doc.total_taxes_and_charges, 2),
		flt(doc.grand_total, 2),
		flt(doc.rounding_adjustment, 2),
		tuple((flt(tax.tax_amount, 2), flt(tax.net_amount, 2)) for tax in doc.taxes),
		tuple(flt(item.net_amount, 2) for item in doc.items),
	)
