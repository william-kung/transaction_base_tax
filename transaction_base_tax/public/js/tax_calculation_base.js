// Copyright (c) 2026, DotDotRead Limited and contributors
// For license information, please see license.txt

// Surface the per-row "Tax Calculation Base" selector as a grid column so the
// choice is visible without opening each row. The field itself is a custom field
// on `Sales Taxes and Charges`, created at install time.
const TAX_CALCULATION_BASE_FIELD = "custom_tax_calculation_base";

function show_tax_calculation_base_column(frm) {
	const grid = frm.fields_dict.taxes && frm.fields_dict.taxes.grid;
	if (!grid) return;

	if (!grid.docfields.some((df) => df.fieldname === TAX_CALCULATION_BASE_FIELD)) return;

	grid.update_docfield_property(TAX_CALCULATION_BASE_FIELD, "in_list_view", 1);
	grid.update_docfield_property(TAX_CALCULATION_BASE_FIELD, "columns", 2);
}

frappe.ui.form.on("Sales Invoice", {
	refresh(frm) {
		show_tax_calculation_base_column(frm);
	},
});

frappe.ui.form.on("Purchase Invoice", {
	refresh(frm) {
		show_tax_calculation_base_column(frm);
	},
});
