"""Installation hooks.

The app is inert until ``Transaction Base Tax Settings.enabled`` is ticked, so
installing it is a no-op for the numbers on existing documents.
"""

import frappe
from frappe.utils import flt

from transaction_base_tax.taxes.policies import SETTINGS_DOCTYPE, clear_cache

DEFAULT_DOCUMENT_TYPES = ("Sales Invoice", "Purchase Invoice")


def after_install():
	sync_custom_fields()
	seed_settings(overwrite=True)


def after_migrate():
	sync_custom_fields()
	seed_settings()


def sync_custom_fields():
	from transaction_base_tax.setup.custom_fields import sync_custom_fields as _sync

	_sync()


# Values the doctype ships as field defaults, and therefore what an untouched
# singleton looks like. Anything else means an administrator has configured the
# site and the profile must never be re-seeded underneath them.
UNCONFIGURED_DEFAULTS = {
	"enabled": 0,
	"default_calculation_base": "Item Base",
	"net_total_policy": "Round Tax Only",
}


def is_configured():
	"""True once the site has moved away from the shipped defaults."""
	row = frappe.db.get_singles_dict(SETTINGS_DOCTYPE) or {}
	for fieldname, default in UNCONFIGURED_DEFAULTS.items():
		current = row.get(fieldname)
		if fieldname == "enabled":
			if flt(current):
				return True
		elif current and current != default:
			return True
	return False


def seed_settings(overwrite=False, force=False):
	"""Create the settings singleton with conservative defaults.

	Frappe materialises the ``Single`` row while syncing the doctype, so "create
	if missing" alone is not enough on a fresh install; ``after_install`` passes
	``overwrite=True`` once. On every later migrate this is a no-op, leaving the
	administrator's choices untouched.

	``overwrite=True`` alone is not enough to re-profile a live site either: a
	configured profile is only rewritten when ``force`` is passed explicitly.
	Re-seeding it would flip the calculation base of every document on the site,
	which is far too much damage for a helper call to cause by accident.
	"""
	exists = bool(frappe.db.exists(SETTINGS_DOCTYPE, SETTINGS_DOCTYPE))
	if exists and not overwrite:
		return

	if exists and not force and is_configured():
		frappe.logger("transaction_base_tax").warning(
			"Skipped seeding {0} on {1}: the site is already configured".format(
				SETTINGS_DOCTYPE, frappe.local.site
			)
		)
		return

	doc = frappe.get_single(SETTINGS_DOCTYPE) if exists else frappe.new_doc(SETTINGS_DOCTYPE)
	doc.enabled = 0
	doc.default_calculation_base = "Item Base"
	doc.net_total_policy = "Round Tax Only"
	doc.net_total_search_window = 5
	doc.move_actual_rows_to_end = 0
	doc.reconcile_base_currency_rows = 1
	doc.skip_single_item_and_tax_row = 1
	doc.enable_debug = 0

	doc.set("applicable_document_types", [])
	for document_type in DEFAULT_DOCUMENT_TYPES:
		doc.append("applicable_document_types", {"document_type": document_type, "enabled": 1})

	doc.flags.ignore_permissions = True
	if exists:
		doc.save()
	else:
		doc.insert()

	clear_cache()
