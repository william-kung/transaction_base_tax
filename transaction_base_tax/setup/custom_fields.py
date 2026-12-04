"""Custom fields owned by this app.

The only structural change to ERPNext is a single optional selector on the tax
row. A blank value inherits the site default, so deploying this app changes
nothing until the settings are switched on.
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
		"How this tax row is computed. Blank uses the default from "
		"Transaction Base Tax Settings. Item Base computes the tax per line item "
		"and sums it; Transaction Base computes the tax once on the taxable total "
		"and distributes it back to the lines."
	),
}


def get_custom_fields():
	return {TAX_ROW_DOCTYPE: [TAX_CALCULATION_BASE_FIELD]}


def sync_custom_fields():
	"""Create or update the app's custom fields. Safe to run repeatedly."""
	create_custom_fields(get_custom_fields(), ignore_validate=True, update=True)
