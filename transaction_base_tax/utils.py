"""Small helpers shared across the app."""

import frappe


def check_app_permission():
	"""Show the app on the /apps screen only to users who can configure it."""
	if frappe.session.user == "Administrator":
		return True

	return bool(
		set(frappe.get_roles()) & {"System Manager", "Accounts Manager", "Accounts User"}
	)
