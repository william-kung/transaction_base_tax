"""Deterministic largest-remainder allocation.

The whole point of transaction-level tax is that the tax is computed **once** on
the transaction taxable total and must then be pushed down to the line items
without losing or inventing a single minor unit. Rounding each row
independently cannot guarantee that, so we use largest-remainder:

1. Floor every row to the allocation precision.
2. Count how many minor units are still missing to reach the target.
3. Hand those units out, one at a time, in a deterministic rank order.

Rank order (descending remainder, then larger original amount, then row index)
keeps repeated calculations stable and makes the split reproducible across
saves, reports and PDFs.
"""

from frappe import cint
from frappe.utils import flt


def _set_value(rec, fieldname, value):
	if isinstance(rec, dict):
		rec[fieldname] = value
	else:
		setattr(rec, fieldname, value)


def _get_value(rec, fieldname, default=0):
	if isinstance(rec, dict):
		return rec.get(fieldname, default)
	return getattr(rec, fieldname, default)


def _item_ref(rec):
	""""Return the owning item/document row of an allocation record."""
	return getattr(rec, "item", None) or rec


def _rank(ref_items, remainder_field, descending):
	"""Deterministic allocation order.

	Primary key is the fractional remainder; the secondary key is the item's
	original transaction amount so that when two rows share a remainder (e.g.
	both end in ``.69``) the larger line wins the extra minor unit. Final
	tie-break is the row index, negated so ``idx`` 1 outranks ``idx`` 2.
	"""

	def key(rec):
		item = _item_ref(rec)
		return (
			flt(getattr(rec, remainder_field, 0)),
			flt(getattr(item, "amount", 0)),
			-cint(getattr(item, "idx", 0)),
		)

	return sorted(ref_items, key=key, reverse=descending)


def distribute_largest_remainder(
	ref_items,
	target_total,
	value_field,
	floor_field,
	remainder_field,
	precision=0,
):
	"""Allocate ``target_total`` across ``ref_items`` exactly.

	``ref_items`` may be plain dicts or objects (``frappe._dict`` works either
	way). For every record the caller must have already populated
	``floor_field`` and ``remainder_field``; this function writes the final
	allocation into ``value_field``.
	"""
	precision = cint(precision)
	scale = 10 ** max(precision, 0)
	step = 1 / scale

	for rec in ref_items:
		_set_value(rec, value_field, flt(_get_value(rec, floor_field, 0), precision))

	if not ref_items:
		return

	sum_floor = sum(flt(_get_value(rec, floor_field, 0)) for rec in ref_items)
	units = int(round((flt(target_total) - sum_floor) * scale))
	if not units:
		return

	count = len(ref_items)
	direction = 1 if units > 0 else -1
	ranked = _rank(ref_items, remainder_field, descending=units > 0)

	# Spread complete rounds evenly first, then hand the leftover units to the
	# top-ranked rows. Uses divmod so tallies stay exact for large invoices.
	full_rounds, extra = divmod(abs(units), count)
	if full_rounds:
		delta = direction * full_rounds * step
		for rec in ranked:
			_set_value(rec, value_field, flt(_get_value(rec, value_field, 0) + delta, precision))

	delta = direction * step
	for rec in ranked[:extra]:
		_set_value(rec, value_field, flt(_get_value(rec, value_field, 0) + delta, precision))
