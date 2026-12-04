# Daily Treasury prices and dated portfolio risk

The retained panel joins daily FedInvest closing prices to original Treasury
auction terms and the U.S. Treasury par yield curve. It supports a dated
portfolio backtest against published security marks, with full repricing as
a second P&L reference. [Executed research notebook](../notebooks/bond_portfolio_risk.ipynb)

## Source and coverage

| Input | Source and use |
| --- | --- |
| End-of-day prices | [TreasuryDirect FedInvest historical prices](https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate), retained from the FedInvest table in the [pinned ustreasuries archive](https://github.com/grfiv/ustreasuries/blob/9047d4f3f23df7191b2a91f6186ffff93d8baa90/R/sysdata.rda). The retained CSV contains selected government price observations. |
| Security terms | [Treasury Fiscal Data auctions](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/) original issue records, one per CUSIP. Reopenings use the original terms. |
| Curve | [U.S. Treasury daily par yield curve archive](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/) at nine tenors from 6M to 30Y, with daily dates and yields in percent. |

The source archive was checked against the current FedInvest service on
2012-01-03, 2013-06-20 and 2016-02-23. All **828 matched closing prices**
agreed exactly at the displayed precision. This verifies transcription
on those dates. The government dataset supplies reference marks for the
Federal Investments Program. The study uses the end-of-day field as a
clean price per $100 face and applies same-date accrual. The source does
not establish an executable bid, the trade settlement date, or the
exact mark cutoff used in the published observations.

The sample spans **2010-01-04 to 2016-02-23**, with 530 CUSIPs, 400,390
retained prices and 399,276 consecutive same-security pairs on the Treasury
curve calendar. The panel covers 1,535 of 1,537 curve sessions. No marks are
retained on 2014-09-12 or 2014-11-21. Construction
selects noncallable nominal coupon notes and bonds, joins on CUSIP and
contract terms, and restricts the sample to each security's active life.
The public price source returned 401,177 nominal price rows in the
window. The build removes 202 off-calendar rows and 585 invalid EOD
prices. The remaining rows join to regular semiannual Treasury
terms and fall within the security's life.

| File | Schema and units |
| --- | --- |
| `marks.csv.gz` | One row per `mark_date`, `cusip`. `clean_price` is USD per $100 face. |
| `securities.csv` | Original `dated_date`, `issue_date`, `maturity_date`, security type, annual `coupon_pct` and CUSIP. |
| `par_yields.csv` | One row per Treasury publication date. Par yields are in percent. |
| `manifest.json` | Source queries, sample bounds, filters and SHA-256 of the three input tables. |

## Matched portfolio experiment

On 2012-01-03, select the closest available notes or bonds to 2Y, 5Y and
10Y in remaining maturity. The study scales the 5Y bullet to $100m of
model dirty PV, then uses the two wings to match both model PV and
parallel DV01. The resulting opening DV01 is **$46,878.64 per bp** in
each book. Hold the positions fixed and score the 498 shared adjacent
sessions ending from 2012-01-04 to 2013-12-30. Any missing mark or
incomplete curve blocks that interval, and the exact same dates apply
to both books. The rate model uses 250 preceding changes per forecast
at 97.5% confidence.

Published-mark P&L uses the change in clean marks, change in accrual and
coupons paid. Dated full repricing uses the same cash-flow convention
with modeled clean prices. The market-move approximations use the
opening key-rate sensitivities and the realized quote changes. The six
VaR models use only rates through the forecast origin and include the
next interval's carry and roll from the opening curve. Their input
portfolio is the same for every model.

| Portfolio | Parallel MAE | Three-PC MAE | Full key-rate MAE | Dated full repricing MAE |
| --- | ---: | ---: | ---: | ---: |
| 5Y bullet | $34,305 | $20,711 | $21,512 | $21,553 |
| 2Y/10Y barbell | $38,246 | $16,428 | $16,437 | $16,454 |

The table uses **published-mark P&L** as the common reference. Full
key-rate approximation errors against **model full repricing** are
only $179 and $261, respectively. The gap between the two comparisons
shows how much of the observed daily discrepancy remains beyond
linearizing the chosen curve pricer. It can include mark, security
and curve effects.

| Portfolio | Lowest mean VaR quantile loss from six challengers | Mean loss | VaR exceptions |
| --- | --- | ---: | ---: |
| 5Y bullet | Parallel normal | $8,868 | 18/498 (3.61%) |
| 2Y/10Y barbell | Full historical repricing | $11,351 | 16/498 (3.21%) |

Parallel normal produces 38 exceptions (7.63%) for the barbell. Thus the
extra curve information improves barbell forecast scores on this sample,
while the parallel model has the lowest quantile loss for the bullet.
For the bullet, parallel normal's Kupiec p-value is 0.135 and its
exception-independence p-value is 0.023. The frequency test alone misses
the dependence in the exceptions. For barbell historical repricing, the
corresponding p-values are 0.329 and 0.302. The experiment compares one
historical cohort. The mark convention,
fixed portfolio selection and limited number of tail observations bound
the result.

## Rebuild from source

The notebook reads the checked-in snapshot without downloading data.
To rebuild a comparable snapshot, place the official Treasury par yield
archive CSV at `scratch/data/treasury-archive.csv`. The following command
uses the pinned R archive and queries original issue terms. The optional
`pyreadr` dependency is used only for this operation.

```sh
scratch/venv/bin/python -m pip install pyreadr
scratch/venv/bin/python -B -m bond_risk.treasury_data --historical-archive \
  --start 2010-01-04 --end 2016-02-23 \
  --treasury-csv scratch/data/treasury-archive.csv --output scratch/data/treasury-history
```

A contemporary sample can be downloaded and normalized using the same
schemas. Supply a Treasury par yield CSV covering the selected window,
including sufficient curve history before portfolio formation.
FedInvest is a date-by-date service. Existing validated daily CSVs are
reused on restart. The live path was verified on the 100 sessions from
2022-01-03 to 2022-05-25, producing 32,259 marks on 343 CUSIPs.

```sh
scratch/venv/bin/python -B -m bond_risk.fedinvest \
  --start 2022-01-03 --end 2024-12-31 --treasury-csv scratch/data/treasury-archive.csv
scratch/venv/bin/python -B -m bond_risk.treasury_data --snapshots scratch/data/fedinvest \
  --start 2022-01-03 --end 2024-12-31 \
  --treasury-csv scratch/data/treasury-archive.csv --output scratch/data/treasury-recent
```

Set the notebook's `DATA`, `FORMATION` and `END` to use the rebuilt
panel. Set `FORMATION` to a complete date after forecast warm-up. End the
comparison before the shortest selected bond matures. The daily coverage
chart surfaces missing downloaded sessions. Hashes can change with source
vintages or CSV/gzip library versions, so compare the parsed panel as
well as the retained hashes.
