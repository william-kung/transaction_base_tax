"""Push transaction-level amounts down to the line items.

``_item_wise_tax_details`` is the transient list ERPNext builds while computing
taxes. It is the source of truth for the printed tax breakup, so once the
transaction-level tax row amount is fixed it must be re-cut across items with
largest-remainder so the item columns provably add up to the row total.
"""

import math

import frappe
from frappe import cint
from frappe.utils import flt

from transaction_base_tax.taxes.currency import (
	get_tax_rounding_precision,
	get_taxable_rounding_precision,
)
from transaction_base_tax.taxes.distribution import distribute_largest_remainder
from transaction_base_tax.taxes.policies import is_transaction_base
from transaction_base_tax.taxes.rows import signed_tax_amount_for_total

FLOOR_AND_REMAINDER_ADDED = "floor_and_remainder_added"


def ensure_item_wise_tax_details(doc):
	"""Ensure transient ``_item_wise_tax_details`` exists for processing.

	The normal ERPNext calculation flow initialises this list during tax
	computation. For defensive compatibility (direct helper invocation on an
	already-saved document) rebuild a minimal transient structure from the
	persisted ``item_wise_tax_details`` child rows.
	"""
	if getattr(doc, "_item_wise_tax_details", None):
		return True

	table_rows = doc.get("item_wise_tax_details") or []
	if not table_rows:
		return False

	item_by_name = {d.name: d for d in doc.items}
	tax_by_name = {d.name: d for d in doc.taxes}
	rebuilt = []

	for row in table_rows:
		item = item_by_name.get(row.item_row)
		tax = tax_by_name.get(row.tax_row)
		if not item or not tax:
			continue

		rebuilt.append(
			frappe._dict(
				item=item,
				tax=tax,
				rate=flt(row.rate),
				amount=flt(row.amount),
				taxable_amount=flt(row.taxable_amount),
			)
		)

	if not rebuilt:
		return False

	doc._item_wise_tax_details = rebuilt
	return True


def reset_state(doc):
	doc._transaction_base_state = {FLOOR_AND_REMAINDER_ADDED: False}


def _state(doc):
	state = getattr(doc, "_transaction_base_state", None)
	if state is None:
		reset_state(doc)
		state = doc._transaction_base_state
	return state


def _item_key(item):
	"""Identify a line item across the transient tax detail records.

	Keying by ``name`` alone is not enough: the calculator runs while the document
	is still unsaved, so every line has ``name = None`` and all of them would
	collapse into a single bucket. Fall back to the row index, then to object
	identity.
	"""
	if item is None:
		return None

	name = item.get("name") if isinstance(item, dict) else getattr(item, "name", None)
	if name:
		return ("name", name)

	idx = cint(item.get("idx") if isinstance(item, dict) else getattr(item, "idx", None))
	if idx:
		return ("idx", idx)

	return ("obj", id(item))


