"""Installation hooks.

The only structural change is the per-row **Tax Calculation Base** custom field,
so both hooks just re-assert it:

* ``after_install`` — ``bench install-app`` does not run ``after_migrate``, so a
  fresh install needs this to create the field.
* ``after_migrate`` — runs on every ``bench migrate``, which is what applies the
  field to already-installed sites and keeps its definition in sync on upgrades.

The sync is idempotent, and the app stays inert on the numbers until it is
enabled.
"""


def after_install():
	sync_custom_fields()


def after_migrate():
	sync_custom_fields()


def sync_custom_fields():
	from transaction_base_tax.setup.custom_fields import sync_custom_fields as _sync

	_sync()
