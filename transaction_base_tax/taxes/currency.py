"""Currency-aware precision helpers.

These are deliberately country-neutral: the allocation precision always follows
``Currency.smallest_currency_fraction_value`` so that currencies without a minor
unit (TWD, JPY) allocate in whole units while two-decimal currencies allocate in
cents.
"""

import frappe
from frappe import cint
from frappe.utils import flt


def get_currency_allocation_precision(doc, fallback_precision):
	"""Return the allocation precision implied by ``doc.currency``.

	``smallest_currency_fraction_value`` of ``1`` means "no minor unit" (TWD, JPY)
	and yields ``0``. ``0.01`` yields ``2``. Anything unusable falls back to the
	docfield precision supplied by the caller.
	"""
	currency = getattr(doc, "currency", None)
	if currency:
		smallest_fraction = flt(
			frappe.db.get_value("Currency", currency, "smallest_currency_fraction_value", cache=True)
		)
		if smallest_fraction >= 1:
			return 0
		if smallest_fraction > 0:
			fraction_str = f"{smallest_fraction:.12f}".rstrip("0")
			if "." in fraction_str:
				return max(0, len(fraction_str.split(".", 1)[1]))

	return cint(fallback_precision)


def get_tax_rounding_precision(doc):
	return get_currency_allocation_precision(doc, doc.precision("tax_amount", "taxes"))


def get_taxable_rounding_precision(doc):
	"""Precision used to allocate a row's taxable base across items.

	A tax *amount* is money and has to respect the currency's smallest fraction,
	but a taxable *base* is a derived ratio: it must be able to reproduce
	``tax.net_amount`` exactly, otherwise the per-item split can never sum back
	to the row it belongs to (e.g. TWD has no minor unit, yet a net total split
	over three lines still carries cents).
	"""
	return max(
		get_currency_allocation_precision(doc, doc.precision("net_amount", "items")),
		cint(doc.precision("net_amount", "taxes")),
	)
