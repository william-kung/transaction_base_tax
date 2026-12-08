# Transaction Base Tax

Optional **transaction-level** tax calculation for ERPNext: the tax is computed
once on the document's taxable total and then distributed back to the line items
with a deterministic largest-remainder allocator, so the item-wise breakup always
adds up to the tax row exactly.

Line-item ("item base") tax is still the default. Nothing changes until you
switch it on.

## Why

ERPNext rounds the tax of every line independently and sums the rounded values.
On a transaction with many small lines — or a currency without a minor unit such
as TWD or JPY — that sum drifts from the tax that is actually due on the
transaction total. The difference shows up as a rounding line the user has to
explain, and the printed item-wise breakup no longer matches the tax row.

Transaction-base tax inverts the order:

1. Compute each tax row once, on the transaction taxable total.
2. Floor the row amount to the currency precision per item.
3. Hand out the remaining minor units by largest remainder.

The result is a tax row whose amount is exactly `round(net × rate)` and an
item-wise split that provably sums back to it.

## Installation

```bash
cd frappe-bench
bench get-app https://github.com/william-kung/transaction_base_tax
bench --site <site> install-app transaction_base_tax
```

The app installs **disabled**. Open *Transaction Base Tax Settings* and tick
**Enabled** when you are ready.

Seeding never re-profiles an enabled site: `after_install` writes the shipped
defaults once, `after_migrate` only creates the settings row if it is missing,
and `seed_settings(overwrite=True)` refuses to touch a profile that has moved
away from the defaults unless `force=True` is also passed.

## Choosing a base per tax row

Every row of *Sales Taxes and Charges* gains a **Tax Calculation Base** selector:

| Value | Behaviour |
| --- | --- |
| *(blank)* | Inherits **Default Tax Calculation Base** from the settings |
| Item Base | Stock ERPNext: tax per line, summed |
| Transaction Base | Tax once on the taxable total, distributed to lines |

Blank by default, so existing tax templates keep working untouched. Set the site
default to *Transaction Base* to reinterpret all of them at once without a data
migration — or select rows individually.

## Settings

| Setting | Purpose |
| --- | --- |
| **Enabled** | Master switch. Disabled = stock ERPNext, byte for byte. |
| **Default Tax Calculation Base** | Applied to rows whose selector is blank. |
| **Net Total Policy** | What to do with the residual, see below. |
| **Net Total Search Window** | Search range for the net-total optimiser. |
| **Move Actual Rows To The End** | Reorders fixed `Actual` rows (withholding, NHI) after the percentage rows so an inclusive tax applies to the net first. |
| **Reconcile Base Currency Rows** | Re-cuts the company-currency columns so foreign-currency documents post balanced GL entries. |
| **Skip Single Item And Tax Row** | Bypass documents with one item and one tax row, where both bases agree. |
| **Applicable Document Types** | Which doctypes take part. Empty falls back to `Sales Invoice` + `Purchase Invoice`. |
| **Enable Debug Logging** | Logs every pass to the `transaction_base_tax` logger. |

### Net Total Policy

* **Round Tax Only** — the tax row is rounded on the transaction total and the
  grand total may carry a fraction. The difference against the original grand
  total is recorded in *Rounding Adjustment*.
* **Absorb In Net Total** — the net total absorbs the difference over a small
  search window so the grand total stays exactly as entered and
  *Rounding Adjustment* comes out as zero. This is the tightest option and the
  one large-scale deployments use.
* **Absorb In Rounding Adjustment** — leave the net total alone and post the
  difference to the Round Off account.

`Absorb In Net Total` and `Absorb In Rounding Adjustment` silently degrade to
`Round Tax Only` when an *Item Base* percentage row shares the table: that row
was already computed against the original net total, so re-deriving the net
would leave it stale.

## How it hooks in

No Frappe or ERPNext file is modified.

* `extend_doctype_class` — a mixin on `Sales Invoice` and `Purchase Invoice`
  overrides `calculate_taxes_and_totals()` and swaps in a subclass of ERPNext's
  `calculate_taxes_and_totals`.
* That subclass overrides **only** `calculate()` — the pass runs at its tail,
  after `calculate_totals()`, so `grand_total` stays stable while the net total
  and tax rows are re-cut underneath it. Every downstream totals, GL and
  payment-schedule calculation is untouched.
* A custom field on `Sales Taxes and Charges` carries the per-row switch, and a
  `doctype_js` form script promotes it to a grid column on both invoicing forms.
* A `Single` doctype holds the site settings.

When the settings are disabled, or no row opts in, the mixin delegates straight
to the stock ERPNext implementation.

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
* **Blank tax templates are inherited, not copied.** A blank
  `custom_tax_calculation_base` follows the site default at calculation time, so
  flipping the default reinterprets existing templates with no data migration —
  and flipping it back is equally instant.
* **The item-wise breakup is printed, so it has to follow each line's base.**
  `other_charges_calculation` is rendered *before* the pass re-cuts the rows, so
  the calculator rebuilds it afterwards, and the tax of a line is derived from
  the taxable amount that line was allocated (`round(taxable × rate)`, with the
  residual minor unit going to the largest remainder). Two independent
  largest-remainder passes would let a larger base carry a smaller tax —
  taxable 951 + tax 48 next to taxable 953 + tax 47 — while the columns still
  added up to the row total. `verify_item_wise_allocation()` now rejects that
  shape instead of printing it.

## Layout

```
transaction_base_tax/
├── overrides/
│   ├── sales_invoice.py      # TransactionBaseMixin, wired onto both invoicing doctypes
│   └── tax_calculator.py     # ERPNext calculator subclass
├── setup/
│   ├── custom_fields.py      # per-row switch
│   └── install.py            # after_install / after_migrate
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
    ├── test_policies.py      # settings, applicability
    ├── test_hooks.py         # wiring reaches both doctypes
    ├── test_install.py       # seeding never re-profiles a configured site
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
