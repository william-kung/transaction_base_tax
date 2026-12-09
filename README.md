# Transaction Base Tax

Optional **transaction-level** tax calculation for ERPNext: the tax is computed
once on the document's taxable total and then distributed back to the line items
with a deterministic largest-remainder allocator, so the item-wise breakup always
adds up to the tax row exactly and each line keeps the gross total it was entered
with.

The app plugs into ERPNext's **regional override** hooks (registered by the
consuming app — see [Activating in your own app](#activating-in-your-own-app)),
so it covers every doctype that renders the itemised tax breakup — no doctype list
to maintain. It does nothing until you switch it on.

## Why

ERPNext rounds the tax of every line independently and sums the rounded values.
On a transaction with many small lines — or a currency without a minor unit such
as TWD or JPY — that sum drifts from the tax that is actually due on the
transaction total. The difference shows up as a rounding line the user has to
explain, and the printed item-wise breakup no longer matches the tax row.

Transaction-base tax inverts the order:

1. Compute each tax row once, on the transaction taxable total
   (`tax = round(net × rate)`).
2. Prorate that rounded amount across the lines by their share of the tax base:
   a line's exact share is `tax × line_base / total_base`. A line's own
   `base × rate` is never used, so the split cannot drift from the row total.
3. Floor every share and hand out the remaining minor units by largest
   remainder.

The result is a tax row whose amount is exactly `round(net × rate)` and an
item-wise split that provably sums back to it, with each line's net + tax equal
to the amount that was entered.

Any residual the rounding leaves between the itemised aggregate and the gross
(for example, several inclusive taxes on one document) is absorbed by the net
total where possible and otherwise posted to the default **Round Off** account as
`rounding_adjustment`, exactly as ERPNext already knows how to do.

## Installation

```bash
cd frappe-bench
bench get-app https://github.com/william-kung/transaction_base_tax
bench --site <site> install-app transaction_base_tax
```

The app installs **disabled**. Open *Transaction Base Tax Settings* and tick
**Enabled** when you are ready — that is the only setting.

## Behaviour

Once **Enabled** is ticked, a tax row's **Tax Calculation Base** decides how it is
computed (`custom_tax_calculation_base` on *Sales Taxes and Charges*):

| Tax Calculation Base | Behaviour |
| --- | --- |
| **Transaction Base** (blank / default) | Tax computed once on the taxable total, then prorated to the lines with the same largest remainder |
| **Item Base** | Stock ERPNext: tax computed per line and summed |

The rest of the pass is fixed behaviour:

| Behaviour | Value |
| --- | --- |
| Residual | Absorbed into the net total where possible; the remainder goes to *Rounding Adjustment* (the Round Off account) |
| `Actual` rows | Moved after the percentage rows so an inclusive tax applies to the net first |
| Company-currency columns | Re-cut so foreign-currency documents post balanced GL entries |
| Single item + single tax row | Skipped — the two bases cannot differ meaningfully |

When a table mixes Item Base and Transaction Base percentage rows, the net total
is no longer re-derived (the Item Base rows were already computed against it), so
the pass falls back to *Round Tax Only* and any residual lands in *Rounding
Adjustment*.

## Settings

| Setting | Purpose |
| --- | --- |
| **Enabled** | Master switch. Disabled = stock ERPNext, byte for byte. |

Nothing else is configurable; the per-row selector lives on the tax row.

## How it hooks in

No Frappe or ERPNext file is modified.

* The app **ships** the regional-override functions in
  `overrides/taxes_and_totals.py`: `update_itemised_tax_data` and
  `get_itemised_tax_breakup_data`. ERPNext calls both at the tail of
  `calculate()` (while rendering `other_charges_calculation`), after
  `calculate_totals()` has already derived `grand_total`. Because they are the
  generic itemised-breakup path, every doctype that renders the breakup is
  covered without hard-coding a doctype list.
* They delegate to `taxes/engine.py::apply_transaction_base`, a pure function of
  the items and tax rates that is idempotent — running it from both hooks, or
  several times per request, yields the same numbers.
* A `Single` doctype holds the one setting.

The app does **not** register these hooks itself; it is a country-neutral engine.
A consuming app decides when to activate it by pointing its own
`regional_overrides` at them (see below). When the setting is disabled,
`apply_transaction_base` returns immediately and the hooks are a transparent
passthrough to ERPNext's own aggregation.

## Activating in your own app

`transaction_base_tax` is inert until an app registers its override functions for
the region those companies live in. In your app's `hooks.py`:

```python
regional_overrides = {
    "Taiwan": {
        "erpnext.controllers.taxes_and_totals.update_itemised_tax_data": (
            "transaction_base_tax.overrides.taxes_and_totals.update_itemised_tax_data"
        ),
        "erpnext.controllers.taxes_and_totals.get_itemised_tax_breakup_data": (
            "transaction_base_tax.overrides.taxes_and_totals.get_itemised_tax_breakup_data"
        ),
    }
}
```

Use the region name ERPNext resolves from the company's `country`. Then tick
**Enabled** in *Transaction Base Tax Settings*. `taiwan_localization` already does
this for the Taiwan region.

## ERPNext behaviours worth knowing

These are properties of ERPNext itself that the app has to work around. They are
not bugs in this app, and several of them are pinned by tests.

* **`rounding_adjustment` is not free.** ERPNext already uses it for the currency
  round-off (`rounded_total - grand_total`), e.g. a grand total of 104.99 becomes
  105.00 with an adjustment of `+0.01`. The pass therefore only writes it when a
  transaction-base residual actually exists, and then recomputes
  `rounded_total = grand_total + rounding_adjustment` so the pair stays
  consistent. On foreign-currency documents the company-currency pair
  (`base_rounding_adjustment` / `base_rounded_total`) is kept in step too, which
  is what keeps the GL balanced when per-row base amounts round away from
  `base_grand_total`.
* **Two tax rows sharing one `account_head` are not independent.** ERPNext keys
  the item-wise breakup by account, so the *last* row's rate is applied to every
  row that points at the same account. Give each tax row its own account head
  when you need per-row rates; the tests do the same.
* **`add_deduct_tax = "Deduct"` is only honoured when `category` is set — except
  here.** ERPNext's `get_tax_amount_if_for_valuation_or_deduction` checks the
  category first, so a plain row with `Deduct` and a blank category is *added*
  rather than subtracted. This app reads the sign independently of the category,
  so a withholding on a purchase document is subtracted regardless.
  Two caveats follow from that divergence: keep `category` at its field default
  (`Total`) on buying documents, because (a) ERPNext's own `grand_total` is what
  the payable is posted at, so a blank-category deduction would leave the app
  correcting it through `rounding_adjustment`, and (b) `Purchase Invoice`'s
  `make_tax_gl_entries` posts *no* ledger entry at all for a row whose category
  is blank. The divergence exists so imported or scripted deduction rows cannot
  silently flip sign, not to make blank-category rows postable.
* **`base_tax_amount` is stored unsigned.** The `Deduct` sign lives in the
  running `base_total` chain and in the GL, not in the row amount, so the
  largest-remainder allocation is always done against the positive sum.
* **The item-wise breakup is printed, so it has to follow each line's base.**
  `other_charges_calculation` is rendered inside `get_itemised_tax_breakup_data`,
  which is exactly where the regional override runs — so the printed table is
  built from the corrected `_item_wise_tax_details`. A line's tax is the row tax
  prorated by that line's taxable base (`tax × base / total_base`), with the
  residual minor unit going to the largest remainder.
  `verify_item_wise_allocation()` rejects a breakup where a larger base carries a
  smaller *total* tax.
* **Multiple inclusive taxes share one residual, not one per row.** A table with
  two inclusive `On Net Total` rows (e.g. 5% + 5%) is one tax split across rows.
  Allocating each row's minor unit independently stacks both extras on the same
  line, so on a 1000 / 999 invoice the 1000 line came out as
  `909 + 46 + 46 = 1001` and the 999 line as `908 + 45 + 45 = 998`. The
  allocator now carries each line's rounding debt into the next row of the same
  base group, so the extra units alternate (`46/45` then `45/46`) and every line
  keeps the gross total that was entered. Coupling is verified per base group,
  not per row, for the same reason: the per-line split may legitimately swing by
  one unit between rows, but a larger base must never end up with a smaller
  *total* tax.

## Layout

```
transaction_base_tax/
├── overrides/
│   └── taxes_and_totals.py   # regional override: update_itemised_tax_data + get_itemised_tax_breakup_data
├── setup/
│   ├── custom_fields.py      # the per-row Tax Calculation Base selector
│   └── install.py            # after_install / after_migrate -> sync the field
├── taxes/
│   ├── currency.py           # currency-precision helpers
│   ├── distribution.py       # largest-remainder allocator (pure)
│   ├── engine.py             # orchestration, runs once at the tail of calculate()
│   ├── items.py              # item-wise allocation
│   ├── policies.py           # settings + per-row predicate
│   ├── reconcile.py          # company-currency reconciliation
│   └── rows.py               # tax row recomputation
└── tests/
    ├── test_rows.py          # per-row maths, rounding adjustment
    ├── test_items.py         # item-wise allocation
    ├── test_distribution.py  # allocator in isolation
    ├── test_engine.py        # whole-document pass
    ├── test_reconcile.py     # company-currency reconciliation
    ├── test_policies.py      # settings + per-row base selection and degradation
    ├── test_hooks.py         # regional override registration
    ├── test_custom_fields.py # the Tax Calculation Base selector is declared/created
    ├── test_coupled_allocation.py  # a line's tax follows its own taxable base
    ├── test_sales_invoice.py # end-to-end, real Sales Invoice
    └── test_purchase_invoice.py  # end-to-end, real Purchase Invoice + withholding
```

## Tests

```bash
bench --site <site> set-config allow_tests true
bench --site <site> run-tests --app transaction_base_tax
```

## License

GPL-3.0. See [license.txt](license.txt).
