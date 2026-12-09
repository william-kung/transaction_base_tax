# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Engine behaviour: transaction-base tax computation and its distribution.

Every test asserts the accounting identities in :func:`utils.assert_invariants`
so a regression surfaces as an unbalanced document rather than a changed digit.
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.engine import apply_transaction_base, get_applied_policy, should_process
from transaction_base_tax.taxes.policies import ITEM_BASE, POLICY_ABSORB_IN_NET, TRANSACTION_BASE

from .utils import (
	assert_invariants,
	currency_fraction,
	get_company,
	get_tax_accounts,
	item_wise,
	make_invoice,
	settings,
	summarize,
	tax_row,
)

EXTRA_TEST_RECORD_DEPENDENCIES = []
IGNORE_TEST_RECORD_DEPENDENCIES = []


class TransactionBaseEngineTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.accounts = get_tax_accounts(2)
		self.currency = frappe.get_cached_value("Company", get_company(), "default_currency")

	# --- row level ---------------------------------------------------------

	def test_row_tax_is_computed_once_on_the_transaction_total(self):
		with settings():
			doc = make_invoice([tax_row(account=self.accounts[0])])

		self.assertEqual(len(doc.taxes), 1)
		self.assertEqual(flt(doc.net_total, 2), 99.99)
		self.assertEqual(flt(doc.taxes[0].net_amount, 2), 99.99)
		# 99.99 * 5% == 4.9995, computed once and rounded once.
		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.grand_total, 2), 104.99)
		assert_invariants(self, doc)

	def test_item_wise_split_ties_out_to_the_row(self):
		with settings():
			doc = make_invoice([tax_row(account=self.accounts[0])])

		amounts = [flt(rec.amount, 2) for rec in item_wise(doc, doc.taxes[0])]
		self.assertEqual(len(amounts), 3)
		self.assertEqual(round(sum(amounts), 2), flt(doc.taxes[0].tax_amount, 2))
		# Largest-remainder: the leftover cent goes to one line only.
		self.assertEqual(sorted(amounts, reverse=True), [1.67, 1.67, 1.66])

		taxables = [flt(rec.taxable_amount, 2) for rec in item_wise(doc, doc.taxes[0])]
		self.assertEqual([round(value, 2) for value in taxables], [33.33, 33.33, 33.33])

	# --- net total ---------------------------------------------------------

	def test_net_total_absorbs_the_residual_so_the_grand_total_ties_out(self):
		with settings():
			doc = make_invoice([tax_row(account=self.accounts[0])])

		self.assertEqual(get_applied_policy(doc), POLICY_ABSORB_IN_NET)
		# Net plus tax reconciles exactly: the transaction-base residual was
		# absorbed into the net total rather than pushed into the round-off.
		self.assertEqual(flt(doc.net_total) + flt(doc.total_taxes_and_charges), flt(doc.grand_total))
		# 0.01 is ERPNext's own currency round-off (grand 104.99 -> rounded 105);
		# the pass must not overwrite it with a transaction-base residual.
		self.assertEqual(flt(doc.rounding_adjustment, 2), 0.01)
		self.assertEqual(flt(doc.rounded_total, 2), 105.0)
		assert_invariants(self, doc)

	# --- inclusive tax -----------------------------------------------------

	def test_inclusive_tax_carves_the_net_out_of_the_gross(self):
		with settings():
			doc = make_invoice(
				[tax_row(rate=5.0, account=self.accounts[0], included_in_print_rate=1)],
				amounts=(35, 35, 35),
			)

		self.assertEqual(flt(doc.net_total, 2), 100.0)
		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.grand_total, 2), 105.0)
		self.assertEqual(
			flt(sum(flt(item.net_amount) for item in doc.items), 2), flt(doc.net_total, 2)
		)
		assert_invariants(self, doc)

	# --- currency precision ------------------------------------------------

	def test_currency_without_minor_unit_allocates_whole_units(self):
		with currency_fraction(self.currency, 1), settings():
			doc = make_invoice([tax_row(account=self.accounts[0])])

		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		amounts = [flt(rec.amount, 2) for rec in item_wise(doc, doc.taxes[0])]
		self.assertEqual(sorted(amounts, reverse=True), [2, 2, 1])
		for amount in amounts:
			self.assertEqual(amount, round(amount), "whole-unit currency must not allocate cents")
		assert_invariants(self, doc)

	# --- other charge types ------------------------------------------------

	def test_actual_rows_are_preserved_and_still_distributed(self):
		with settings():
			doc = make_invoice(
				[
					tax_row(rate=5.0, account=self.accounts[0]),
					tax_row(charge_type="Actual", rate=0, tax_amount=100.0, account=self.accounts[1]),
				]
			)

		self.assertEqual(flt(doc.taxes[1].tax_amount, 2), 100.0)
		self.assertEqual(flt(doc.total_taxes_and_charges, 2), 105.0)
		self.assertEqual(flt(doc.grand_total, 2), 204.99)
		assert_invariants(self, doc)

	def test_actual_rows_are_moved_to_the_end(self):
		# The fixed behaviour always lifts `Actual` rows after the percentage rows
		# so an inclusive tax applies to the net first.
		with settings():
			doc = make_invoice(
				[
					tax_row(charge_type="Actual", rate=0, tax_amount=100.0, account=self.accounts[1]),
					tax_row(rate=5.0, account=self.accounts[0]),
				]
			)

		self.assertEqual([tax.charge_type for tax in doc.taxes], ["On Net Total", "Actual"])
		self.assertEqual([tax.idx for tax in doc.taxes], [1, 2])
		assert_invariants(self, doc)

	def test_on_previous_row_total_compounds_on_the_corrected_rows(self):
		with settings():
			doc = make_invoice(
				[
					tax_row(rate=5.0, account=self.accounts[0]),
					tax_row(
						rate=1.0,
						charge_type="On Previous Row Total",
						row_id=1,
						account=self.accounts[1],
					),
				]
			)

		self.assertEqual(flt(doc.taxes[0].tax_amount, 2), 5.0)
		self.assertEqual(flt(doc.taxes[1].tax_amount, 2), 1.05)
		assert_invariants(self, doc)

	# --- determinism -------------------------------------------------------

	def test_running_the_pass_twice_changes_nothing(self):
		with settings():
			doc = make_invoice([tax_row(account=self.accounts[0])])
			before = summarize(doc)

			apply_transaction_base(doc)
			self.assertEqual(summarize(doc), before)

			apply_transaction_base(doc)
			self.assertEqual(summarize(doc), before)

	def test_negative_amounts_tie_out(self):
		with settings():
			doc = make_invoice(
				[tax_row(account=self.accounts[0])], amounts=(-33.33, -33.33, -33.33)
			)

		self.assertEqual(flt(doc.total_taxes_and_charges, 2), -5.0)
		assert_invariants(self, doc)

	# --- applicability -----------------------------------------------------

	def test_disabled_app_is_inert(self):
		with settings(enabled=0):
			doc = make_invoice([tax_row(account=self.accounts[0])], calculate=False)
			self.assertFalse(should_process(doc))

		with settings(enabled=1):
			doc = make_invoice([tax_row(account=self.accounts[0])], calculate=False)
			self.assertTrue(should_process(doc))

	def test_single_line_with_one_tax_row_is_skipped(self):
		with settings():
			doc = make_invoice([tax_row(account=self.accounts[0])], amounts=(100,), calculate=False)
			self.assertFalse(should_process(doc))

	def test_all_item_base_rows_are_left_to_erpnext(self):
		with settings():
			doc = make_invoice(
				[tax_row(rate=5.0, base=ITEM_BASE, account=self.accounts[0])],
				calculate=False,
			)
			self.assertFalse(should_process(doc))

	def test_a_mixed_table_is_processed(self):
		with settings():
			doc = make_invoice(
				[
					tax_row(rate=5.0, base=ITEM_BASE, account=self.accounts[0]),
					tax_row(rate=5.0, base=TRANSACTION_BASE, account=self.accounts[1]),
				],
				calculate=False,
			)
			self.assertTrue(should_process(doc))

