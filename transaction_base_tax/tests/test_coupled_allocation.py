# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""A line's tax must follow its own taxable base.

Two independent largest-remainder passes used to disagree: the taxable base was
cut by one ranking and the tax amount by another, which on a 999 + 1000 invoice
at 5% inclusive produced taxable 951 + tax 48 next to taxable 953 + tax 47. The
columns still added up, so the misleading table was the only symptom.
"""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.items import verify_item_wise_allocation

from .utils import (
	assert_invariants,
	get_tax_accounts,
	item_wise,
	make_invoice,
	settings,
	tax_row,
)

# The two lines of the reported invoice: 999 and 1000 gross, 5% inclusive.
REPORTED_AMOUNTS = (999, 1000)


def split(doc, tax):
	"""``(taxable, tax)`` per line, in item order."""
	return [
		(flt(rec.get("taxable_amount"), 2), flt(rec.get("amount"), 2))
		for rec in item_wise(doc, tax)
	]


def assert_follows_the_base(case, doc, tax):
	"""No line may carry a smaller tax than a line with a smaller base."""
	lines = split(doc, tax)
	for small_taxable, small_tax in lines:
		for large_taxable, large_tax in lines:
			if large_taxable > small_taxable:
				case.assertGreaterEqual(
					large_tax,
					small_tax,
					msg=f"taxable {large_taxable} carries {large_tax} but taxable "
					f"{small_taxable} carries {small_tax}",
				)


class CoupledSplitTest(IntegrationTestCase):
	def test_the_reported_invoice_splits_evenly(self):
		with settings():
			doc = make_invoice(
				[tax_row(rate=5.0, included_in_print_rate=1)], amounts=REPORTED_AMOUNTS
			)

		self.assertEqual(flt(doc.net_total, 2), 1904.0)
		# 952 x 5% = 47.60 on both lines: the extra minor unit goes to a line
		# whose base is at least as large as the other one.
		self.assertEqual(split(doc, doc.taxes[0]), [(952.0, 47.0), (952.0, 48.0)])
		assert_follows_the_base(self, doc, doc.taxes[0])
		assert_invariants(self, doc)

	def test_the_split_follows_the_base(self):
		with settings():
			doc = make_invoice(
				[tax_row(rate=5.0, included_in_print_rate=1)],
				amounts=REPORTED_AMOUNTS,
			)

			assert_follows_the_base(self, doc, doc.taxes[0])
			assert_invariants(self, doc)
			verify_item_wise_allocation(doc)

	def test_a_larger_line_never_pays_less_tax_on_robust_amounts(self):
		for amounts in ((999, 1000), (1000, 999), (333, 667), (1001, 999), (7, 13, 990)):
			with self.subTest(amounts=amounts), settings():
				doc = make_invoice(
					[tax_row(rate=5.0, included_in_print_rate=1)], amounts=amounts
				)

				assert_follows_the_base(self, doc, doc.taxes[0])
				assert_invariants(self, doc)

	def test_the_allocator_actually_re_cuts_the_lines(self):
		"""A pass that leaves the stock split untouched is the bug being fixed."""
		with settings():
			doc = make_invoice([tax_row(rate=5.0)], amounts=REPORTED_AMOUNTS)

		taxable = flt(sum(flt(rec.get("taxable_amount")) for rec in item_wise(doc, doc.taxes[0])), 2)
		self.assertEqual(taxable, flt(doc.taxes[0].net_amount, 2))
		self.assertEqual(taxable, flt(doc.net_total, 2))
		self.assertEqual(split(doc, doc.taxes[0]), [(999.0, 50.0), (1000.0, 50.0)])

	def test_the_printed_breakup_matches_the_allocation(self):
		with settings():
			# The breakup table groups its rows by item code, exactly like the
			# saved invoice where the two lines are distinct items, so the codes
			# have to be in place before the calculator renders the table.
			doc = make_invoice(
				[tax_row(rate=5.0, included_in_print_rate=1)],
				amounts=REPORTED_AMOUNTS,
				calculate=False,
			)
			for idx, item in enumerate(doc.items, 1):
				item.item_code = f"ITEM-{idx}"
			doc.run_method("calculate_taxes_and_totals")

		html = doc.other_charges_calculation or ""
		self.assertEqual(len(split(doc, doc.taxes[0])), 2)
		for taxable, tax in split(doc, doc.taxes[0]):
			self.assertIn(f"{taxable:,.2f}", html)
			self.assertIn(f"{tax:,.2f}", html)
		# The aggregate must not be printed in place of the two lines.
		self.assertNotIn("TWD 1,904.00", html)


class CouplingGuardTest(IntegrationTestCase):
	def test_an_inverted_split_is_rejected(self):
		"""The exact table reported: taxable 951 + 48 next to taxable 953 + 47."""
		with settings():
			doc = make_invoice(
				[tax_row(rate=5.0, included_in_print_rate=1)], amounts=REPORTED_AMOUNTS
			)
			first, second = item_wise(doc, doc.taxes[0])
			first.update({"taxable_amount": 951.0, "amount": 48.0})
			second.update({"taxable_amount": 953.0, "amount": 47.0})

			with self.assertRaises(frappe.ValidationError) as raised:
				verify_item_wise_allocation(doc)

		self.assertIn("does not follow", str(raised.exception))

	def test_a_tax_that_ignores_its_base_is_rejected(self):
		with settings():
			doc = make_invoice([tax_row(rate=5.0)], amounts=(1000, 1000))
			first, second = item_wise(doc, doc.taxes[0])
			first["amount"] = flt(first.get("amount")) + 5.0
			second["amount"] = flt(second.get("amount")) - 5.0

			with self.assertRaises(frappe.ValidationError):
				verify_item_wise_allocation(doc)


class MultipleInclusiveTaxTest(IntegrationTestCase):
	"""5% + 5% inclusive is a single tax split across two rows.

	Both rows used to hand their extra minor unit to the same line, so on the
	999 / 1000 invoice the 1000 line printed 909 + 46 + 46 = 1001 while the 999
	line printed 908 + 45 + 45 = 998. The residual has to be shared across the
	rows so each line keeps the gross total the user entered.
	"""

	def two_inclusive_rows(self, amounts=(1000, 999)):
		accounts = get_tax_accounts(2)
		with settings():
			return make_invoice(
				[
					tax_row(rate=5.0, included_in_print_rate=1, account=accounts[0], description="VAT"),
					tax_row(rate=5.0, included_in_print_rate=1, account=accounts[1], description="Levy"),
				],
				amounts=amounts,
			)

	def test_each_line_keeps_its_gross_total(self):
		doc = self.two_inclusive_rows()

		self.assertEqual(flt(doc.net_total, 2), 1817.0)
		self.assertEqual([flt(t.tax_amount, 2) for t in doc.taxes], [91.0, 91.0])

		# Each row still ties back to its own amount.
		for tax in doc.taxes:
			allocated = flt(sum(flt(rec.amount) for rec in item_wise(doc, tax)), 2)
			self.assertEqual(allocated, flt(tax.tax_amount, 2))

		# The line total (net + every tax on that line) must be the entered amount.
		for item in doc.items:
			line_tax = flt(
				sum(flt(rec.amount) for rec in doc._item_wise_tax_details if rec.item is item),
				2,
			)
			self.assertEqual(flt(item.net_amount) + line_tax, flt(item.amount))

		assert_invariants(self, doc)
		verify_item_wise_allocation(doc)

	def test_the_residual_is_spread_not_stacked(self):
		doc = self.two_inclusive_rows()
		first, second = doc.taxes

		# The extra unit alternates: line 1 wins it on row 1, line 2 on row 2.
		self.assertEqual([flt(rec.amount) for rec in item_wise(doc, first)], [46.0, 45.0])
		self.assertEqual([flt(rec.amount) for rec in item_wise(doc, second)], [45.0, 46.0])
