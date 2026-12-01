# Turborepo starter

This Turborepo starter is maintained by the Turborepo core team.

## Using this example

Run the following command:

```sh
npx create-turbo@latest
```

## What's inside?

This Turborepo includes the following packages/apps:

### Apps and Packages

- `docs`: a [Next.js](https://nextjs.org/) app
- `web`: another [Next.js](https://nextjs.org/) app
- `@repo/ui`: a stub React component library shared by both `web` and `docs` applications
- `@repo/eslint-config`: `eslint` configurations (includes `@next/eslint-plugin-next` and `eslint-config-prettier`)
- `@repo/typescript-config`: `tsconfig.json`s used throughout the monorepo

Each package/app is 100% [TypeScript](https://www.typescriptlang.org/).

### Utilities

This Turborepo has some additional tools already setup for you:

- [TypeScript](https://www.typescriptlang.org/) for static type checking
- [ESLint](https://eslint.org/) for code linting
- [Prettier](https://prettier.io) for code formatting

### Build

To build all apps and packages, run the following command:

With [global `turbo`](https://turborepo.dev/docs/getting-started/installation#global-installation) installed (recommended):

```sh
cd my-turborepo
turbo build
```

Without global `turbo`, use your package manager:

```sh
cd my-turborepo
npx turbo build
pnpm exec turbo build
pnpm exec turbo build
```

You can build a specific package by using a [filter](https://turborepo.dev/docs/crafting-your-repository/running-tasks#using-filters):

With [global `turbo`](https://turborepo.dev/docs/getting-started/installation#global-installation) installed:

```sh
turbo build --filter=docs
```

Without global `turbo`:

```sh
npx turbo build --filter=docs
pnpm exec turbo build --filter=docs
pnpm exec turbo build --filter=docs
```

### Develop

To develop all apps and packages, run the following command:

With [global `turbo`](https://turborepo.dev/docs/getting-started/installation#global-installation) installed (recommended):

```sh
cd my-turborepo
turbo dev
```

Without global `turbo`, use your package manager:

```sh
cd my-turborepo
npx turbo dev
pnpm exec turbo dev
pnpm exec turbo dev
```

You can develop a specific package by using a [filter](https://turborepo.dev/docs/crafting-your-repository/running-tasks#using-filters):

With [global `turbo`](https://turborepo.dev/docs/getting-started/installation#global-installation) installed:

```sh
turbo dev --filter=web
```

Without global `turbo`:

```sh
npx turbo dev --filter=web
pnpm exec turbo dev --filter=web
pnpm exec turbo dev --filter=web
```

### Remote Caching

> [!TIP]
> Vercel Remote Cache is free for all plans. Get started today at [vercel.com](https://vercel.com/signup?utm_source=remote-cache-sdk&utm_campaign=free_remote_cache).

Turborepo can use a technique known as [Remote Caching](https://turborepo.dev/docs/core-concepts/remote-caching) to share cache artifacts across machines, enabling you to share build caches with your team and CI/CD pipelines.

By default, Turborepo will cache locally. To enable Remote Caching you will need an account with Vercel. If you don't have an account you can [create one](https://vercel.com/signup?utm_source=turborepo-examples), then enter the following commands:

With [global `turbo`](https://turborepo.dev/docs/getting-started/installation#global-installation) installed (recommended):

```sh
cd my-turborepo
turbo login
```

Without global `turbo`, use your package manager:

```sh
cd my-turborepo
npx turbo login
pnpm exec turbo login
pnpm exec turbo login
```

This will authenticate the Turborepo CLI with your [Vercel account](https://vercel.com/docs/concepts/personal-accounts/overview).

Next, you can link your Turborepo to your Remote Cache by running the following command from the root of your Turborepo:

With [global `turbo`](https://turborepo.dev/docs/getting-started/installation#global-installation) installed:

```sh
turbo link
```

Without global `turbo`:

```sh
npx turbo link
pnpm exec turbo link
pnpm exec turbo link
```

## Useful Links

Learn more about the power of Turborepo:

- [Tasks](https://turborepo.dev/docs/crafting-your-repository/running-tasks)
- [Caching](https://turborepo.dev/docs/crafting-your-repository/caching)
- [Remote Caching](https://turborepo.dev/docs/core-concepts/remote-caching)
- [Filtering](https://turborepo.dev/docs/crafting-your-repository/running-tasks#using-filters)
- [Configuration Options](https://turborepo.dev/docs/reference/configuration)
- [CLI Usage](https://turborepo.dev/docs/reference/command-line-reference)

## Quant core

The Quant core computes deterministic metrics from local SEC company-facts JSON. It uses no LLM or network calls.

| Metric | Formula | US-GAAP concepts, fallback order |
|---|---|---|
| Gross margin | `(revenue - cost_of_revenue) / revenue` | Revenue: `RevenueFromContractWithCustomerExcludingAssessedTax`, `Revenues`, `RevenueFromContractWithCustomerIncludingAssessedTax`, `SalesRevenueNet`; cost: `CostOfRevenue`, `CostOfGoodsAndServicesSold`, `CostOfGoodsSold`, `CostOfServices` |
| Operating margin | `operating_income / revenue` | Operating income: `OperatingIncomeLoss`; revenue: same revenue fallback above |
| Revenue growth | `(revenue - prior_revenue) / prior_revenue` | Revenue: same revenue fallback above; prior revenue is the preceding comparable duration in the same filing |
| Free cash flow | `operating_cash_flow - capex` | Cash flow: `NetCashProvidedByUsedInOperatingActivities`; capex: `PaymentsToAcquirePropertyPlantAndEquipment`, `PaymentsToAcquireProductiveAssets` |
| Debt to equity | `(long_term_debt + short_term_debt) / equity` | Long-term debt: `LongTermDebtNoncurrent`, `LongTermDebt`; short-term debt: `DebtCurrent`, `LongTermDebtCurrent`, `ShortTermBorrowings`; equity: `StockholdersEquity` |
| Receivables to revenue | `receivables / revenue` | Receivables: `AccountsReceivableNetCurrent`, `ReceivablesNetCurrent`; revenue: same revenue fallback above |

Duration facts are matched by accession number, period end, and duration length (350–380 days for annual flows); balance-sheet facts are matched by accession number and period end. Accession number alone is insufficient because a filing can include both quarterly and annual facts. The extractors are in `apps/api/Quant/extraction.py`; concept fallbacks and metric definitions are in `apps/api/Quant/compute.py`.

If a required input is missing, that metric is skipped rather than estimated or filled with zero. A non-computable result, such as division by zero or non-positive equity, is also skipped. The caller receives the skipped metric and reason; no metric row is created for a skipped result.

Computed metric provenance is stored in the current model's `metrics.source_field` JSONB column (singular). It maps logical input names to the selected fact details, for example:

```json
{
  "revenue": {
    "concept": "Revenues",
    "value": "<reported XBRL value>",
    "start": "<reported period start>",
    "end": "<reported period end>",
    "accn": "<filing accession number>",
    "form": "10-K"
  }
}
```

Comparisons are implemented in `apps/api/Quant/compare.py`; `THRESHOLDS` is defined there. Ratio changes use absolute differences; free-cash-flow dollar changes and debt-to-equity leverage changes use relative differences. Current thresholds are 0.03 for gross margin, 0.03 for operating margin, 0.10 for revenue growth, 0.20 for free cash flow, 0.25 for debt to equity, and 0.03 for receivables to revenue. Free-cash-flow sign changes are flagged separately. Relative change is skipped when the prior value is zero, except a free-cash-flow sign change is still reported.

Known limitations: only 10-K filings are covered by the current runner; debt concepts vary between companies; banks and insurers may not report the inputs needed for some metrics. The live database schema must also contain the `metric_changes` table before comparison rows can be persisted.

From `apps/api`, run the read-only coverage report, the metric computation/persistence step, and tests with:

```powershell
python -m scripts.quant_coverage AAPL MSFT JPM WMT XOM
python -m Quant.testrun
pytest -v
```
