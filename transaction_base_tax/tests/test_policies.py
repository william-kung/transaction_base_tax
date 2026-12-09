# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Settings resolution and the policy seam.

Only ``enabled`` is configurable; everything else is fixed behaviour. The
per-row ``is_transaction_base`` seat is pinned so the planned per-row base
selector has a stable entry point to grow into.
"""

import frappe
from frappe.tests import IntegrationTestCase

from transaction_base_tax.taxes import policies
from transaction_base_tax.taxes.policies import (
	POLICY_ABSORB_IN_NET,
	clear_cache,
	get_settings,
	is_transaction_base,
	resolve_net_total_policy,
)

from .utils import settings


def fake_doc(*taxes, doctype="Sales Invoice"):
	"""A stand-in document: the policy helpers only read `doctype` and `taxes`."""
	return frappe._dict(doctype=doctype, taxes=[frappe._dict(tax) for tax in taxes])


class SettingsTest(IntegrationTestCase):
	def test_enabled_reflects_the_singleton(self):
		with settings(enabled=1):
			self.assertEqual(get_settings().enabled, 1)

		with settings(enabled=0):
			self.assertEqual(get_settings().enabled, 0)

	def test_settings_are_memoised_until_the_cache_is_cleared(self):
		with settings(enabled=1):
			self.assertEqual(get_settings().enabled, 1)

			frappe.db.set_single_value(policies.SETTINGS_DOCTYPE, "enabled", 0)
			try:
				# Memoised on `frappe.local`, so the change is invisible at first...
				self.assertEqual(get_settings().enabled, 1)

				clear_cache()
				# ...until every cache layer is dropped, including the document cache.
				self.assertEqual(get_settings().enabled, 0)
			finally:
				frappe.db.set_single_value(policies.SETTINGS_DOCTYPE, "enabled", 1)
				clear_cache()


class PolicySeamTest(IntegrationTestCase):
	def test_every_row_is_transaction_base_today(self):
		# The seam for the planned per-row base selector: it is always True now.
		self.assertTrue(is_transaction_base(None, frappe._dict()))

	def test_the_net_total_policy_is_fixed(self):
		self.assertEqual(
			resolve_net_total_policy(fake_doc({"charge_type": "On Net Total"})),
			POLICY_ABSORB_IN_NET,
		)
