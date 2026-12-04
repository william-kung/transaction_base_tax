# Copyright (c) 2026, DotDotRead Limited and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from transaction_base_tax.taxes.policies import clear_cache


class TransactionBaseTaxSettings(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		from transaction_base_tax.transaction_base_tax.doctype.transaction_base_tax_document_type.transaction_base_tax_document_type import (
			TransactionBaseTaxDocumentType,
		)

		applicable_document_types: DF.Table[TransactionBaseTaxDocumentType]
		default_calculation_base: DF.Literal[None, "", "Item Base", "Transaction Base"]
		enable_debug: DF.Check
		enabled: DF.Check
		move_actual_rows_to_end: DF.Check
		net_total_policy: DF.Literal[
			None, "", "Round Tax Only", "Absorb In Net Total", "Absorb In Rounding Adjustment"
		]
		net_total_search_window: DF.Int
		reconcile_base_currency_rows: DF.Check
		skip_single_item_and_tax_row: DF.Check
	# end: auto-generated types

	def validate(self):
		self.validate_net_total_search_window()

	def on_update(self):
		# The derived settings dict is memoised on `frappe.local`; drop it so the
		# next document calculation picks up the new values immediately.
		clear_cache()

	def validate_net_total_search_window(self):
		if not self.net_total_search_window or self.net_total_search_window < 1:
			self.net_total_search_window = 5
