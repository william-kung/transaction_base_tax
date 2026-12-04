# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Row-level maths: signing, ordering, the multiplier context and the total chain."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.policies import ITEM_BASE, TRANSACTION_BASE
from transaction_base_tax.taxes.rows import (
	add_rounding_adjustment,
	adjust_taxes,
	base_doc_net_total,
	build_multiplier_context,
	calculate_qty_tax_amount,
	compute_transaction_base_row,
	get_tax_row,
	normalize_tax_rows,
	signed_tax_amount_for_total,
	update_doc_total_taxes_and_charges,
)

from .utils import assert_invariants, get_tax_accounts, make_invoice, settings, tax_row


def row(charge_type="On Net Total", rate=5.0, **kwargs):
	tax = frappe._dict({"charge_type": charge_type, "rate": rate})
	tax.update(kwargs)
	return tax


class SignTest(IntegrationTestCase):
	def test_valuation_rows_never_move_the_document_total(self):
		tax = row(category="Valuation", tax_amount=12.5)
		self.assertEqual(signed_tax_amount_for_total(frappe._dict(doctype="Sales Invoice"), tax, 12.5), 0.0)

	def test_deduct_rows_only_flip_on_buying_doctypes(self):
		tax = row(add_deduct_tax="Deduct")

		self.assertEqual(signed_tax_amount_for_total(frappe._dict(doctype="Sales Invoice"), tax, 10), 10.0)
		self.assertEqual(signed_tax_amount_for_total(frappe._dict(doctype="Purchase Invoice"), tax, 10), -10.0)

	def test_a_deduct_row_needs_no_category_to_flip(self):
		# `category` is empty on ordinary tax rows, so the sign flip must not be
		# gated on it, or a purchase withholding would be added instead.
		tax = frappe._dict(charge_type="On Net Total", rate=5.0, add_deduct_tax="Deduct")

		self.assertEqual(
			signed_tax_amount_for_total(frappe._dict(doctype="Purchase Invoice"), tax, 10), -10.0
		)

	def test_add_rows_are_never_negated(self):
		tax = row(add_deduct_tax="Add")
		self.assertEqual(signed_tax_amount_for_total(frappe._dict(doctype="Purchase Invoice"), tax, 10), 10.0)


class LookupTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		self.doc = frappe._dict(taxes=[row(tax_amount=1), row(tax_amount=2)])

	def test_get_tax_row_finds_by_idx(self):
		self.doc.taxes[0].idx = 1
		self.doc.taxes[1].idx = 2
		self.assertIs(get_tax_row(self.doc, 2), self.doc.taxes[1])
		self.assertIs(get_tax_row(self.doc, "1"), self.doc.taxes[0])
		self.assertIsNone(get_tax_row(self.doc, 0))
		self.assertIsNone(get_tax_row(self.doc, 9))
		self.assertIsNone(get_tax_row(self.doc, None))


class QuantityTest(IntegrationTestCase):
	def test_quantity_tax_is_aggregated_over_the_lines(self):
		with settings():
			doc = make_invoice([], amounts=(100, 100), calculate=False)

		self.assertEqual(flt(calculate_qty_tax_amount(row("On Item Quantity", 3.5), doc), 2), 7.0)

	def test_quantity_tax_of_zero_quantity_is_zero(self):
		with settings():
			doc = make_invoice([], amounts=(100,), calculate=False)
		doc.items[0].qty = 0
		self.assertEqual(calculate_qty_tax_amount(row("On Item Quantity", 3.5), doc), 0.0)


class NormalizeTest(IntegrationTestCase):
	def test_actual_rows_are_moved_after_percentage_rows(self):
		doc = frappe._dict(
			taxes=[
				row("Actual", 0, tax_amount=100),
				row("On Net Total", 5),
				row("Actual", 0, tax_amount=20),
			]
		)

		normalize_tax_rows(doc)

		self.assertEqual([tax.charge_type for tax in doc.taxes], ["On Net Total", "Actual", "Actual"])
		self.assertEqual([tax.idx for tax in doc.taxes], [1, 2, 3])

	def test_normalizing_twice_is_stable(self):
		doc = frappe._dict(taxes=[row("Actual", 0), row("On Net Total", 5)])
		normalize_tax_rows(doc)
		first = [tax.charge_type for tax in doc.taxes]

		normalize_tax_rows(doc)
		self.assertEqual([tax.charge_type for tax in doc.taxes], first)
		self.assertEqual([tax.idx for tax in doc.taxes], [1, 2])


