// Copyright (c) 2026, DotDotRead Limited and contributors
// For license information, please see license.txt

frappe.ui.form.on("Transaction Base Tax Settings", {
	refresh(frm) {
		if (!frm.doc.__islocal) {
			frm.add_custom_button(__("Tax Templates"), () => {
				frappe.set_route("List", "Sales Taxes and Charges Template");
			});
		}
	},
});
