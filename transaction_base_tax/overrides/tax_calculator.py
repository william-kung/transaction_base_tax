"""ERPNext tax calculator with a transaction-base pass at the tail.

``calculate()`` is the only method overridden, and deliberately so.
ERPNext derives ``grand_total`` from the tax rows inside ``calculate_totals()``,
which runs *before* the item-wise breakup is assembled. Overriding
``calculate_taxes()`` would therefore let ``calculate_totals()`` overwrite the
figures we just re-cut. Running at the tail of ``calculate()`` keeps
``grand_total`` stable and reproduces the exact timing the Taiwan regional hooks
already relied on, so the extracted logic stays numerically identical.
"""

from erpnext.controllers.taxes_and_totals import calculate_taxes_and_totals as ERPNextTaxCalculator

from transaction_base_tax.taxes.engine import apply_transaction_base


class TransactionBaseTaxCalculator(ERPNextTaxCalculator):
	def calculate(self, ignore_tax_template_validation=False):
		super().calculate(ignore_tax_template_validation)

		if not apply_transaction_base(self.doc):
			return

		# `other_charges_calculation` was rendered from the item-base allocation,
		# so rebuild it from the corrected `_item_wise_tax_details`.
		if self.doc.meta.get_field("other_charges_calculation"):
			self.set_item_wise_tax_breakup()
