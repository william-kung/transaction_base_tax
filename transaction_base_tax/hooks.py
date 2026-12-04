app_name = "transaction_base_tax"
app_title = "Transaction Base Tax"
app_publisher = "DotDotRead Limited"
app_description = "Optional transaction-level tax calculation for ERPNext"
app_home = "/desk/home"
app_email = "info@dotdotread.com"
app_license = "GNU General Public License (v3)"

# Apps
# ------------------

required_apps = ["erpnext"]

add_to_apps_screen = [
	{
		"name": app_name,
		"logo": "/assets/transaction_base_tax/images/transaction-base-tax-logo.svg",
		"title": app_title,
		"route": "desk/transaction-base-tax/transaction-base-tax-settings",
		"has_permission": "transaction_base_tax.utils.check_app_permission",
	}
]

# Includes in <head>
# ------------------

# include js in doctype views
doctype_js = {
	"Sales Invoice": "public/js/tax_calculation_base.js",
	"Purchase Invoice": "public/js/tax_calculation_base.js",
}

# Installation
# ------------

after_install = "transaction_base_tax.setup.install.after_install"
after_migrate = "transaction_base_tax.setup.install.after_migrate"

# Extend DocType Class
# ------------------------------
#
# Frappe composes these mixins on top of the doctype's own controller class, so
# they coexist with other apps' `override_doctype_class` entries. Nothing in
# ERPNext or Frappe is modified.
extend_doctype_class = {
	"Sales Invoice": "transaction_base_tax.overrides.sales_invoice.TransactionBaseMixin",
	"Purchase Invoice": "transaction_base_tax.overrides.sales_invoice.TransactionBaseMixin",
}

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

# Require all whitelisted methods to have type annotations
require_type_annotated_api_methods = True