def add_floor_and_remainders(doc):
	"""Annotate every item/tax pair with its exact amount, floor and remainder.

	The exact amount is derived from ratios, never from the already-rounded
	``_item_wise_tax_details.amount``, which keeps the whole pass idempotent.
	"""
	state = _state(doc)
	if state.get(FLOOR_AND_REMAINDER_ADDED):
		return

	taxable_precision = get_taxable_rounding_precision(doc)
	amount_precision = get_tax_rounding_precision(doc)
	taxable_scale = 10 ** max(taxable_precision, 0)
	amount_scale = 10 ** max(amount_precision, 0)

	multiplier = (doc.total / doc.net_total) if doc.net_total else 0

	tax_rows = sorted(doc.taxes, key=lambda t: cint(t.idx))
	# Position within the table, used to pair a detail record with its tax row
	# without relying on `idx` being populated and unique.
	tax_slot = {id(tax): i + 1 for i, tax in enumerate(tax_rows)}

	rows_by_item = {}
	for rec in doc._item_wise_tax_details:
		key = _item_key(rec.get("item"))
		slot = tax_slot.get(id(rec.get("tax")))
		if key is None or slot is None:
			continue
		rows_by_item.setdefault(key, {})[slot] = rec

	for item in doc.items:
		item_rows = rows_by_item.get(_item_key(item)) or {}
		if not item_rows:
			continue

		running = {}
		item_exact_net = (flt(item.amount) / multiplier) if multiplier else flt(item.net_amount)

		for i, tax in enumerate(tax_rows):
			rec = item_rows.get(tax_slot[id(tax)])
			if not rec:
				continue

			exact_taxable_amount = 0.0
			exact_amount = 0.0
			rate = flt(rec.rate) / 100

			if rec.tax.charge_type == "On Net Total":
				exact_taxable_amount = item_exact_net
				exact_amount = exact_taxable_amount * rate

			elif rec.tax.charge_type == "On Previous Row Total":
				prev = running.get(cint(rec.tax.row_id))
				exact_taxable_amount = flt(prev.get("total")) if prev else 0.0
				exact_amount = exact_taxable_amount * rate

			elif rec.tax.charge_type == "On Previous Row Amount":
				prev = running.get(cint(rec.tax.row_id))
				exact_taxable_amount = flt(prev.get("amount")) if prev else 0.0
				exact_amount = exact_taxable_amount * rate

			elif rec.tax.charge_type == "On Item Quantity":
				exact_taxable_amount = flt(rec.tax.rate) * flt(item.qty)
				exact_amount = flt(rec.tax.rate) * flt(item.qty)

			elif rec.tax.charge_type == "Actual":
				actual = flt(rec.tax.tax_amount, amount_precision)
				exact_taxable_amount = 0.0
				exact_amount = (
					flt(item_exact_net) * actual / flt(doc.net_total) if flt(doc.net_total) else 0.0
				)

			if getattr(rec.tax, "add_deduct_tax", None) == "Deduct":
				exact_amount *= -1.0

			if i == 0:
				exact_total = item_exact_net + exact_amount
			else:
				prev_tax = tax_rows[i - 1]
				exact_total = flt(running.get(cint(prev_tax.idx), {}).get("total")) + exact_amount

			running[cint(tax.idx)] = {
				"taxable_amount": exact_taxable_amount,
				"amount": exact_amount,
				"total": exact_total,
			}

			taxable_amount_floor = math.floor(exact_taxable_amount * taxable_scale) / taxable_scale
			amount_floor = math.floor(exact_amount * amount_scale) / amount_scale

			rec.update(
				{
					"account_head": rec.tax.account_head,
					"charge_type": rec.tax.charge_type,
					"inclusive": True if cint(rec.tax.included_in_print_rate) == 1 else False,
					"amount_floor": flt(amount_floor, amount_precision),
					"amount_remainder": flt(exact_amount - amount_floor, 12),
					"taxable_amount_floor": flt(taxable_amount_floor, taxable_precision),
					"taxable_amount_remainder": flt(exact_taxable_amount - taxable_amount_floor, 12),
				}
			)

	state[FLOOR_AND_REMAINDER_ADDED] = True


# Charge types whose amount is a fixed rate applied to a base. Only those can be
# coupled to the allocated base; ``Actual`` and ``On Item Quantity`` cannot.
COUPLED_CHARGE_TYPES = (
	"On Net Total",
	"On Previous Row Total",
	"On Previous Row Amount",
)


def _coupling_sign(tax):
	return -1.0 if getattr(tax, "add_deduct_tax", None) == "Deduct" else 1.0


def _allocated_base(rec, tax, running):
	"""Return the base this line actually received for a rate-based row.

	``add_floor_and_remainders`` derives the exact amount from the document-wide
	``total / net_total`` ratio. That ratio is not what the line was finally
	allocated, so rounding the two independently can hand the larger tax to the
	smaller base (taxable 951 + tax 48 sitting next to taxable 953 + tax 47).
	Reading the base back from the allocation keeps every line's tax
	proportional to its own taxable amount.
	"""
	item_key = _item_key(rec.get("item"))

	if tax.charge_type == "On Net Total":
		return flt(rec.get("taxable_amount"))
	if tax.charge_type == "On Previous Row Total":
		return flt(running["total"].get(item_key))
	if tax.charge_type == "On Previous Row Amount":
		return flt(running["amount"].get(item_key))
	return None


