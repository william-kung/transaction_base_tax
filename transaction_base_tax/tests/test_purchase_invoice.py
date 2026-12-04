# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""End-to-end test of the purchase side through the real controller.

The buying path is worth its own module because it diverges from selling in
exactly the way this app is fragile: ``Deduct`` rows (withholding, NHI style
deductions) invert the sign of the tax total, and a mistake there is invisible
until the GL is reconciled. ``extend_doctype_class`` is also only proven when a
genuine Purchase Invoice is inserted, so this module saves one. Sites without a
usable chart of accounts skip rather than fail.
"""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.policies import TRANSACTION_BASE

from .utils import assert_invariants, get_company, get_tax_accounts, settings, summarize, tax_row

SUPPLIER = "_Transaction Base Tax Test Supplier"
ITEM_CODE = "_TBT Test Purchase Item"


def _first(doctype, filters=None, pluck="name"):
	return frappe.get_all(doctype, filters=filters or {}, pluck=pluck, limit=1)


def _pick_naming_series():
	options = frappe.get_meta("Purchase Invoice").get_options("naming_series") or ""
	series = [option.strip() for option in options.split("\n") if option.strip()]
	return series[0] if series else None


def _ensure_supplier():
	if frappe.db.exists("Supplier", SUPPLIER):
		return SUPPLIER

	supplier_group = _first("Supplier Group", {"is_group": 0}) or _first("Supplier Group")
	if not supplier_group:
		raise unittest.SkipTest("Site has no Supplier Group master.")

	frappe.get_doc(
		{
			"doctype": "Supplier",
			"supplier_name": SUPPLIER,
			"supplier_group": supplier_group[0],
		}
	).insert(ignore_permissions=True)
	return SUPPLIER


def _expense_account(company):
	account = _first(
		"Account", {"company": company, "is_group": 0, "root_type": "Expense"}
	)
	if not account:
		raise unittest.SkipTest("Site has no leaf Expense account.")
	return account[0]


def _ensure_item():
	if not frappe.db.exists("Item", ITEM_CODE):
		item_group = _first("Item Group", {"is_group": 0}) or _first("Item Group")
		uom = _first("UOM")
		if not item_group or not uom:
			raise unittest.SkipTest("Site has no Item Group / UOM masters.")

		frappe.get_doc(
			{
				"doctype": "Item",
				"item_code": ITEM_CODE,
				"item_name": ITEM_CODE,
				"item_group": item_group[0],
				"stock_uom": uom[0],
				"is_stock_item": 0,
			}
		).insert(ignore_permissions=True)

	return ITEM_CODE



class TransactionBasePurchaseInvoiceTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = get_company()
		self.expense_account = _expense_account(self.company)
		self.credit_to = frappe.get_cached_value("Company", self.company, "default_payable_account")
		if not self.credit_to:
			raise unittest.SkipTest("Company has no default payable account.")

		_ensure_supplier()
		_ensure_item()

	def build(self, base=TRANSACTION_BASE, taxes=None):
		doc = frappe.new_doc("Purchase Invoice")
		doc.company = self.company
		doc.supplier = SUPPLIER
		doc.credit_to = self.credit_to
		doc.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		doc.conversion_rate = 1
		doc.set_posting_time = 1
		doc.posting_date = "2026-01-31"
		doc.bill_no = "TBT-TEST-0001"
		doc.bill_date = doc.posting_date
		doc.naming_series = _pick_naming_series()

		for amount in (33.33, 33.33, 33.33):
			doc.append(
				"items",
				{
					"item_code": ITEM_CODE,
					"qty": 1,
					"rate": amount,
					"expense_account": self.expense_account,
				},
			)

		for tax in taxes or [tax_row(base, rate=5.0, account=get_tax_accounts(1)[0])]:
			doc.append("taxes", tax)

		return doc

	def test_saved_purchase_invoice_keeps_transaction_base_totals(self):
		with settings():
			doc = self.build()
			doc.insert()
			self.addCleanup(frappe.delete_doc, "Purchase Invoice", doc.name, force=True)

		self.assertTrue(doc.name)
		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.net_total, 2), 99.99)
		self.assertEqual(flt(doc.grand_total, 2), 104.99)
		assert_invariants(self, doc)

		persisted = frappe.get_doc("Purchase Invoice", doc.name)
		self.assertEqual(summarize(persisted), summarize(doc))
		self.assertEqual(flt(persisted.grand_total, 2), 104.99)

	def test_recalculating_a_saved_purchase_invoice_is_idempotent(self):
		with settings():
			doc = self.build()
			doc.insert()
			self.addCleanup(frappe.delete_doc, "Purchase Invoice", doc.name, force=True)

			before = summarize(doc)
			doc.run_method("calculate_taxes_and_totals")
			self.assertEqual(summarize(doc), before)

			doc.reload()
			self.assertEqual(summarize(doc), before)

	def test_item_base_row_is_unaffected_by_the_app(self):
		with settings():
			doc = self.build(base="Item Base")
			doc.insert()
			self.addCleanup(frappe.delete_doc, "Purchase Invoice", doc.name, force=True)

		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.grand_total, 2), 104.99)
		assert_invariants(self, doc)

	def test_a_withholding_row_is_subtracted_from_the_grand_total(self):
		# A buying document nets a `Deduct` row off the payable. ERPNext only
		# applies that flip when `category` is set — and `category` defaults to
		# `Total`, so this is the everyday case: 5% tax plus a 10.00 withholding
		# must reach the payable net of both, with the withholding allocated to
		# the items under its own (negative) sign.
		withholding = tax_row(
			charge_type="Actual",
			rate=10,
			tax_amount=10,
			add_deduct_tax="Deduct",
			account=get_tax_accounts(2)[1],
			description="Withholding 10",
		)
		with settings():
			doc = self.build(taxes=[tax_row(rate=5.0, account=get_tax_accounts(2)[0]), withholding])
			doc.run_method("calculate_taxes_and_totals")

		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.taxes[1].tax_amount, 2), 10.0)
		self.assertEqual(flt(doc.total_taxes_and_charges, 2), -5.0)
		self.assertEqual(flt(doc.grand_total, 2), 94.99)
		assert_invariants(self, doc)
