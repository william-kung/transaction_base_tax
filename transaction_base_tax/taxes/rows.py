"""Recompute tax rows on a transaction taxable total.

Everything here is row-filtered: a row whose calculation base resolves to
*Item Base* is left exactly as ERPNext computed it. The cumulative ``total``
chain is always rebuilt across the whole table, because that chain is what
``grand_total`` and every GL entry depend on.
"""

from frappe import cint
from frappe.utils import flt

from transaction_base_tax.taxes.currency import get_tax_rounding_precision
from transaction_base_tax.taxes.policies import get_settings, is_transaction_base

PURCHASE_DOCTYPES = (
	"Purchase Order",
	"Purchase Invoice",
	"Purchase Receipt",
	"Supplier Quotation",
)


def signed_tax_amount_for_total(doc, tax, tax_amount):
	"""Return the amount contributing to the cumulative document total.

	Mirrors ERPNext ``get_tax_amount_if_for_valuation_or_deduction``:

	* ``Valuation`` category contributes nothing to the document total.
	* On buying doctypes a ``Deduct`` charge is subtracted.

	The ``Deduct`` flip must not depend on ``category`` being set: plain tax
	rows leave it empty, and testing the category first would silently add a
	withholding instead of subtracting it.
	"""
	tax_amount = flt(tax_amount)
	if getattr(tax, "category", None) == "Valuation":
		return 0.0
	if doc.doctype in PURCHASE_DOCTYPES and getattr(tax, "add_deduct_tax", None) == "Deduct":
		tax_amount *= -1.0
	return tax_amount


def get_tax_row(doc, row_id):
	idx = cint(row_id)
	if not idx:
		return None
	return next((row for row in doc.taxes if cint(row.idx) == idx), None)


def calculate_qty_tax_amount(tax, doc):
	"""Quantity-based tax amount, aggregated per item like ERPNext does."""
	rate = flt(tax.rate)
	amount = 0.0
	for item in doc.items:
		amount += rate * flt(item.qty)
	return flt(amount, get_tax_rounding_precision(doc))


def normalize_tax_rows(doc):
	"""Order and number the tax table so its cumulative totals stay meaningful.

	Fixed ``Actual`` rows (withholding, NHI style deductions) are moved after the
	percentage rows so an inclusive ``On Net Total`` tax is applied to the net
	first and its cumulative ``total`` reflects the gross rather than a figure
	already reduced by the withholdings.

	Numbering is normalised too: re-appended ``Actual`` rows and the ERPNext
	withholding flow can leave duplicate or stale ``idx``, and several helpers
	project by ``tax.idx``.
	"""
	doc.taxes = sorted(doc.taxes, key=lambda tax: 1 if tax.charge_type == "Actual" else 0)
	for i, tax in enumerate(doc.taxes, 1):
		tax.idx = i


def build_multiplier_context(doc):
	"""Build the inclusive fraction context, mirroring ERPNext semantics.

	For inclusive-tax back-calculation ERPNext derives each row's
	``tax_fraction_for_current_item`` and cumulative
	``grand_total_fraction_for_current_item``.

	Behaviour mirrored here:

	* ``On Item Quantity`` contributes *no* tax fraction.
	* Rows referencing a previous row use that row's fraction /
	  grand-total-fraction respectively.
	* Deduct rows invert their sign.
	"""
	tx_dict = {}
	grand_total_fraction = 1.0

	for tax in doc.taxes:
		idx = cint(tax.idx)
		included = cint(tax.included_in_print_rate) == 1
		rate = flt(tax.rate) / 100
		tax_fraction = 0.0

		if included:
			if tax.charge_type == "On Net Total":
				tax_fraction = rate

			elif tax.charge_type == "On Previous Row Amount":
				prev_tx = tx_dict.get(cint(tax.row_id))
				if prev_tx:
					tax_fraction = rate * flt(prev_tx.get("tax_fraction"))

			elif tax.charge_type == "On Previous Row Total":
				prev_tx = tx_dict.get(cint(tax.row_id))
				if prev_tx:
					tax_fraction = rate * flt(prev_tx.get("grand_total_fraction"))

			# On Item Quantity has no fraction component in ERPNext.

		if getattr(tax, "add_deduct_tax", None) == "Deduct":
			tax_fraction *= -1.0

		grand_total_fraction += tax_fraction

		tx_dict[idx] = {
			"charge_type": tax.charge_type,
			"inclusive": included,
			"tax_fraction": tax_fraction,
			"grand_total_fraction": grand_total_fraction,
		}

	return tx_dict


