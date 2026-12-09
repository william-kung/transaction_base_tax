"""Orchestration for the transaction-base tax pass.

Timing matters. The original Taiwan implementation ran from ERPNext's
``get_itemised_tax_breakup_data`` regional hook, which is invoked at the very
end of ``calculate_taxes_and_totals.calculate()`` — *after* ``calculate_totals()``
has already derived ``grand_total`` from the item-base rows. Keeping that timing
is what makes ``grand_total`` stable while the net total and the tax rows are
re-cut underneath it; the residual, if any, is recorded in
``rounding_adjustment`` which ERPNext already knows how to post to a Round Off
account.

The pass is a pure function of ``(items, tax rates, policy)``. It recomputes
absolutely from ``doc.total`` / ``doc.net_total`` and never accumulates, so
running it once or five times per request yields the same numbers.
"""

from frappe.utils import flt

from transaction_base_tax.taxes import policies
from transaction_base_tax.taxes.items import (
	adjust_item_taxables,
	adjust_itemized_amount,
	ensure_item_wise_tax_details,
	reset_state,
	verify_item_wise_allocation,
)
from transaction_base_tax.taxes.reconcile import reconcile_base_currency_rows
from transaction_base_tax.taxes.rows import (
	add_rounding_adjustment,
	adjust_doc,
	adjust_taxes,
	normalize_tax_rows,
	update_doc_total_taxes_and_charges,
)

POLICY_ATTR = "_transaction_base_policy"


def should_process(doc):
	"""Return True when this document needs a transaction-base pass."""
	if doc.doctype == "POS Invoice":
		# POS consolidates into a Sales Invoice which carries the tax table.
		return False

	if not policies.get_settings().enabled:
		return False

	if not doc.get("taxes") or not doc.get("items"):
		return False

	# Nothing to normalize when every row is a fixed ``Actual`` charge: ERPNext
	# already handles those and redistribution only corrupts them.
	if all(tax.charge_type == "Actual" for tax in doc.taxes):
		return False

	# Every row opted out to ERPNext's own per-line tax: leave the document alone.
	if not any(policies.is_transaction_base(doc, tax) for tax in doc.taxes):
		return False

	# A single line with a single tax row cannot differ meaningfully.
	if len(doc.taxes) < 2 and len(doc.items) < 2:
		return False

	return True


def apply_transaction_base(doc):
	"""Re-cut tax rows and line items on a transaction taxable total.

	Returns ``True`` when the document was modified.
	"""
	if not should_process(doc):
		return False

	if not ensure_item_wise_tax_details(doc):
		return False

	settings = policies.get_settings()

	# Fixed `Actual` rows (withholding, NHI) are moved after the percentage rows
	# so an inclusive `On Net Total` tax applies to the net first.
	if settings.move_actual_rows_to_end:
		normalize_tax_rows(doc)

	reset_state(doc)
	policy = policies.resolve_net_total_policy(doc)
	setattr(doc, POLICY_ATTR, policy)

	if policy == policies.POLICY_ABSORB_IN_NET:
		adjust_doc(doc)

	adjust_taxes(doc)
	adjust_item_taxables(doc)
	adjust_itemized_amount(doc)
	update_doc_total_taxes_and_charges(doc)

	if settings.reconcile_base_currency_rows:
		reconcile_base_currency_rows(doc)

	add_rounding_adjustment(doc)
	verify_item_wise_allocation(doc)

	policies.log(
		"transaction_base_tax applied to {0} {1}: policy={2} net_total={3} "
		"total_taxes={4} grand_total={5} rounding_adjustment={6}".format(
			doc.doctype,
			doc.name or "<unsaved>",
			policy,
			flt(doc.net_total),
			flt(doc.total_taxes_and_charges),
			flt(doc.grand_total),
			flt(doc.rounding_adjustment),
		)
	)

	return True


def get_applied_policy(doc):
	return getattr(doc, POLICY_ATTR, None)


__all__ = ["apply_transaction_base", "get_applied_policy", "should_process"]
