# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Seeding must never re-profile a site that an administrator has configured."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import cint

from transaction_base_tax.setup.install import is_configured, seed_settings
from transaction_base_tax.taxes.policies import SETTINGS_DOCTYPE, clear_cache


def set_profile(**values):
	frappe.db.set_single_value(SETTINGS_DOCTYPE, values)
	clear_cache()
	return snapshot()


def snapshot():
	row = frappe.db.get_singles_dict(SETTINGS_DOCTYPE) or {}
	return {field: row.get(field) for field in ("enabled", "default_calculation_base", "net_total_policy")}


class SeedingGuardTest(IntegrationTestCase):
	def test_a_configured_profile_is_left_alone(self):
		before = set_profile(
			enabled=1,
			default_calculation_base="Transaction Base",
			net_total_policy="Absorb In Rounding Adjustment",
		)
		try:
			self.assertTrue(is_configured())

			seed_settings(overwrite=True)

			self.assertEqual(snapshot(), before)
		finally:
			set_profile(**before)

	def test_an_untouched_singleton_is_seeded(self):
		previous = frappe.db.get_singles_dict(SETTINGS_DOCTYPE) or {}
		try:
			set_profile(enabled=0, default_calculation_base="Item Base", net_total_policy="Round Tax Only")
			self.assertFalse(is_configured())

			seed_settings(overwrite=True)

			row = frappe.db.get_singles_dict(SETTINGS_DOCTYPE) or {}
			self.assertEqual(cint(row.get("enabled")), 0)
			self.assertEqual(row.get("default_calculation_base"), "Item Base")
			self.assertEqual(
				[row.get("document_type") for row in frappe.get_doc(SETTINGS_DOCTYPE).applicable_document_types],
				["Sales Invoice", "Purchase Invoice"],
			)
		finally:
			frappe.db.set_single_value(SETTINGS_DOCTYPE, previous)
			clear_cache()

	def test_a_migrate_leaves_the_profile_alone(self):
		from transaction_base_tax.setup.install import after_migrate

		before = set_profile(
			enabled=1,
			default_calculation_base="Transaction Base",
			net_total_policy="Absorb In Rounding Adjustment",
		)
		try:
			after_migrate()
			self.assertEqual(snapshot(), before)
		finally:
			set_profile(**before)
