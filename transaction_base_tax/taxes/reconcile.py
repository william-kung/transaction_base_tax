"""Keep the company-currency columns tied to the document base totals.

When the document currency differs from the company currency, multiplying each
row independently by ``conversion_rate`` and rounding leaves the item/tax base
columns a minor unit away from ``base_net_total`` / ``base_total_taxes_and_charges``.
The GL then refuses to balance, so the residual is allocated with the same
largest-remainder pass used for the transaction currency.
"""

import math

from frappe import cint
from frappe.utils import flt

from transaction_base_tax.taxes.distribution import distribute_largest_remainder
from transaction_base_tax.taxes.rows import signed_tax_amount_for_total


def reconcile_base_currency_rows(doc):
	"""Align item/tax base rows with document base totals for GL consistency."""
	conversion = flt(doc.conversion_rate) or 1

	item_precision = cint(doc.precision("base_net_amount", "items"))
	tax_precision = cint(doc.precision("base_tax_amount", "taxes"))
	base_total_precision = cint(doc.precision("base_total", "taxes"))

	for item in doc.items:
		exact_base_net = flt(item.net_amount) * conversion
		scale = 10 ** max(item_precision, 0)
		floor_val = math.floor(exact_base_net * scale) / scale
		item.base_net_amount_floor = flt(floor_val, item_precision)
		item.base_net_amount_remainder = flt(exact_base_net - floor_val, 12)

	distribute_largest_remainder(
		ref_items=doc.items,
		target_total=flt(doc.base_net_total),
		value_field="base_net_amount",
		floor_field="base_net_amount_floor",
		remainder_field="base_net_amount_remainder",
		precision=item_precision,
	)

	for item in doc.items:
		item.base_net_rate = (
			flt(item.base_net_amount / item.qty, doc.precision("base_net_rate", "items"))
			if item.qty
			else 0
		)

	# ERPNext stores `base_tax_amount` unsigned; the Deduct sign is applied
	# downstream (GL, reports) via `add_deduct_tax`. Align the largest-remainder
	# against the POSITIVE sum of base amounts, never the signed net total.
	base_added = flt(getattr(doc, "base_taxes_and_charges_added", 0))
	base_deducted = flt(getattr(doc, "base_taxes_and_charges_deducted", 0))
	if base_added or base_deducted:
		positive_total = base_added + base_deducted
	else:
		positive_total = flt(doc.base_total_taxes_and_charges)

	for tax in doc.taxes:
		exact_base_tax = flt(tax.tax_amount) * conversion
		scale = 10 ** max(tax_precision, 0)
		floor_val = math.floor(exact_base_tax * scale) / scale
		tax.base_tax_amount_floor = flt(floor_val, tax_precision)
		tax.base_tax_amount_remainder = flt(exact_base_tax - floor_val, 12)

	distribute_largest_remainder(
		ref_items=doc.taxes,
		target_total=positive_total,
		value_field="base_tax_amount",
		floor_field="base_tax_amount_floor",
		remainder_field="base_tax_amount_remainder",
		precision=tax_precision,
	)

	prev_base_total = None
	for idx, tax in enumerate(doc.taxes):
		tax.base_tax_amount = flt(tax.base_tax_amount, tax_precision)
		tax.base_tax_amount_after_discount_amount = flt(tax.base_tax_amount, tax_precision)

		# Only the running total carries the Deduct sign.
		signed_base_tax = signed_tax_amount_for_total(doc, tax, tax.base_tax_amount)
		if idx == 0:
			tax.base_total = flt(flt(doc.base_net_total) + flt(signed_base_tax), base_total_precision)
		else:
			tax.base_total = flt(
				flt(prev_base_total if prev_base_total is not None else doc.base_net_total)
				+ flt(signed_base_tax),
				base_total_precision,
			)

		prev_base_total = tax.base_total
