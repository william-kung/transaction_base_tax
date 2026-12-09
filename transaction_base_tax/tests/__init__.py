"""Test helpers for ``transaction_base_tax``.

``transaction_base_tax`` is a country-neutral engine: it ships its
regional-override functions but does not register them — a consuming app does
(see ``taiwan_localization``). These tests want the realistic trigger on any
site, including a bare one where only this app is installed, so they inject the
same registration into ``frappe.get_hooks``.

The patch only augments the ``regional_overrides`` lookup (and only when no
``app_name`` filter is given, so a test can still inspect a single app's raw
hooks); every other lookup is delegated unchanged.
"""

import frappe

_ORIGINAL_GET_HOOKS = frappe.get_hooks
_TAX_OVERRIDE_NAMES = ("update_itemised_tax_data", "get_itemised_tax_breakup_data")


def _get_hooks_with_tax_override(hook=None, default="_KEEP_DEFAULT_LIST", app_name=None):
	value = _ORIGINAL_GET_HOOKS(hook, default, app_name)
	if hook != "regional_overrides" or app_name:
		return value

	value = dict(value or {})
	taiwan = dict(value.get("Taiwan") or {})
	for name in _TAX_OVERRIDE_NAMES:
		taiwan.setdefault(
			f"erpnext.controllers.taxes_and_totals.{name}",
			[f"transaction_base_tax.overrides.taxes_and_totals.{name}"],
		)
	value["Taiwan"] = taiwan
	return value


frappe.get_hooks = _get_hooks_with_tax_override

