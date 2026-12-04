# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Company-currency reconciliation for multi-currency documents."""

from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.reconcile import reconcile_base_currency_rows

from .utils import get_tax_accounts, make_invoice, settings, tax_row

CONVERSION_RATE = 32.5
# The document currency has to differ from the company currency, otherwise
# ERPNext forces `conversion_rate = 1` and the base columns never diverge.
FOREIGN_CURRENCY = "EUR"


class BaseCurrencyReconcileTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.accounts = get_tax_accounts(2)

	def make(self, **kwargs):
		kwargs.setdefault("reconcile_base_currency_rows", 1)
		with settings(**kwargs):
			doc = make_invoice(
				[tax_row(rate=5.0, account=self.accounts[0])],
				amounts=(33.33, 33.33, 33.33),
				currency=FOREIGN_CURRENCY,
				conversion_rate=CONVERSION_RATE,
			)
		return doc

	def test_the_exchange_rate_is_actually_applied(self):
		doc = self.make()

		self.assertEqual(flt(doc.conversion_rate), CONVERSION_RATE)
		self.assertAlmostEqual(
			flt(doc.base_grand_total, 2), flt(doc.grand_total * CONVERSION_RATE, 2), delta=0.01
		)

	def test_base_net_amounts_add_up_to_the_base_net_total(self):
		doc = self.make()

		self.assertEqual(
			flt(sum(flt(item.base_net_amount) for item in doc.items), 2), flt(doc.base_net_total, 2)
		)

	def test_base_tax_amounts_add_up_to_the_base_tax_total(self):
		doc = self.make()

		self.assertEqual(
			flt(sum(flt(tax.base_tax_amount) for tax in doc.taxes), 2),
			flt(doc.base_total_taxes_and_charges, 2),
		)

	def test_base_net_rate_stays_consistent_with_the_amount(self):
		doc = self.make()

		for item in doc.items:
			self.assertEqual(
				flt(item.base_net_rate * item.qty, 2), flt(item.base_net_amount, 2)
			)

	def test_base_tax_amount_is_stored_unsigned_and_projected_by_the_total_chain(self):
		doc = self.make()
		tax = doc.taxes[0]

		self.assertGreaterEqual(flt(tax.base_tax_amount), 0.0)
		self.assertEqual(
			flt(tax.base_total, 2), flt(doc.base_net_total + tax.base_tax_amount, 2)
		)

	def test_the_base_residual_lands_in_the_base_rounding_column(self):
		doc = self.make()
		base_rows = flt(doc.base_net_total + doc.base_total_taxes_and_charges, 2)

		self.assertEqual(flt(doc.base_rounding_adjustment, 2), flt(base_rows - doc.base_grand_total, 2))
		self.assertEqual(flt(doc.base_rounded_total, 2), base_rows)

	def test_reconciling_twice_changes_nothing(self):
		doc = self.make()
		base_before = (
			[flt(item.base_net_amount, 2) for item in doc.items],
			[flt(tax.base_tax_amount, 2) for tax in doc.taxes],
			[flt(tax.base_total, 2) for tax in doc.taxes],
		)

		reconcile_base_currency_rows(doc)
		reconcile_base_currency_rows(doc)

		self.assertEqual(
			(
				[flt(item.base_net_amount, 2) for item in doc.items],
				[flt(tax.base_tax_amount, 2) for tax in doc.taxes],
				[flt(tax.base_total, 2) for tax in doc.taxes],
			),
			base_before,
		)

	def test_two_rows_reconcile_independently(self):
		with settings(reconcile_base_currency_rows=1):
			doc = make_invoice(
				[
					tax_row(rate=5.0, account=self.accounts[0]),
					tax_row(rate=1.0, account=self.accounts[1]),
				],
				currency=FOREIGN_CURRENCY,
				conversion_rate=CONVERSION_RATE,
			)

		self.assertEqual(
			flt(sum(flt(tax.base_tax_amount) for tax in doc.taxes), 2),
			flt(doc.base_total_taxes_and_charges, 2),
		)

	def test_disabling_the_setting_leaves_the_base_columns_to_erpnext(self):
		with settings(reconcile_base_currency_rows=0):
			doc = make_invoice(
				[tax_row(rate=5.0, account=self.accounts[0])],
				currency=FOREIGN_CURRENCY,
				conversion_rate=CONVERSION_RATE,
			)

		self.assertFalse(hasattr(doc.items[0], "base_net_amount_remainder"))