def base_doc_net_total(doc):
	"""Solve the net total algebraically from the inclusive gross total."""
	tx_dict = build_multiplier_context(doc)

	multiplier = 1.0 + sum(
		flt(row.get("tax_fraction")) for row in tx_dict.values() if row.get("inclusive")
	)

	sum_qty_tax = sum(
		flt(calculate_qty_tax_amount(t, doc))
		* (-1.0 if getattr(t, "add_deduct_tax", None) == "Deduct" else 1.0)
		for t in doc.taxes
		if t.charge_type == "On Item Quantity" and cint(t.included_in_print_rate) == 1
	)

	total_remove_qty_tax = flt(doc.total) - sum_qty_tax
	return (flt(total_remove_qty_tax) / multiplier) if multiplier else 0.0


def project_total_taxes_for_net(doc, candidate_net_total):
	"""Project total taxes for a candidate net total without mutating the doc."""
	tax_precision = get_tax_rounding_precision(doc)
	total_precision = doc.precision("total", "taxes")
	net_precision = doc.precision("net_amount", "taxes")

	prev_total = None
	projected = {}
	total_taxes = 0.0

	for idx, tax in enumerate(doc.taxes):
		charge_type = tax.charge_type
		taxable = 0.0
		tax_amount = 0.0

		if charge_type == "On Net Total":
			taxable = flt(candidate_net_total, net_precision)
			tax_amount = flt(taxable * flt(tax.rate) / 100, tax_precision)

		elif charge_type == "On Previous Row Total":
			previous_tax = projected.get(cint(tax.row_id))
			if not previous_tax:
				continue
			taxable = flt(previous_tax.get("total"), net_precision)
			tax_amount = flt(taxable * flt(tax.rate) / 100, tax_precision)

		elif charge_type == "On Previous Row Amount":
			previous_tax = projected.get(cint(tax.row_id))
			if not previous_tax:
				continue
			taxable = flt(previous_tax.get("tax_amount"), net_precision)
			tax_amount = flt(taxable * flt(tax.rate) / 100, tax_precision)

		elif charge_type == "On Item Quantity":
			taxable = 0.0
			tax_amount = calculate_qty_tax_amount(tax, doc)

		elif charge_type == "Actual":
			taxable = 0.0
			tax_amount = flt(tax.tax_amount, tax_precision)

		signed_tax_amount = signed_tax_amount_for_total(doc, tax, tax_amount)
		if idx == 0:
			total = flt(candidate_net_total + signed_tax_amount, total_precision)
		else:
			total = flt(
				(prev_total if prev_total is not None else candidate_net_total) + signed_tax_amount,
				total_precision,
			)

		prev_total = total
		projected[cint(tax.idx)] = {
			"tax_amount": tax_amount,
			"total": total,
		}
		total_taxes += flt(signed_tax_amount)

	return flt(total_taxes, doc.precision("total_taxes_and_charges"))