class MultiplierContextTest(IntegrationTestCase):
	def context(self, *taxes):
		doc = frappe._dict(taxes=[frappe._dict(tax) for tax in taxes])
		normalize_tax_rows(doc)
		return build_multiplier_context(doc)

	def test_non_inclusive_rows_contribute_no_fraction(self):
		context = self.context(row(rate=5), row("On Previous Row Total", 1, row_id=1))

		self.assertEqual(context[1]["tax_fraction"], 0.0)
		self.assertEqual(context[1]["grand_total_fraction"], 1.0)
		self.assertEqual(context[2]["tax_fraction"], 0.0)
		self.assertEqual(context[2]["grand_total_fraction"], 1.0)

	def test_inclusive_previous_row_total_compounds(self):
		context = self.context(
			row(rate=5, included_in_print_rate=1),
			row("On Previous Row Total", 1, row_id=1, included_in_print_rate=1),
		)

		self.assertAlmostEqual(context[1]["tax_fraction"], 0.05)
		self.assertAlmostEqual(context[1]["grand_total_fraction"], 1.05)
		self.assertAlmostEqual(context[2]["tax_fraction"], 0.01 * 1.05)
		self.assertAlmostEqual(context[2]["grand_total_fraction"], 1.0605)

	def test_inclusive_previous_row_amount_builds_on_the_tax_fraction(self):
		context = self.context(
			row(rate=5, included_in_print_rate=1),
			row("On Previous Row Amount", 10, row_id=1, included_in_print_rate=1),
		)

		self.assertAlmostEqual(context[2]["tax_fraction"], 0.10 * 0.05)

	def test_quantity_rows_carry_no_fraction(self):
		context = self.context(row("On Item Quantity", 10, included_in_print_rate=1))
		self.assertEqual(context[1]["tax_fraction"], 0.0)

	def test_deduct_rows_invert_their_fraction(self):
		context = self.context(row(rate=5, included_in_print_rate=1, add_deduct_tax="Deduct"))

		self.assertAlmostEqual(context[1]["tax_fraction"], -0.05)
		self.assertAlmostEqual(context[1]["grand_total_fraction"], 0.95)


class NetTotalDerivationTest(IntegrationTestCase):
	def test_inclusive_tax_is_carved_out_of_the_gross(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0, included_in_print_rate=1)], amounts=(35, 35, 35))

		self.assertEqual(flt(doc.total, 2), 105.0)
		self.assertAlmostEqual(flt(base_doc_net_total(doc), 2), 100.0, places=2)
		self.assertEqual(flt(doc.net_total, 2), 100.0)

	def test_quantity_tax_is_removed_before_the_split(self):
		with settings():
			doc = make_invoice(
				[
					tax_row(rate=5.0, included_in_print_rate=1),
					tax_row(charge_type="On Item Quantity", rate=3.6, included_in_print_rate=1),
				],
				amounts=(35, 35, 35),
			)

		# Gross 105 = net * 1.05 + 3.6 * 3 quantity tax.
		self.assertAlmostEqual(flt(base_doc_net_total(doc), 2), 89.71, places=2)


class RowComputationTest(IntegrationTestCase):
	def test_on_net_total_uses_the_document_net_total(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])
			taxable, amount = compute_transaction_base_row(doc, doc.taxes[0], 2, 2)

		self.assertEqual(flt(taxable, 2), 99.99)
		self.assertEqual(flt(amount, 2), 5.0)

	def test_previous_row_types_chain_through_the_table(self):
		with settings():
			doc = make_invoice(
				[
					tax_row(rate=5.0),
					tax_row(charge_type="On Previous Row Total", rate=1.0, row_id=1),
					tax_row(charge_type="On Previous Row Amount", rate=20.0, row_id=2),
				]
			)

		on_total = compute_transaction_base_row(doc, doc.taxes[1], 2, 2)
		self.assertEqual(flt(on_total[0], 2), 104.99)
		self.assertEqual(flt(on_total[1], 2), 1.05)

		on_amount = compute_transaction_base_row(doc, doc.taxes[2], 2, 2)
		self.assertEqual(flt(on_amount[0], 2), 1.05)
		self.assertEqual(flt(on_amount[1], 2), 0.21)

	def test_quantity_rows_report_no_taxable_base(self):
		with settings():
			doc = make_invoice([tax_row(charge_type="On Item Quantity", rate=2.0)])
			taxable, amount = compute_transaction_base_row(doc, doc.taxes[0], 2, 2)

		self.assertEqual(taxable, 0.0)
		self.assertEqual(flt(amount, 2), 6.0)

	def test_actual_rows_keep_their_configured_amount(self):
		with settings():
			doc = make_invoice([tax_row(charge_type="Actual", rate=0, tax_amount=42.5)])
			taxable, amount = compute_transaction_base_row(doc, doc.taxes[0], 2, 2)

		self.assertEqual(taxable, 0.0)
		self.assertEqual(flt(amount, 2), 42.5)


