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

# Installation
# ------------

after_install = "transaction_base_tax.setup.install.after_install"
after_migrate = "transaction_base_tax.setup.install.after_migrate"

# Regional Overrides
# ------------------
# This app is a country-neutral engine: it ships the regional-override functions
# in `transaction_base_tax.overrides.taxes_and_totals` but does NOT register them
# here. A consuming app activates it by pointing its own `regional_overrides` at
# those functions for the region its companies live in (see the README).
# `taiwan_localization` does this for the Taiwan region.

# Automatically update python controller files with type annotations for this app.
export_python_type_annotations = True

# Require all whitelisted methods to have type annotations
require_type_annotated_api_methods = True