def couple_floors_to_allocated_base(doc, tax, ref_items, running):
	"""Re-derive each line's floor/remainder from the base it was allocated.

	Returns ``False`` for charge types that are not rate-on-base, leaving the
	floors computed by ``add_floor_and_remainders`` untouched.
	"""
	if tax.charge_type not in COUPLED_CHARGE_TYPES:
		return False

	amount_precision = get_tax_rounding_precision(doc)
	scale = 10 ** max(amount_precision, 0)
	rate = flt(tax.rate) / 100 * _coupling_sign(tax)

	for rec in ref_items:
		base = _allocated_base(rec, tax, running)
		if base is None:
			continue

		exact_amount = base * rate
		floor = math.floor(exact_amount * scale) / scale
		rec["amount_floor"] = flt(floor, amount_precision)
		rec["amount_remainder"] = flt(exact_amount - floor, 12)

	return True


def track_allocated_running_totals(tax, ref_items, running):
	"""Record the allocated per-line amounts for cascading rows.

	``On Previous Row Total`` / ``On Previous Row Amount`` resolve their base
	from the previous row, so the running values have to be the *allocated*
	figures rather than the exact pre-rounding ones.
	"""
	carry_previous = tax.charge_type in ("Actual", "On Item Quantity")

	for rec in ref_items:
		item_key = _item_key(rec.get("item"))
		if item_key is None:
			continue

		amount = flt(rec.get("amount"))
		previous_total = flt(running["total"].get(item_key))
		base = previous_total if carry_previous else flt(rec.get("taxable_amount"))

		running["amount"][item_key] = amount
		running["total"][item_key] = flt(base + amount, 12)


def adjust_item_taxables(doc):
	"""Re-cut each transaction-base row's taxable base across its items."""
	add_floor_and_remainders(doc)
	taxable_precision = get_taxable_rounding_precision(doc)

	for tax in doc.taxes:
		if not is_transaction_base(doc, tax):
			continue

		ref_items = [itm for itm in doc._item_wise_tax_details if itm.get("tax") == tax]
		if not ref_items:
			continue

		# `On Item Quantity` has no document-net taxable base in ERPNext.
		if tax.charge_type == "On Item Quantity":
			for rec in ref_items:
				rec.taxable_amount = rec.taxable_amount_floor
			continue

		distribute_largest_remainder(
			ref_items=ref_items,
			target_total=flt(tax.net_amount),
			value_field="taxable_amount",
			floor_field="taxable_amount_floor",
			remainder_field="taxable_amount_remainder",
			precision=taxable_precision,
		)

	# For an inclusive tax the line "amount" is the gross; the net amount shown
	# on the item row has to come back out of the allocated taxable base so that
	# sum(items.net_amount) == doc.net_total.
	for item in doc.items:
		item_key = _item_key(item)
		ref_item = next(
			(
				itm
				for itm in doc._item_wise_tax_details
				if _item_key(itm.get("item")) == item_key
				and itm.tax.charge_type == "On Net Total"
				and cint(itm.tax.included_in_print_rate) == 1
				and is_transaction_base(doc, itm.tax)
			),
			None,
		)
		if not ref_item:
			continue

		item.net_amount = ref_item.taxable_amount
		item.net_rate = item.net_amount / item.qty if item.qty else 0
		item.base_net_amount = flt(
			item.net_amount * doc.conversion_rate,
			doc.precision("base_net_amount", "items"),
		)
		item.base_net_rate = flt(
			item.net_rate * doc.conversion_rate,
			doc.precision("base_net_rate", "items"),
		)


def adjust_itemized_amount(doc):
	"""Re-cut each transaction-base row's tax amount across its items.

	Each line's tax is derived from the taxable base that line was allocated,
	never from the document-wide ratio, so a larger base can no longer end up
	carrying the smaller tax share.
	"""
	add_floor_and_remainders(doc)
	tax_precision = get_tax_rounding_precision(doc)

	# Running allocated values, needed by `On Previous Row *` rows. The whole
	# table is walked in `idx` order so the cascade always sees final figures.
	running = {"amount": {}, "total": {}}

	for tax in sorted(doc.taxes, key=lambda row: cint(row.idx)):
		ref_items = [tx for tx in doc._item_wise_tax_details if tx.get("tax") == tax]
		if not ref_items:
			continue

		transaction_base = is_transaction_base(doc, tax)

		if transaction_base:
			couple_floors_to_allocated_base(doc, tax, ref_items, running)
			distribute_largest_remainder(
				ref_items=ref_items,
				target_total=signed_tax_amount_for_total(doc, tax, tax.tax_amount),
				value_field="amount",
				floor_field="amount_floor",
				remainder_field="amount_remainder",
				precision=tax_precision,
			)

		track_allocated_running_totals(tax, ref_items, running)


