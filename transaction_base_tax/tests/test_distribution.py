# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Unit tests for the largest-remainder allocator.

These are pure arithmetic checks — no database, no document. The allocator's
contract is that the caller supplies amounts that already approximate the
target (a floor plus a fractional remainder each) and gets back an exact split.
"""

import math

from frappe.tests import UnitTestCase
from frappe.utils import flt

from transaction_base_tax.taxes.distribution import distribute_largest_remainder

PRECISION = 1 / 10_000


class _Row(dict):
	"""dict that also exposes keys as attributes, mirroring `frappe._dict`."""

	__getattr__ = dict.get


def make_rows(exact_amounts, precision=0):
	"""Build allocation records from exact amounts, flooring them at `precision`."""
	scale = 10 ** precision
	rows = []
	for idx, amount in enumerate(exact_amounts, start=1):
		floor_value = math.floor(amount * scale) / scale
		rows.append(
			_Row(
				item=_Row(amount=amount, idx=idx),
				amount_floor=floor_value,
				amount_remainder=amount - floor_value,
				allocated=0.0,
			)
		)
	return rows


def run_allocator(rows, target, precision=0):
	distribute_largest_remainder(
		ref_items=rows,
		target_total=target,
		value_field="allocated",
		floor_field="amount_floor",
		remainder_field="amount_remainder",
		precision=precision,
	)
	return [flt(row["allocated"], precision) for row in rows]


def allocate(exact_amounts, target, precision=0):
	return run_allocator(make_rows(exact_amounts, precision), target, precision)


class TestDistributeLargestRemainder(UnitTestCase):
	def test_allocation_always_sums_to_target(self):
		"""3 x 33.33 at 5% is 1.6665 each; the row total is 5 whole units."""
		allocated = allocate([1.6665, 1.6665, 1.6665], target=5)
		self.assertEqual(sum(allocated), 5)
		self.assertEqual(allocated, [2, 2, 1])

	def test_larger_amount_wins_tied_remainder(self):
		"""Two rows sharing a remainder: the larger line takes the extra unit."""
		allocated = allocate([10.5, 20.5], target=31)
		self.assertEqual(sum(allocated), 31)
		self.assertEqual(allocated, [10, 21])

	def test_smaller_remainder_loses_a_unit_when_floors_overshoot(self):
		"""Negative units are taken from the smallest remainder first."""
		rows = make_rows([10.5, 20.5], 0)
		for row in rows:
			row["amount_floor"] = 11.0
		allocated = run_allocator(rows, target=21)
		self.assertEqual(sum(allocated), 21)
		self.assertEqual(allocated, [10, 11])

	def test_tie_is_broken_by_row_index_when_amounts_match(self):
		rows = [
			_Row(item=_Row(amount=10.0, idx=2), amount_floor=0.0, amount_remainder=0.5),
			_Row(item=_Row(amount=10.0, idx=1), amount_floor=0.0, amount_remainder=0.5),
		]
		allocated = run_allocator(rows, target=1)
		self.assertEqual(allocated, [0, 1])

	def test_two_decimal_precision_allocates_cents(self):
		allocated = allocate([1.6666667, 1.6666667, 1.6666666], target=5.0, precision=2)
		self.assertEqual(sum(allocated), 5.0)
		self.assertEqual(allocated, [1.67, 1.67, 1.66])

	def test_exact_target_returns_floors(self):
		self.assertEqual(allocate([10.0, 20.0], target=30), [10, 20])

	def test_spreads_multiple_units_per_row_evenly(self):
		allocated = allocate([25.5, 25.5, 25.5, 25.5], target=102)
		self.assertEqual(sum(allocated), 102)
		self.assertEqual(allocated, [26, 26, 25, 25])

	def test_credit_note_allocates_negative_units(self):
		"""A negative target must still tie out, not overshoot."""
		allocated = allocate([-1.6665, -1.6665, -1.6665], target=-5)
		self.assertEqual(sum(allocated), -5)
		self.assertEqual(len(allocated), 3)

	def test_empty_input_is_a_no_op(self):
		distribute_largest_remainder(
			ref_items=[],
			target_total=10,
			value_field="allocated",
			floor_field="amount_floor",
			remainder_field="amount_remainder",
			precision=0,
		)

	def test_allocator_is_idempotent(self):
		rows = make_rows([1.6665, 1.6665, 1.6665], 0)
		for _ in range(3):
			allocated = run_allocator(rows, target=5)
		self.assertEqual(sum(allocated), 5)
		self.assertEqual(allocated, [2, 2, 1])

	def test_remainders_are_kept_exact(self):
		"""A remainder must never be silenced before ranking."""
		rows = make_rows([1.334, 1.333, 1.333], 0)
		self.assertAlmostEqual(rows[0]["amount_remainder"], 0.334, delta=PRECISION)
		self.assertEqual(run_allocator(rows, target=4), [2, 1, 1])
