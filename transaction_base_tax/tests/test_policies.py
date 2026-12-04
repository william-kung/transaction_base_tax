# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

"""Settings resolution, per-row base inheritance and policy degradation."""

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
	has_transaction_base_rows,
	is_applicable_doctype,
	is_transaction_base,
	resolve_net_total_policy,
)

from .utils import applicable_document_types, settings


def fake_doc(*taxes, doctype="Sales Invoice"):
	"""A stand-in document: the policy helpers only read `doctype` and `taxes`."""
	return frappe._dict(doctype=doctype, taxes=[frappe._dict(tax) for tax in taxes])


def row(base=None, charge_type="On Net Total", **kwargs):
	tax = {"charge_type": charge_type}
	if base is not None:
		tax["custom_tax_calculation_base"] = base
	tax.update(kwargs)
	return tax


class SettingsTest(IntegrationTestCase):
	def test_disabled_install_keeps_stock_erpnext_behaviour(self):
		with settings(enabled=0):
			self.assertEqual(get_settings().enabled, 0)
			self.assertFalse(is_applicable_doctype(fake_doc(row(TRANSACTION_BASE))))
			# Row-level resolution stays usable: the flag only gates the pass.
			self.assertTrue(has_transaction_base_rows(fake_doc(row(TRANSACTION_BASE))))

	def test_settings_are_memoised_until_the_cache_is_cleared(self):
		field = "net_total_policy"
		with settings(**{field: POLICY_ROUND_TAX}):
			self.assertEqual(get_settings().net_total_policy, POLICY_ROUND_TAX)

			frappe.db.set_single_value(policies.SETTINGS_DOCTYPE, field, POLICY_ABSORB_IN_NET)
			try:
				# Memoised on `frappe.local`, so the change is invisible at first...
				self.assertEqual(get_settings().net_total_policy, POLICY_ROUND_TAX)

				clear_cache()
				# ...until every cache layer is dropped, including the document cache.
				self.assertEqual(get_settings().net_total_policy, POLICY_ABSORB_IN_NET)
			finally:
				frappe.db.set_single_value(policies.SETTINGS_DOCTYPE, field, POLICY_ROUND_TAX)
				clear_cache()

	def test_blank_row_base_inherits_the_site_default(self):
		with settings(default_calculation_base=TRANSACTION_BASE):
			self.assertEqual(get_row_calculation_base(None, frappe._dict()), TRANSACTION_BASE)
			self.assertTrue(is_transaction_base(None, frappe._dict()))

		with settings(default_calculation_base=ITEM_BASE):
			self.assertEqual(get_row_calculation_base(None, frappe._dict()), ITEM_BASE)
			self.assertFalse(is_transaction_base(None, frappe._dict()))

	def test_explicit_row_base_wins_over_the_default(self):
		with settings(default_calculation_base=TRANSACTION_BASE):
			self.assertEqual(
				get_row_calculation_base(None, frappe._dict(custom_tax_calculation_base=ITEM_BASE)),
				ITEM_BASE,
			)

		with settings(default_calculation_base=ITEM_BASE):
			self.assertTrue(
				is_transaction_base(None, frappe._dict(custom_tax_calculation_base=TRANSACTION_BASE))
			)

	def test_unusable_row_base_falls_back_to_the_default(self):
		with settings(default_calculation_base=TRANSACTION_BASE):
			self.assertEqual(
				get_row_calculation_base(None, frappe._dict(custom_tax_calculation_base="nonsense")),
				TRANSACTION_BASE,
			)
			self.assertEqual(
				get_row_calculation_base(None, frappe._dict(custom_tax_calculation_base="  ")),
				TRANSACTION_BASE,
			)

	def test_applicable_document_types_filters_the_pass(self):
		with settings(enabled=1), applicable_document_types("Sales Invoice"):
			self.assertTrue(is_applicable_doctype(fake_doc(row(), doctype="Sales Invoice")))
			self.assertFalse(is_applicable_doctype(fake_doc(row(), doctype="Delivery Note")))

		with settings(enabled=1), applicable_document_types():
			# An emptied table falls back to the shipped default — Sales Invoice
			# and Purchase Invoice — so other doctypes stay untouched.
			self.assertFalse(is_applicable_doctype(fake_doc(row(), doctype="Delivery Note")))
			self.assertTrue(is_applicable_doctype(fake_doc(row(), doctype="Sales Invoice")))
			self.assertTrue(is_applicable_doctype(fake_doc(row(), doctype="Purchase Invoice")))

	def test_a_disabled_document_type_row_is_ignored(self):
		with settings(enabled=1), applicable_document_types(
			"Sales Invoice",
		):
			doc = frappe.get_single(policies.SETTINGS_DOCTYPE)
			# The context manager above just saved the singleton, so the cached copy
			# carries a stale `modified` and the save below would be rejected.
			doc.reload()
			doc.append(
				"applicable_document_types", {"document_type": "Purchase Invoice", "enabled": 0}
			)
			doc.flags.ignore_permissions = True
			doc.save()
			clear_cache()

			self.assertNotIn("Purchase Invoice", get_settings().applicable_document_types)
			self.assertIn("Sales Invoice", get_settings().applicable_document_types)


class RowBaseTest(IntegrationTestCase):
	def test_has_transaction_base_rows_detects_a_single_row(self):
		with settings(default_calculation_base=ITEM_BASE):
			self.assertFalse(has_transaction_base_rows(fake_doc(row(), row())))
			self.assertTrue(has_transaction_base_rows(fake_doc(row(), row(TRANSACTION_BASE))))
			self.assertFalse(has_transaction_base_rows(frappe._dict(doctype="Sales Invoice")))


class NetTotalPolicyTest(IntegrationTestCase):
	def test_round_tax_only_is_returned_untouched(self):
		with settings(net_total_policy=POLICY_ROUND_TAX, default_calculation_base=TRANSACTION_BASE):
			self.assertEqual(resolve_net_total_policy(fake_doc(row())), POLICY_ROUND_TAX)

	def test_absorb_in_net_total_survives_when_every_row_is_transaction_base(self):
		with settings(net_total_policy=POLICY_ABSORB_IN_NET, default_calculation_base=TRANSACTION_BASE):
			doc = fake_doc(row(), row(charge_type="On Previous Row Total", row_id=1))
			self.assertEqual(resolve_net_total_policy(doc), POLICY_ABSORB_IN_NET)

	def test_absorb_in_net_total_degrades_when_an_item_base_row_is_present(self):
		with settings(net_total_policy=POLICY_ABSORB_IN_NET, default_calculation_base=TRANSACTION_BASE):
			doc = fake_doc(row(), row(ITEM_BASE), row(ITEM_BASE, charge_type="On Previous Row Total"))
			self.assertEqual(resolve_net_total_policy(doc), POLICY_ROUND_TAX)

	def test_actual_rows_do_not_block_absorb_in_net_total(self):
		with settings(net_total_policy=POLICY_ABSORB_IN_NET, default_calculation_base=TRANSACTION_BASE):
			doc = fake_doc(row(), row(ITEM_BASE, charge_type="Actual"), row(TRANSACTION_BASE))
			self.assertEqual(resolve_net_total_policy(doc), POLICY_ABSORB_IN_NET)