class TotalChainTest(IntegrationTestCase):
	def test_row_totals_progress_from_the_net_total(self):
		first, second = get_tax_accounts(2)
		with settings():
			doc = make_invoice([tax_row(rate=5.0, account=first), tax_row(rate=5.0, account=second)])

		self.assertEqual(flt(doc.taxes[0].total, 2), 104.99)
		self.assertEqual(flt(doc.taxes[1].total, 2), 109.99)

	def test_document_total_excludes_valuation_rows(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)], amounts=(100, 100))
		doc.append(
			"taxes",
			{
				"charge_type": "Actual",
				"category": "Valuation",
				"tax_amount": 50.0,
				"account_head": doc.taxes[0].account_head,
				"description": "Valuation",
				"custom_tax_calculation_base": TRANSACTION_BASE,
			},
		)

		update_doc_total_taxes_and_charges(doc)

		self.assertEqual(flt(doc.total_taxes_and_charges, 2), 10.0)

	def test_assessable_value_is_untouched_when_no_row_is_transaction_base(self):
		with settings(default_calculation_base=ITEM_BASE):
			doc = make_invoice([tax_row(ITEM_BASE, rate=5.0)])
		before = (flt(doc.net_total, 2), flt(doc.taxes[0].tax_amount, 2))

		adjust_taxes(doc)

		self.assertEqual((flt(doc.net_total, 2), flt(doc.taxes[0].tax_amount, 2)), before)


class RoundingAdjustmentTest(IntegrationTestCase):
	def test_currency_round_off_is_left_alone_when_the_document_ties_out(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])
		doc.rounding_adjustment = 0.01
		doc.rounded_total = flt(doc.grand_total + 0.01, 2)

		add_rounding_adjustment(doc)

		self.assertEqual(flt(doc.rounding_adjustment, 2), 0.01)
		self.assertEqual(flt(doc.rounded_total, 2), flt(doc.grand_total + 0.01, 2))

	def test_a_residual_is_recorded_without_moving_the_grand_total(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])
		grand_total = flt(doc.grand_total, 2)
		doc.net_total = flt(doc.net_total + 1, 2)

		add_rounding_adjustment(doc)

		self.assertEqual(flt(doc.grand_total, 2), grand_total)
		self.assertEqual(flt(doc.rounding_adjustment, 2), 1.0)
		# `rounded_total` is the amount ERPNext posts as receivable, so it has to
		# equal the document's own net plus tax rows — not `grand_total` shifted by
		# the residual in the wrong direction.
		self.assertEqual(flt(doc.rounded_total, 2), flt(doc.net_total + doc.total_taxes_and_charges, 2))
		self.assertEqual(flt(doc.rounding_adjustment, 2), flt(doc.rounded_total - grand_total, 2))

	def test_it_never_accumulates_across_runs(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])
		doc.net_total = flt(doc.net_total + 1, 2)

		add_rounding_adjustment(doc)
		first = (flt(doc.rounding_adjustment, 2), flt(doc.rounded_total, 2))

		add_rounding_adjustment(doc)
		add_rounding_adjustment(doc)

		self.assertEqual((flt(doc.rounding_adjustment, 2), flt(doc.rounded_total, 2)), first)

	def test_base_rounding_mirrors_the_document_residual(self):
		# A rate of 2 makes every base figure tie out exactly, so no base residual
		# can be derived and the document residual is converted instead.
		with settings():
			doc = make_invoice([tax_row(rate=5.0)], currency="EUR", conversion_rate=2)
		self.assertEqual(flt(doc.conversion_rate), 2)
		self.assertEqual(
			flt(doc.base_net_total + doc.base_total_taxes_and_charges, 2),
			flt(doc.base_grand_total, 2),
		)

		doc.net_total = flt(doc.net_total + 1, 2)
		add_rounding_adjustment(doc)

		self.assertEqual(flt(doc.base_rounding_adjustment, 2), 2.0)
		self.assertEqual(
			flt(doc.base_rounded_total, 2), flt(doc.base_grand_total + doc.base_rounding_adjustment, 2)
		)

	def test_a_base_precision_residual_is_picked_up_from_the_base_columns(self):
		# 32.5 gives per-item base amounts that round down, so the base columns sit
		# a couple of cents below `base_grand_total` even though the document ties
		# out exactly. That residual belongs in the base rounding column or the GL
		# would not balance.
		with settings():
			doc = make_invoice([tax_row(rate=5.0)], currency="EUR", conversion_rate=32.5)
		base_rows = flt(doc.base_net_total + doc.base_total_taxes_and_charges, 2)
		self.assertNotEqual(base_rows, flt(doc.base_grand_total, 2))

		add_rounding_adjustment(doc)

		self.assertEqual(flt(doc.rounding_adjustment, 2), 0.0)
		self.assertEqual(flt(doc.base_rounding_adjustment, 2), flt(base_rows - doc.base_grand_total, 2))
		self.assertEqual(flt(doc.base_rounded_total, 2), base_rows)
