"""Policy seam and the settings singleton accessor.

Only one thing is user-configurable: ``Transaction Base Tax Settings.enabled``.
When it is ticked, every tax row is computed once on the transaction total and
the result is distributed back to the lines with largest remainder. Everything
else — net-total absorption, moving ``Actual`` rows to the end, base-currency
reconciliation, skipping single-line documents — is fixed behaviour.

The single seam :func:`is_transaction_base` is where the planned per-row
``Transaction Base`` / ``Item Base`` selector will plug in. It returns ``True``
for every row today.
"""

import frappe
from frappe import cint

SETTINGS_DOCTYPE = "Transaction Base Tax Settings"

# Kept for the planned per-row selector and for readable call sites.
ITEM_BASE = "Item Base"
TRANSACTION_BASE = "Transaction Base"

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


def is_transaction_base(doc, tax):
	"""Whether this row is computed on the transaction total.

	Every row is transaction-base today. This is the seam for the planned
	per-row ``Transaction Base`` / ``Item Base`` selector: when it lands, this
	reads the row's field instead of returning ``True``.
	"""
	return True


def resolve_net_total_policy(doc):
	"""Return the effective net-total policy (always *Absorb In Net Total*)."""
	return POLICY_ABSORB_IN_NET


def log(message, *args, **kwargs):
	"""Opt-in diagnostics, never a file write."""
	if not get_settings().enable_debug:
		return
	frappe.logger("transaction_base_tax").info(message, *args, **kwargs)
