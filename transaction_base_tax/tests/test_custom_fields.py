# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""The per-row Tax Calculation Base field is declared and present."""

import frappe
from frappe.tests import IntegrationTestCase

from transaction_base_tax.setup.custom_fields import get_custom_fields


class CustomFieldTest(IntegrationTestCase):
	def test_the_selector_is_declared_on_the_tax_row(self):
		fields = get_custom_fields()["Sales Taxes and Charges"]
		self.assertEqual([f["fieldname"] for f in fields], ["custom_tax_calculation_base"])

	def test_the_selector_exists_in_the_meta(self):
		# Created by `after_install` / `after_migrate` -> `sync_custom_fields`.
		self.assertTrue(
			frappe.get_meta("Sales Taxes and Charges").has_field("custom_tax_calculation_base")
		)
