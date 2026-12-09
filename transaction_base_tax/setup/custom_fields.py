"""Custom fields owned by this app.

None today: the transaction-base pass needs no structural change to ERPNext.

This module is the extension point for the planned per-row ``Transaction Base`` /
``Item Base`` selector. When that feature lands, its ``custom_tax_calculation_base``
field is declared here and
:func:`transaction_base_tax.taxes.policies.is_transaction_base` reads it.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

TAX_ROW_DOCTYPE = "Sales Taxes and Charges"


def get_custom_fields():
	return {}


def sync_custom_fields():
	"""Create or update the app's custom fields. Safe to run repeatedly."""
	fields = get_custom_fields()
	if not fields:
		return
	create_custom_fields(fields, ignore_validate=True, update=True)
