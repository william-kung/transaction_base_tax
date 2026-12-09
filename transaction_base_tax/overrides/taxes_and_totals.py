"""Regional override hooks for ERPNext's itemised tax breakup.

ERPNext's ``calculate_taxes_and_totals`` renders ``other_charges_calculation`` by
calling ``get_itemised_tax_breakup_data`` and ``update_itemised_tax_data`` (both
``@erpnext.allow_regional``) at the very end of ``calculate()`` — after
``calculate_totals()`` has derived ``grand_total``. Hooking both here runs the
transaction-base pass through the official regional mechanism, so it reaches
every doctype that renders the itemised breakup without hard-coding a doctype
list, and leaves any other document untouched.

This mirrors the pre-extraction ``taiwan_localization.overrides.taxes_and_totals``
module; the maths now lives in :mod:`transaction_base_tax.taxes.engine`.
"""

import frappe
from erpnext.controllers.taxes_and_totals import get_itemised_tax

from transaction_base_tax.taxes.engine import apply_transaction_base


def update_itemised_tax_data(doc):
	if not frappe.db.get_single_value("Transaction Base Tax Settings", "enabled"):
		return 
	
	"""Regional mutating hook: re-cut the rows on the transaction taxable total.

	``apply_transaction_base`` is idempotent, so running it here as well as in
	:func:`get_itemised_tax_breakup_data` is safe and keeps the numbers stable.
	"""
	apply_transaction_base(doc)


def get_itemised_tax_breakup_data(doc):
	"""Regional hook returning the itemised breakup rows.

	The transaction-base pass runs first so the rows are built from the corrected
	``_item_wise_tax_details``; each line's taxable base and tax then match the
	printed table. When the pass is disabled it is a transparent passthrough to
	ERPNext's own aggregation.
	"""
	
	if frappe.db.get_single_value("Transaction Base Tax Settings", "enabled"):
		apply_transaction_base(doc)
		 
	itemised_tax = get_itemised_tax(doc)
	itemised_tax_data = []
	for item_code, taxes in itemised_tax.items():
		taxable_amount = next(iter(taxes.values())).get("taxable_amount")
		itemised_tax_data.append(
			frappe._dict({"item": item_code, "taxable_amount": taxable_amount, **taxes})
		)

	return itemised_tax_data
