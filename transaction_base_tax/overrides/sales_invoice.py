"""Controller mixin registered through ``extend_doctype_class``.

Frappe composes this on top of the doctype's own controller class, so it works
alongside other apps' ``override_doctype_class`` and any other
``extend_doctype_class`` mixin. No core or ERPNext file is modified.
"""

COMMISSION_DOCTYPES = ("Sales Order", "Delivery Note", "Sales Invoice", "POS Invoice")


class TransactionBaseMixin:
	"""Swap in :class:`TransactionBaseTaxCalculator` when a row opts in.

	When the app is disabled, no row opts in, or the document has nothing to
	re-cut, this delegates straight to the stock ERPNext implementation so a
	disabled install behaves exactly like vanilla ERPNext.
	"""

	def calculate_taxes_and_totals(self):
		from transaction_base_tax.overrides.tax_calculator import TransactionBaseTaxCalculator
		from transaction_base_tax.taxes.engine import should_process

		if not should_process(self):
			return super().calculate_taxes_and_totals()

		TransactionBaseTaxCalculator(self)

		# Only selling doctypes carry commission/contribution fields.
		if self.doctype in COMMISSION_DOCTYPES and self.meta.has_field("total_commission"):
			self.calculate_commission()
			self.calculate_contribution()
