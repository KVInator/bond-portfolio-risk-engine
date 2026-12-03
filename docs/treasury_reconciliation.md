# Treasury buyback evidence

[Pricing, P&L formulas and results](../README.md#observed-treasury-price-and-pl-reconciliation)

The retained sample contains Treasury liquidity-support buybacks from 5 June
to 9 December 2024. Each price is the published weighted average acceptance
price for one CUSIP on one operation date. The corresponding settlement date
determines accrued interest, remaining coupon times and coupon cash across
successive marks. [Treasury buyback dataset and field definitions](https://fiscaldata.treasury.gov/datasets/treasury-securities-buybacks/)

## Construction of the sample

1. Request 1 May through 31 December 2024 from Fiscal Data's
   `buybacks_operations` and `buybacks_security_details` tables.
   Join on operation date and operation start time.
2. Keep liquidity-support operations for nominal coupon securities, with
   positive accepted par amount, and CUSIPs accepted on at least two dates.
3. Use the operation date as `mark_date` and the reported transaction
   settlement as `settlement_date`. Use each CUSIP's
   `weighted_avg_accepted_price` in USD per 100 USD face as
   `clean_price`.
4. Match CUSIPs to non-reopening `auctions_query` records for their
   dated date, maturity and coupon. The coupons and maturities agree across
   the two sources. Every retained Treasury had a regular first coupon and
   semiannual payment frequency.

The reference contains 112 price rows on 44 CUSIPs, producing 68 successive
within-CUSIP intervals. Of those intervals, 30 contain at least one coupon
payment. The record of cohort selection is separate from the small auction-price
fixture used for numerical verification. [Observed buyback prices](../data/treasury_buybacks/accepted_prices.csv) ·
[Security terms](../data/treasury_buybacks/security_terms.csv) ·
[Treasury auction dataset](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data)

## Run the reconciliation

~~~sh
python -B -m bond_risk.reconcile
~~~

The command uses H.15 Treasury par yields on operation dates. The same run
can use the official local Treasury CSV through `--treasury-csv`.
The two CSVs written under `scratch/runs/reconciliation` retain each
observation, observed and modeled marks, coupon cash, and interval P&L.
The marks differ from a timestamp-matched daily series because buybacks
occur at operation times and are limited to accepted securities. Regular
fixed-principal notes and bonds with live opening and ending settlements are
supported.
