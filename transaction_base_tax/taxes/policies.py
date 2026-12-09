"""Policy and the settings singleton accessor.

Only one thing is user-configurable: ``Transaction Base Tax Settings.enabled``.
When it is ticked, a tax row whose **Tax Calculation Base** is *Transaction Base*
(the default) is computed once on the transaction total and the result is
distributed back to the lines with largest remainder; a row set to *Item Base*
keeps ERPNext's per-line tax. Everything else — net-total absorption, moving
``Actual`` rows to the end, base-currency reconciliation, skipping single-line
documents — is fixed behaviour.
"""

import frappe
from frappe import cint

SETTINGS_DOCTYPE = "Transaction Base Tax Settings"

# Per-row selector on the tax row.
ITEM_BASE = "Item Base"
TRANSACTION_BASE = "Transaction Base"
CALCULATION_BASES = (ITEM_BASE, TRANSACTION_BASE)
ROW_BASE_FIELD = "custom_tax_calculation_base"

POLICY_ROUND_TAX = "Round Tax Only"
POLICY_ABSORB_IN_NET = "Absorb In Net Total"

# Fixed behaviour (not user settings).
NET_TOTAL_SEARCH_WINDOW = 5
MOVE_ACTUAL_ROWS_TO_END = True
RECONCILE_BASE_CURRENCY_ROWS = True
SKIP_SINGLE_ITEM_AND_TAX_ROW = True


def clear_cache():
	"""Drop every cache layer that could hold a stale copy of the settings."""
	if hasattr(frappe.local, "_transaction_base_tax_settings"):
		del frappe.local._transaction_base_tax_settings

	# `get_cached_doc` keeps its own copy; without this a saved change would not
	# be picked up until the cache expired.
	frappe.clear_document_cache(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)


def get_settings():
	"""Return the site settings; only ``enabled`` is user-configurable."""
	if hasattr(frappe.local, "_transaction_base_tax_settings"):
		return frappe.local._transaction_base_tax_settings

	settings = frappe._dict(
		enabled=cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "enabled") or 0),
		net_total_policy=POLICY_ABSORB_IN_NET,
		net_total_search_window=NET_TOTAL_SEARCH_WINDOW,
		move_actual_rows_to_end=MOVE_ACTUAL_ROWS_TO_END,
		reconcile_base_currency_rows=RECONCILE_BASE_CURRENCY_ROWS,
		skip_single_item_and_tax_row=SKIP_SINGLE_ITEM_AND_TAX_ROW,
		enable_debug=0,
	)
	frappe.local._transaction_base_tax_settings = settings
	return settings


def get_row_calculation_base(tax):
	"""The row's calculation base; blank or unknown means *Transaction Base*."""
	base = (tax.get(ROW_BASE_FIELD) or "").strip()
	return base if base in CALCULATION_BASES else TRANSACTION_BASE


def is_transaction_base(doc, tax):
	"""Whether this row is computed on the transaction total.

	``Item Base`` opts the row out to ERPNext's per-line tax; a blank selector
	(or anything unrecognised) inherits the transaction-base default.
	"""
	return get_row_calculation_base(tax) == TRANSACTION_BASE


def resolve_net_total_policy(doc):
	"""Return the effective net-total policy for this document.

	The baseline is *Absorb In Net Total*, where the net total is re-derived to
	absorb the rounding residual. That is only coherent when every percentage row
	is transaction base: an item-base row was already computed against the original
	net total, so re-deriving the net would leave it stale. When such a row shares
	the table we degrade to *Round Tax Only*, which never moves the net total and
	lets any residual land in *Rounding Adjustment*.
	"""
	for tax in doc.get("taxes") or []:
		if tax.charge_type == "Actual":
			continue
		if not is_transaction_base(doc, tax):
			return POLICY_ROUND_TAX

	return POLICY_ABSORB_IN_NET


def log(message, *args, **kwargs):
	"""Opt-in diagnostics, never a file write."""
	if not get_settings().enable_debug:
		return
	frappe.logger("transaction_base_tax").info(message, *args, **kwargs)
