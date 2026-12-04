# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""End-to-end test through the real doctype controller.

``extend_doctype_class`` only proves itself when a document is actually saved
and validated, so this module inserts a genuine Sales Invoice. Sites without a
usable chart of accounts skip rather than fail.
"""

import unittest

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.policies import TRANSACTION_BASE

from .utils import assert_invariants, get_company, get_tax_account, settings, summarize, tax_row

EXTRA_TEST_RECORD_DEPENDENCIES = []
IGNORE_TEST_RECORD_DEPENDENCIES = []

CUSTOMER = "_Transaction Base Tax Test Customer"
ITEM_CODE = "_TBT Test Item"


def _first(doctype, filters=None, pluck="name"):
	return frappe.get_all(doctype, filters=filters or {}, pluck=pluck, limit=1)


def _pick_naming_series():
	options = frappe.get_meta("Sales Invoice").get_options("naming_series") or ""
	series = [option.strip() for option in options.split("\n") if option.strip()]
	return series[0] if series else None


def _ensure_customer():
	if frappe.db.exists("Customer", CUSTOMER):
		return CUSTOMER

	customer_group = _first("Customer Group", {"is_group": 0}) or _first("Customer Group")
	territory = _first("Territory", {"is_group": 0}) or _first("Territory")
	if not customer_group or not territory:
		raise unittest.SkipTest("Site has no Customer Group / Territory masters.")

	frappe.get_doc(
		{
			"doctype": "Customer",
			"customer_name": CUSTOMER,
			"customer_type": "Company",
			"customer_group": customer_group[0],
			"territory": territory[0],
		}
	).insert(ignore_permissions=True)
	return CUSTOMER


def _income_account(company):
	account = _first(
		"Account", {"company": company, "is_group": 0, "root_type": "Income"}
	) or _first("Account", {"company": company, "is_group": 0, "account_type": "Income Account"})
	if not account:
		raise unittest.SkipTest("Site has no leaf Income account.")
	return account[0]


def _ensure_item(company, income_account):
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


class TransactionBaseSalesInvoiceTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.company = get_company()
		self.income_account = _income_account(self.company)
		self.debit_to = frappe.get_cached_value("Company", self.company, "default_receivable_account")
		if not self.debit_to:
			raise unittest.SkipTest("Company has no default receivable account.")

		_ensure_customer()
		_ensure_item(self.company, self.income_account)

	def build(self, base=TRANSACTION_BASE):
		doc = frappe.new_doc("Sales Invoice")
		doc.company = self.company
		doc.customer = CUSTOMER
		doc.debit_to = self.debit_to
		doc.currency = frappe.get_cached_value("Company", self.company, "default_currency")
		doc.conversion_rate = 1
		doc.set_posting_time = 1
		doc.posting_date = "2026-01-31"
		doc.naming_series = _pick_naming_series()

		for amount in (33.33, 33.33, 33.33):
			doc.append(
				"items",
				{
					"item_code": ITEM_CODE,
					"qty": 1,
					"rate": amount,
					"income_account": self.income_account,
				},
			)

		doc.append("taxes", tax_row(base, rate=5.0, account=get_tax_account()))
		return doc

	def test_saved_invoice_keeps_transaction_base_totals(self):
		with settings():
			doc = self.build()
			doc.insert()
			self.addCleanup(frappe.delete_doc, "Sales Invoice", doc.name, force=True)

		self.assertTrue(doc.name)
		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.net_total, 2), 99.99)
		self.assertEqual(flt(doc.grand_total, 2), 104.99)
		assert_invariants(self, doc)

		persisted = frappe.get_doc("Sales Invoice", doc.name)
		self.assertEqual(summarize(persisted), summarize(doc))
		self.assertEqual(flt(persisted.grand_total, 2), 104.99)

	def test_recalculating_a_saved_invoice_is_idempotent(self):
		with settings():
			doc = self.build()
			doc.insert()
			self.addCleanup(frappe.delete_doc, "Sales Invoice", doc.name, force=True)

			before = summarize(doc)
			doc.run_method("calculate_taxes_and_totals")
			self.assertEqual(summarize(doc), before)

			doc.reload()
			self.assertEqual(summarize(doc), before)

	def test_item_base_row_is_unaffected_by_the_app(self):
		with settings():
			doc = self.build(base="Item Base")
			doc.insert()
			self.addCleanup(frappe.delete_doc, "Sales Invoice", doc.name, force=True)

		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.grand_total, 2), 104.99)
		assert_invariants(self, doc)
