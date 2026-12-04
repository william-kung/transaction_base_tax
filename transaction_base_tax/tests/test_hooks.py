# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Wiring checks: the pass has to reach every doctype it claims to support.

These are cheap guards against a typo in ``hooks.py`` — a missing
``extend_doctype_class`` entry silently degrades to stock ERPNext, and a logo
path that does not resolve leaves a broken tile on the apps screen.
"""

from pathlib import Path

import frappe
from frappe.tests import IntegrationTestCase

from transaction_base_tax.overrides.sales_invoice import TransactionBaseMixin

INVOICING_DOCTYPES = ("Sales Invoice", "Purchase Invoice")
DOCTYPE_JS = "public/js/tax_calculation_base.js"


class HookWiringTest(IntegrationTestCase):
	def test_both_invoicing_doctypes_get_the_calculator_mixin(self):
		for doctype in INVOICING_DOCTYPES:
			doc = frappe.new_doc(doctype)
			self.assertIn(
				TransactionBaseMixin,
				type(doc).__mro__,
				msg=f"{doctype} must be listed in extend_doctype_class",
			)

	def test_the_form_script_is_registered_for_both_invoicing_doctypes(self):
		hooks = frappe.get_hooks("doctype_js") or {}

		for doctype in INVOICING_DOCTYPES:
			paths = hooks.get(doctype) or []
			if isinstance(paths, str):
				paths = [paths]
			self.assertIn(DOCTYPE_JS, paths, msg=f"{doctype} has no doctype_js entry")

	def test_the_form_script_exists_where_the_asset_path_points(self):
		script = Path(frappe.get_app_path("transaction_base_tax"), DOCTYPE_JS)

		self.assertTrue(script.exists(), msg=f"{script} is missing, so the grid column never loads")

	def test_the_apps_screen_logo_exists(self):
		entry = next(
			row
			for row in frappe.get_hooks("add_to_apps_screen")
			if row.get("name") == "transaction_base_tax"
		)
		logo = entry["logo"].replace("/assets/transaction_base_tax/", "")

		self.assertTrue(Path(frappe.get_app_path("transaction_base_tax"), "public", logo).exists())
