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

		enabled: DF.Check
	# end: auto-generated types

	def on_update(self):
		# The derived settings dict is memoised on `frappe.local`; drop it so the
		# next document calculation picks up the new value immediately.
		clear_cache()
