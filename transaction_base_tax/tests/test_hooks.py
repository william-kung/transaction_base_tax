# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Wiring checks: the engine ships override functions but does not self-register.

This app is a country-neutral engine. A consuming app wires it into ERPNext by
registering the override functions in its own ``regional_overrides``; these
guards pin that this app stays inert (registers no hooks of its own) while the
functions it exports remain resolvable.
"""

from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

OVERRIDE_FUNCTIONS = ("update_itemised_tax_data", "get_itemised_tax_breakup_data")
MODULE = "transaction_base_tax.overrides.taxes_and_totals"


class HookWiringTest(IntegrationTestCase):
	def test_this_app_registers_no_regional_overrides(self):
		# A consumer app picks the region; this app must stay inert.
		self.assertFalse(frappe.get_hooks("regional_overrides", app_name="transaction_base_tax"))

	def test_the_override_functions_resolve(self):
		for name in OVERRIDE_FUNCTIONS:
			self.assertTrue(callable(frappe.get_attr(f"{MODULE}.{name}")))

	def test_the_doctype_extension_hook_is_gone(self):
		# The regional override replaces the hard-coded doctype mixin entirely.
		self.assertFalse(frappe.get_hooks("extend_doctype_class", app_name="transaction_base_tax"))

	def test_the_apps_screen_logo_exists(self):
		entry = next(
			row
			for row in frappe.get_hooks("add_to_apps_screen")
			if row.get("name") == "transaction_base_tax"
		)
		logo = entry["logo"].replace("/assets/transaction_base_tax/", "")

		self.assertTrue(Path(frappe.get_app_path("transaction_base_tax"), "public", logo).exists())
