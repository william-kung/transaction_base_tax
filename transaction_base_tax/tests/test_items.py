# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Item-wise allocation: keying, floor/remainder annotation and verification."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.currency import get_tax_rounding_precision
from transaction_base_tax.taxes.items import (
	_item_key,
	add_floor_and_remainders,
	adjust_item_taxables,
	adjust_itemized_amount,
	ensure_item_wise_tax_details,
	reset_state,
	verify_item_wise_allocation,
)

from .utils import assert_invariants, item_wise, make_invoice, settings, tax_row


class ItemKeyTest(IntegrationTestCase):
	def test_a_saved_line_is_keyed_by_its_name(self):
		self.assertEqual(_item_key(frappe._dict(name="SINV-ITEM-1", idx=1)), ("name", "SINV-ITEM-1"))

	def test_an_unsaved_line_falls_back_to_its_row_index(self):
		self.assertEqual(_item_key(frappe._dict(name=None, idx=3)), ("idx", 3))

	def test_indexless_lines_of_an_unsaved_document_stay_distinct(self):
		first = frappe._dict(name=None)
		second = frappe._dict(name=None)

		self.assertNotEqual(_item_key(first), _item_key(second))

	def test_none_is_keyed_as_none(self):
		self.assertIsNone(_item_key(None))

	def test_distinct_unsaved_lines_are_not_collapsed(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])

		keys = {_item_key(item) for item in doc.items}

		self.assertEqual(len(keys), len(doc.items))


class EnsureDetailsTest(IntegrationTestCase):
	def test_existing_details_are_kept_as_they_are(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])
		details = doc._item_wise_tax_details

		self.assertTrue(ensure_item_wise_tax_details(doc))
		self.assertIs(doc._item_wise_tax_details, details)

	def test_a_document_without_details_is_reported_as_unsupported(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)], calculate=False)

		self.assertFalse(ensure_item_wise_tax_details(doc))


class FloorAndRemainderTest(IntegrationTestCase):
	def setUp(self):
		super().setUp()
		with settings():
			self.doc = make_invoice([tax_row(rate=5.0)])
		self.records = item_wise(self.doc, self.doc.taxes[0])

	def test_floor_plus_remainder_rebuilds_the_exact_amount(self):
		multiplier = flt(self.doc.total) / flt(self.doc.net_total)
		rate = flt(self.doc.taxes[0].rate) / 100
		step = 1 / (10 ** get_tax_rounding_precision(self.doc))

		# Re-annotate from the document-wide ratio: this is the item-base path
		# (`base * rate`) that `adjust_itemized_amount` replaces for
		# transaction-base rows.
		reset_state(self.doc)
		add_floor_and_remainders(self.doc)

		for rec in self.records:
			item_exact_net = flt(rec.item.amount) / multiplier
			self.assertAlmostEqual(
				flt(rec.amount_floor) + flt(rec.amount_remainder),
				item_exact_net * rate,
				places=9,
			)
			self.assertEqual(
				flt(rec.amount_floor, 2), rec.amount_floor, "the floor must be a currency amount"
			)
			self.assertGreaterEqual(rec.amount_remainder, 0.0)
			self.assertLess(rec.amount_remainder, step)

	def test_annotations_come_from_ratios_not_from_rounded_amounts(self):
		reset_state(self.doc)
		add_floor_and_remainders(self.doc)
		before = [(rec.amount_floor, rec.amount_remainder) for rec in self.records]

		for rec in self.records:
			rec.amount = 0.0

		reset_state(self.doc)
		add_floor_and_remainders(self.doc)

		self.assertEqual(
			[(rec.amount_floor, rec.amount_remainder) for rec in self.records], before
		)

	def test_annotating_twice_does_not_change_anything(self):
		before = [
			(rec.amount_floor, rec.amount_remainder, rec.taxable_amount_floor)
			for rec in self.records
		]

		add_floor_and_remainders(self.doc)

		self.assertEqual(
			[(rec.amount_floor, rec.amount_remainder, rec.taxable_amount_floor) for rec in self.records],
			before,
		)


class AllocationTest(IntegrationTestCase):
	def test_amounts_are_cut_over_the_lines_and_still_sum_to_the_row(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])

		for tax in doc.taxes:
			adjusted = item_wise(doc, tax)
			self.assertEqual(
				flt(sum(flt(rec.amount) for rec in adjusted), 2), flt(tax.tax_amount, 2)
			)
		assert_invariants(self, doc)

	def test_taxable_bases_are_cut_over_the_lines(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])

		adjust_item_taxables(doc)

		allocated = flt(
			sum(flt(rec.taxable_amount) for rec in item_wise(doc, doc.taxes[0])), 2
		)
		self.assertEqual(allocated, flt(doc.taxes[0].net_amount, 2))
		self.assertEqual(allocated, 99.99)

	def test_re_allocation_is_idempotent(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])
		before = [rec.amount for rec in item_wise(doc, doc.taxes[0])]

		adjust_itemized_amount(doc)
		adjust_itemized_amount(doc)

		self.assertEqual([rec.amount for rec in item_wise(doc, doc.taxes[0])], before)

	def test_inclusive_tax_puts_the_net_back_on_the_lines(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0, included_in_print_rate=1)], amounts=(35, 35, 35))

		self.assertEqual(flt(sum(flt(item.net_amount) for item in doc.items), 2), flt(doc.net_total, 2))
		self.assertEqual(flt(doc.net_total, 2), 100.0)
		assert_invariants(self, doc)


class VerificationTest(IntegrationTestCase):
	def test_a_consistent_document_passes(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])

		verify_item_wise_allocation(doc)  # must not raise

	def test_a_tampered_allocation_is_rejected(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)])

		record = item_wise(doc, doc.taxes[0])[0]
		record.amount = flt(record.amount) + 0.01

		with self.assertRaises(frappe.ValidationError):
			verify_item_wise_allocation(doc)
