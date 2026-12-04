"""Tax calculation base policies and the settings singleton accessor.

Two orthogonal switches decide what happens to a document:

* **Per tax row** — ``Sales Taxes and Charges.custom_tax_calculation_base``.
  Blank inherits the site default, so installing this app and flipping the
  default to *Transaction Base* immediately reinterprets every existing tax row
  without any data migration.
* **Per site** — ``Transaction Base Tax Settings``. The master ``enabled`` flag
  short-circuits the calculator override so a disabled install is byte-for-byte
  stock ERPNext.
"""

import frappe
from frappe import cint

SETTINGS_DOCTYPE = "Transaction Base Tax Settings"

ITEM_BASE = "Item Base"
TRANSACTION_BASE = "Transaction Base"
CALCULATION_BASES = (ITEM_BASE, TRANSACTION_BASE)

POLICY_ROUND_TAX = "Round Tax Only"
POLICY_ABSORB_IN_NET = "Absorb In Net Total"
POLICY_ABSORB_IN_ROUNDING = "Absorb In Rounding Adjustment"
NET_TOTAL_POLICIES = (POLICY_ROUND_TAX, POLICY_ABSORB_IN_NET, POLICY_ABSORB_IN_ROUNDING)

ROW_BASE_FIELD = "custom_tax_calculation_base"


def _defaults():
	return frappe._dict(
		enabled=0,
		default_calculation_base=ITEM_BASE,
		net_total_policy=POLICY_ROUND_TAX,
		net_total_search_window=5,
		move_actual_rows_to_end=0,
		reconcile_base_currency_rows=1,
		skip_single_item_and_tax_row=1,
		applicable_document_types=["Sales Invoice", "Purchase Invoice"],
		enable_debug=0,
	)


def clear_cache():
	"""Drop every cache layer that could hold a stale copy of the settings."""
	if hasattr(frappe.local, "_transaction_base_tax_settings"):
		del frappe.local._transaction_base_tax_settings

	# `get_cached_doc` keeps its own copy; without this a saved change would not
	# be picked up until the cache expired.
	frappe.clear_document_cache(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE)


def get_settings():
	"""Return the site settings, defaulting safely on a freshly installed site."""
	if hasattr(frappe.local, "_transaction_base_tax_settings"):
		return frappe.local._transaction_base_tax_settings

	settings = _defaults()

	try:
		raw = frappe.get_cached_doc(SETTINGS_DOCTYPE)
	except Exception:
		raw = None

	if raw is not None:
		settings.enabled = cint(raw.get("enabled"))
		settings.default_calculation_base = (
			raw.get("default_calculation_base") or settings.default_calculation_base
		)
		settings.net_total_policy = raw.get("net_total_policy") or settings.net_total_policy
		settings.net_total_search_window = (
			cint(raw.get("net_total_search_window")) or settings.net_total_search_window
		)
		settings.move_actual_rows_to_end = cint(raw.get("move_actual_rows_to_end"))
		settings.reconcile_base_currency_rows = cint(raw.get("reconcile_base_currency_rows"))
		settings.skip_single_item_and_tax_row = cint(raw.get("skip_single_item_and_tax_row"))
		settings.enable_debug = cint(raw.get("enable_debug"))

		rows = raw.get("applicable_document_types") or []
		if rows:
			settings.applicable_document_types = [
				row.get("document_type")
				for row in rows
				if cint(row.get("enabled", 1)) and row.get("document_type")
			]

	frappe.local._transaction_base_tax_settings = settings
	return settings


def get_row_calculation_base(doc, tax):
	"""Resolve one tax row's calculation base, falling back to the site default."""
	base = (tax.get(ROW_BASE_FIELD) or "").strip()
	if base in CALCULATION_BASES:
		return base
	return get_settings().default_calculation_base


def is_transaction_base(doc, tax):
	return get_row_calculation_base(doc, tax) == TRANSACTION_BASE


def is_applicable_doctype(doc):
	settings = get_settings()
	if not settings.enabled:
		return False
	allowed = settings.applicable_document_types
	return not allowed or doc.doctype in allowed


def has_transaction_base_rows(doc):
	return any(is_transaction_base(doc, tax) for tax in doc.get("taxes") or [])


def resolve_net_total_policy(doc):
	"""Return the effective net-total policy for this document.

	Deriving a different net total is only coherent when *every* percentage row
	is transaction base. If an item-base percentage row shares the table, ERPNext
	has already computed it against the original net total, so re-deriving the
	net would leave that row stale. In that case we silently degrade to
	:data:`POLICY_ROUND_TAX`, which never moves the net total.
	"""
	policy = get_settings().net_total_policy
	if policy == POLICY_ROUND_TAX:
		return policy

	for tax in doc.get("taxes") or []:
		if tax.charge_type == "Actual":
			continue
		if not is_transaction_base(doc, tax):
			return POLICY_ROUND_TAX

	return policy


def debug_enabled():
	return bool(get_settings().enable_debug)


def log(message, *args, **kwargs):
	"""Opt-in diagnostics, never a file write."""
	if not debug_enabled():
		return
	frappe.logger("transaction_base_tax").info(message, *args, **kwargs)
