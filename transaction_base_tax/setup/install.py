"""Installation hooks.

The app is inert until ``Transaction Base Tax Settings.enabled`` is ticked, so
installing it is a no-op for the numbers on existing documents.
"""

import frappe
from frappe.utils import flt

from transaction_base_tax.taxes.policies import SETTINGS_DOCTYPE, clear_cache


def after_install():
	sync_custom_fields()
	seed_settings(overwrite=True)


def after_migrate():
	sync_custom_fields()
	seed_settings()


def sync_custom_fields():
	from transaction_base_tax.setup.custom_fields import sync_custom_fields as _sync

	_sync()


def is_configured():
	"""True once the site has enabled the app (the only configurable value)."""
	return bool(flt(frappe.db.get_single_value(SETTINGS_DOCTYPE, "enabled")))


def seed_settings(overwrite=False, force=False):
	"""Ensure the settings singleton exists with ``enabled = 0``.

	Frappe materialises the ``Single`` row while syncing the doctype, so "create
	if missing" alone is not enough on a fresh install; ``after_install`` passes
	``overwrite=True`` once. On every later migrate this is a no-op, leaving the
	administrator's choice untouched.
	"""
	exists = bool(frappe.db.exists(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE))
	if exists and not overwrite:
		return

	if exists and not force and is_configured():
		frappe.logger("transaction_base_tax").warning(
			"Skipped seeding {0} on {1}: the app is already enabled".format(
				SETTINGS_DOCTYPE, frappe.local.site
			)
		)
		return

	doc = frappe.get_single(SETTINGS_DOCTYPE) if exists else frappe.new_doc(SETTINGS_DOCTYPE)
	doc.enabled = 0

	doc.flags.ignore_permissions = True
	if exists:
		doc.save()
	else:
		doc.insert()

	clear_cache()