def choose_optimized_net_total(doc, base_exact_net_total):
	"""Choose a nearby candidate net total that minimises rounding adjustment.

	Primary objective: minimise ``abs(rounding_adjustment)``.
	Secondary objective: stay closest to the algebraic inclusive solve.
	Final tie-break: prefer the higher net total.
	"""
	window = cint(get_settings().net_total_search_window) or 5
	net_precision = cint(doc.precision("net_total"))
	base_net_total = flt(base_exact_net_total, net_precision)

	# Keep the blast radius small: only inclusive taxes need net absorption.
	if not any(cint(t.included_in_print_rate) == 1 for t in doc.taxes):
		return base_net_total

	target_grand_total = flt(doc.grand_total or doc.total, doc.precision("grand_total"))
	if not target_grand_total:
		return base_net_total

	target_base_grand_total = flt(
		doc.base_grand_total or (target_grand_total * flt(doc.conversion_rate or 1)),
		doc.precision("base_grand_total"),
	)
	foreign_currency = bool(
		getattr(doc, "currency", None)
		and getattr(doc, "company_currency", None)
		and doc.currency != doc.company_currency
	)

	candidates = []
	seen = set()
	base_int = int(round(base_net_total))

	for offset in range(-window, window + 1):
		candidate = max(0, base_int + offset)
		if candidate in seen:
			continue
		seen.add(candidate)
		candidates.append(flt(candidate, net_precision))

	if base_net_total not in seen:
		candidates.append(base_net_total)

	best_candidate = base_net_total
	best_score = None

	for candidate in candidates:
		total_taxes = project_total_taxes_for_net(doc, candidate)
		doc_variance = flt(
			target_grand_total - (flt(candidate) + flt(total_taxes)),
			doc.precision("rounding_adjustment"),
		)

		if foreign_currency:
			candidate_base_net_total = flt(
				flt(candidate) * flt(doc.conversion_rate or 1),
				doc.precision("base_net_total"),
			)
			candidate_base_total_taxes = flt(
				flt(total_taxes) * flt(doc.conversion_rate or 1),
				doc.precision("base_total_taxes_and_charges"),
			)
			base_variance = flt(
				target_base_grand_total
				- (flt(candidate_base_net_total) + flt(candidate_base_total_taxes)),
				doc.precision("base_rounding_adjustment"),
			)
			score = (
				abs(flt(doc_variance)),
				abs(flt(base_variance)),
				abs(flt(candidate) - flt(base_exact_net_total)),
				-float(candidate),
			)
		else:
			score = (
				abs(flt(doc_variance)),
				abs(flt(candidate) - flt(base_exact_net_total)),
				-float(candidate),
			)

		if best_score is None or score < best_score:
			best_score = score
			best_candidate = candidate

	return flt(best_candidate, net_precision)


def doc_net_total(doc):
	return choose_optimized_net_total(doc, base_doc_net_total(doc))


def adjust_doc(doc):
	"""Absorb the rounding residual into the net total (Taiwan baseline policy)."""
	conversion = doc.conversion_rate or 1
	doc.net_total = doc_net_total(doc)
	doc.base_net_total = flt(doc.net_total * conversion, doc.precision("base_net_total"))


def compute_transaction_base_row(doc, tax, net_precision, tax_precision):
	"""Compute one transaction-base row against the document taxable total."""
	charge_type = tax.charge_type
	taxable = 0.0
	tax_amount = 0.0

	if charge_type == "On Net Total":
		taxable = flt(doc.net_total, net_precision)
		tax_amount = flt(taxable * flt(tax.rate) / 100, tax_precision)

	elif charge_type == "On Previous Row Total":
		previous_tax = get_tax_row(doc, tax.row_id)
		if previous_tax:
			taxable = flt(previous_tax.total, net_precision)
			tax_amount = flt(taxable * flt(tax.rate) / 100, tax_precision)

	elif charge_type == "On Previous Row Amount":
		previous_tax = get_tax_row(doc, tax.row_id)
		if previous_tax:
			taxable = flt(previous_tax.tax_amount, net_precision)
			tax_amount = flt(taxable * flt(tax.rate) / 100, tax_precision)

	elif charge_type == "On Item Quantity":
		# As per ERPNext, current_net_amount is not summed for qty-based rows.
		taxable = 0.0
		tax_amount = calculate_qty_tax_amount(tax, doc)

	elif charge_type == "Actual":
		taxable = 0.0
		tax_amount = flt(tax.tax_amount, tax_precision)

	return taxable, tax_amount



