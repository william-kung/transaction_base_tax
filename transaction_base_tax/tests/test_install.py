# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Seeding only ever touches the single ``enabled`` switch."""

import frappe
from frappe.tests import IntegrationTestCase
from frappe.utils import cint

from transaction_base_tax.setup.install import is_configured, seed_settings
from transaction_base_tax.taxes.policies import SETTINGS_DOCTYPE, clear_cache


def set_enabled(value):
	frappe.db.set_single_value(SETTINGS_DOCTYPE, "enabled", value)
	clear_cache()


def enabled():
	return cint(frappe.db.get_single_value(SETTINGS_DOCTYPE, "enabled"))


class SeedingGuardTest(IntegrationTestCase):
	def test_an_enabled_site_is_left_alone(self):
		previous = enabled()
		try:
			set_enabled(1)
			self.assertTrue(is_configured())

			seed_settings(overwrite=True)

			self.assertEqual(enabled(), 1)
		finally:
			set_enabled(previous)

	def test_an_untouched_singleton_is_seeded_disabled(self):
		previous = enabled()
		try:
			set_enabled(0)
			self.assertFalse(is_configured())

			seed_settings(overwrite=True)

			self.assertEqual(enabled(), 0)
		finally:
			set_enabled(previous)

	def test_a_migrate_leaves_the_profile_alone(self):
		from transaction_base_tax.setup.install import after_migrate

		previous = enabled()
		try:
			set_enabled(1)
			after_migrate()
			self.assertEqual(enabled(), 1)
		finally:
			set_enabled(previous)