def check_coupling(doc, tax, ref_items, tax_precision):
	"""Return the coupling faults of one row (empty list when consistent).

	Two things are asserted: a line's tax must match its own taxable base within
	the residue the residual pass can move, and a strictly larger taxable base
	must never carry a strictly smaller tax. A split like taxable 951 + tax 48
	next to taxable 953 + tax 47 violates both.
	"""
	if tax.charge_type not in COUPLED_CHARGE_TYPES:
		return []

	scale = 10 ** max(tax_precision, 0)
	step = 1 / scale
	sign = _coupling_sign(tax)
	rate = flt(tax.rate) / 100 * sign

	lines = []
	for rec in ref_items:
		taxable = flt(rec.get("taxable_amount"))
		amount = flt(rec.get("amount"))
		lines.append((taxable, amount, flt(taxable * rate)))

	# Large residuals are handed out as whole rounds to every line, so the
	# tolerance has to grow with them instead of assuming a single unit.
	floor_sum = sum(math.floor(exact * scale) / scale for _, _, exact in lines)
	target = flt(signed_tax_amount_for_total(doc, tax, tax.tax_amount), tax_precision)
	rounds = abs(int(round((target - floor_sum) * scale))) // max(len(lines), 1)
	tolerance = step * (rounds + 1) + step / 2

	faults = []
	for taxable, amount, exact in lines:
		if abs(amount - exact) > tolerance:
			faults.append(
				f"taxable {taxable} carries {amount} instead of {flt(exact, tax_precision)}"
			)

	for small_taxable, small_amount, _ in lines:
		for large_taxable, large_amount, _ in lines:
			inverted = sign * large_amount < sign * small_amount
			if large_taxable > small_taxable + step / 2 and inverted:
				faults.append(
					f"larger taxable {large_taxable} carries {large_amount} while "
					f"smaller taxable {small_taxable} carries {small_amount}"
				)

	return faults


def verify_item_wise_allocation(doc):
	"""Assert the item-wise breakup ties back to the tax rows.

	ERPNext raises a hard error when ``_item_wise_tax_details`` does not sum to
	the row amount, so we surface the same invariant here with a clearer message
	before ERPNext gets a chance to fail opaquely. The per-line coupling is
	checked too, because a breakup whose columns add up can still be misleading.
	"""
	tax_precision = get_tax_rounding_precision(doc)
	mismatches = []
	coupling_faults = []

	for tax in doc.taxes:
		if not is_transaction_base(doc, tax):
			continue
		ref_items = [rec for rec in doc._item_wise_tax_details if rec.get("tax") == tax]
		expected = flt(
			signed_tax_amount_for_total(doc, tax, tax.tax_amount), tax_precision
		)
		allocated = flt(
			sum(flt(rec.get("amount")) for rec in ref_items),
			tax_precision,
		)
		if abs(allocated - expected) > (1 / (10 ** max(tax_precision, 0))) / 2:
			mismatches.append((tax.idx, expected, allocated))

		for fault in check_coupling(doc, tax, ref_items, tax_precision):
			coupling_faults.append(f"row {tax.idx}: {fault}")

	if mismatches:
		frappe.throw(
			"Transaction Base Tax could not distribute row amounts to line items "
			f"without a rounding remainder: {0}".format(
				", ".join(f"row {idx}: expected {exp} got {got}" for idx, exp, got in mismatches)
			)
		)

	if coupling_faults:
		frappe.throw(
			"Transaction Base Tax produced an item-wise breakup that does not follow "
			"each line's taxable base: {0}".format("; ".join(coupling_faults))
		)