def adjust_taxes(doc):
	"""Recompute transaction-base rows and rebuild the cumulative total chain.

	Tax row ``total`` progression matches ERPNext:

	* first row: ``net_total`` + row tax amount
	* later rows: previous row ``total`` + row tax amount
	"""
	tax_precision = get_tax_rounding_precision(doc)
	total_precision = doc.precision("total", "taxes")
	net_precision = doc.precision("net_amount", "taxes")
	conversion_rate = doc.conversion_rate or 1

	prev_total = None
	for idx, tax in enumerate(doc.taxes):
		if is_transaction_base(doc, tax):
			taxable, tax_amount = compute_transaction_base_row(doc, tax, net_precision, tax_precision)
			tax.net_amount = taxable
			tax.tax_amount = tax_amount
			tax.tax_amount_after_discount_amount = tax_amount

		signed_tax_amount = signed_tax_amount_for_total(doc, tax, tax.tax_amount)
		if idx == 0:
			tax.total = flt(doc.net_total + signed_tax_amount, total_precision)
		else:
			tax.total = flt(
				(prev_total if prev_total is not None else doc.net_total) + signed_tax_amount,
				total_precision,
			)
		prev_total = tax.total

		tax.base_net_amount = flt(flt(tax.net_amount) * conversion_rate, tax_precision)
		tax.base_total = flt(tax.total * conversion_rate, tax_precision)
		tax.base_tax_amount = flt(flt(tax.tax_amount) * conversion_rate, tax_precision)
		tax.base_tax_amount_after_discount_amount = flt(
			flt(tax.tax_amount_after_discount_amount) * conversion_rate, tax_precision
		)


def update_doc_total_taxes_and_charges(doc):
	total = sum(signed_tax_amount_for_total(doc, tax, tax.tax_amount) for tax in doc.taxes)

	doc.total_taxes_and_charges = flt(total, doc.precision("total_taxes_and_charges"))
	doc.base_total_taxes_and_charges = flt(
		doc.total_taxes_and_charges * doc.conversion_rate,
		doc.precision("base_total_taxes_and_charges"),
	)


def add_rounding_adjustment(doc):
	"""Reconcile ``rounded_total`` against ``net_total + total_taxes``.

	``grand_total`` is intentionally left alone: it is what ERPNext derived from
	the line items and remains the figure the customer was quoted. Once the tax
	rows have been re-cut on the transaction total, the difference has to land
	somewhere or the GL would not balance, and ``rounding_adjustment`` is the
	only field ERPNext already posts to a Round Off account.

	The sign follows ERPNext's own convention, ``rounded_total = grand_total +
	rounding_adjustment``, so the adjustment is ``(net + taxes) - grand_total``
	and the resulting ``rounded_total`` is exactly the sum of the document's own
	net and tax rows. Writing it the other way round would leave the receivable
	one residual away from the ledger's income and tax credits.

	ERPNext also uses ``rounding_adjustment`` for the *currency* round-off
	(``rounded_total - grand_total``), so it is only overwritten when a residual
	actually exists. ``rounded_total`` is refreshed alongside it to keep the pair
	consistent, otherwise the receivable would be posted at a stale rounded
	total.

	Kept idempotent: the engine can run several times in one request path, and
	this must never accumulate.
	"""
	doc_precision = doc.precision("rounding_adjustment")
	base_precision = doc.precision("base_rounding_adjustment")
	residual = flt(
		flt(flt(doc.net_total) + flt(doc.total_taxes_and_charges)) - flt(doc.grand_total),
		doc_precision,
	)
	conversion = flt(doc.conversion_rate) or 1
	base_residual = flt(
		flt(flt(doc.base_net_total) + flt(doc.base_total_taxes_and_charges))
		- flt(doc.base_grand_total),
		base_precision,
	)
	if not base_residual:
		# Base-currency precision can collapse a residual that still exists in the
		# transaction currency. ERPNext only posts the Round Off entry when both
		# figures are set, so mirror the document figure instead of posting half
		# an entry.
		base_residual = flt(residual * conversion, base_precision)

	if not residual and not base_residual:
		return

	# A base-only residual (per-row base amounts rounding away from
	# `base_grand_total` on a foreign-currency document) must not disturb the
	# transaction-currency figures ERPNext already settled on.
	if residual:
		doc.rounding_adjustment = residual
		if doc.meta.get_field("rounded_total"):
			doc.rounded_total = flt(
				flt(doc.grand_total) + flt(doc.rounding_adjustment),
				doc.precision("rounded_total"),
			)

	doc.base_rounding_adjustment = base_residual
	if doc.meta.get_field("base_rounded_total"):
		doc.base_rounded_total = flt(
			flt(doc.base_grand_total) + flt(doc.base_rounding_adjustment),
			doc.precision("base_rounded_total"),
		)

