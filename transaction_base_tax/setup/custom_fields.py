"""Custom fields owned by this app.

One field: the per-row **Tax Calculation Base** selector on a tax row. It lets a
row opt out of the transaction-base engine and keep ERPNext's per-line tax.
"""

from frappe.custom.doctype.custom_field.custom_field import create_custom_fields

TAX_ROW_DOCTYPE = "Sales Taxes and Charges"

TAX_CALCULATION_BASE_FIELD = {
	"fieldname": "custom_tax_calculation_base",
	"label": "Tax Calculation Base",
	"fieldtype": "Select",
	"options": "\nItem Base\nTransaction Base",
	"insert_after": "charge_type",
	"translatable": 0,
	"description": (
		"How this tax row is computed. Transaction Base (the default) computes "
		"the tax once on the taxable total and distributes it back to the lines. "
		"Item Base keeps ERPNext's per-line tax."
	),
}


def get_custom_fields():
	return {TAX_ROW_DOCTYPE: [TAX_CALCULATION_BASE_FIELD]}


def sync_custom_fields():
	"""Create or update the app's custom fields. Safe to run repeatedly."""
	create_custom_fields(get_custom_fields(), ignore_validate=True, update=True)
