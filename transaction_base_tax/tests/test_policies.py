# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Settings resolution and the per-row calculation-base policy.

Only ``enabled`` is configurable. The per-row **Tax Calculation Base** decides
whether a row uses the engine (Transaction Base, the default) or ERPNext's
per-line tax (Item Base), and the net-total policy degrades when the two mix.
"""

import frappe
from frappe.tests import IntegrationTestCase

from transaction_base_tax.taxes import policies
from transaction_base_tax.taxes.policies import (
	ITEM_BASE,
	POLICY_ABSORB_IN_NET,
	POLICY_ROUND_TAX,
	TRANSACTION_BASE,
	clear_cache,
	get_row_calculation_base,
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


class BaseSelectionTest(IntegrationTestCase):
	def test_a_blank_row_is_transaction_base(self):
		self.assertTrue(is_transaction_base(None, frappe._dict()))

	def test_item_base_opts_the_row_out(self):
		row = frappe._dict(custom_tax_calculation_base=ITEM_BASE)
		self.assertFalse(is_transaction_base(None, row))

	def test_transaction_base_is_explicit(self):
		row = frappe._dict(custom_tax_calculation_base=TRANSACTION_BASE)
		self.assertTrue(is_transaction_base(None, row))

	def test_an_unknown_value_falls_back_to_transaction_base(self):
		self.assertEqual(
			get_row_calculation_base(frappe._dict(custom_tax_calculation_base="nonsense")),
			TRANSACTION_BASE,
		)
		self.assertEqual(
			get_row_calculation_base(frappe._dict(custom_tax_calculation_base="  ")),
			TRANSACTION_BASE,
		)


class NetTotalPolicyTest(IntegrationTestCase):
	def test_all_transaction_base_absorbs_in_the_net_total(self):
		doc = fake_doc(
			{"charge_type": "On Net Total"},
			{"charge_type": "On Previous Row Total", "row_id": 1},
		)
		self.assertEqual(resolve_net_total_policy(doc), POLICY_ABSORB_IN_NET)

	def test_an_item_base_row_degrades_to_round_tax_only(self):
		doc = fake_doc(
			{"charge_type": "On Net Total"},
			{"charge_type": "On Net Total", "custom_tax_calculation_base": ITEM_BASE},
		)
		self.assertEqual(resolve_net_total_policy(doc), POLICY_ROUND_TAX)

	def test_actual_rows_do_not_block_absorption(self):
		doc = fake_doc(
			{"charge_type": "On Net Total"},
			{"charge_type": "Actual", "custom_tax_calculation_base": ITEM_BASE},
		)
		self.assertEqual(resolve_net_total_policy(doc), POLICY_ABSORB_IN_NET)
