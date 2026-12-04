# Market data and reproduction

[Valuation methods and research results](../README.md) ·
[Dated Treasury datasets and reproduction](treasury_history.md)

## Treasury rate panel

The job reads Federal Reserve H.15 daily market yields from FRED. The series
are mapped to Treasury Constant Maturity columns as follows.

| Maturity | FRED series | Treasury archive column |
| --- | --- | --- |
| 6 months | DGS6MO | 6 Mo |
| 1 year | DGS1 | 1 Yr |
| 2 years | DGS2 | 2 Yr |
| 3 years | DGS3 | 3 Yr |
| 5 years | DGS5 | 5 Yr |
| 7 years | DGS7 | 7 Yr |
| 10 years | DGS10 | 10 Yr |
| 20 years | DGS20 | 20 Yr |
| 30 years | DGS30 | 30 Yr |

The loader orders unique dates and converts percentage quotes to basis points
by multiplying by 100. It reads DGS6MO separately and aligns the two rate
downloads on their date index. Rows with all Treasury rates blank are treated
as unpublished dates. On a partially missing row, neither neighboring
interval qualifies as a complete one-session change. The optional credit
quotes use a left join on the resulting Treasury dates. There is no forward
fill. [H.15 via FRED](https://fred.stlouisfed.org/series/DGS10) ·
[U.S. Treasury par yield archive](https://home.treasury.gov/interest-rates-data-csv-archive/)

The reference command requests 1 January 2018 through 31 December 2024. The
first complete observation is 2 January 2018. The H.15 input yielded 77
unpublished rows, 1,750 complete sessions and 1,749 complete changes. The
selected Treasury archive has the same 1,750 session dates and matches all
15,750 corresponding rate values.

The aligned rate panel has SHA-256
`41fed4fa72edc06a308756545ac29ebdff76f3be6112ac49b6c21d067f9762eb`.
This hash identifies the normalized panel rather than the entire provider
response. The study manifest records that hash, the raw input hashes and source
locations. Provider data can be revised.

## Portfolio and scenarios

Both portfolio CSVs use signed USD face, annual coupon in percent, remaining
maturity in years, and a spread factor. Maturities must lie on the
semiannual grid from 0.5 to 30 years. The default Treasury book has four
positions and is defined in [the Treasury portfolio](../examples/portfolios/treasury.csv).

The rate-only scenarios and historical episode endpoints used by the engine
are listed below. The latest complete curve is the valuation base for each
scenario. Historical shocks use end minus start and require both dates
for all factors in the run.

| Scenario | Market shock |
| --- | --- |
| Parallel up/down | ±100 bp to selected Treasury rates |
| Bear steepener | Zero from 6M to 2Y, +50 bp at 10Y, +100 bp at 30Y |
| Belly selloff | +75 bp at 5Y, zero at and beyond the 2Y and 10Y wings |
| March 2020 Treasury selloff | 9 to 18 March 2020 |
| June 2022 inflation repricing | 9 to 14 June 2022 |
| March 2023 banking stress | 8 to 13 March 2023 |
| April 2025 tariff repricing | 2 to 11 April 2025 |

The hypothetical shapes are linearly interpolated between their specified
knots. The mixed book adds a credit widening scenario with +50 bp BBB and
+150 bp high yield, and a joint scenario that adds +100 bp to Treasury rates.

## Reproduce the rate study

The study uses a 250-observation window, 97.5% confidence, a 60-observation
EWMA half-life, and 20% diagonal shrinkage. Reproduction used Python 3.12.16,
NumPy 2.3.5, pandas 2.2.3, SciPy 1.17.0, and Matplotlib 3.10.8.

~~~sh
python -B -m bond_risk
~~~

The Treasury archive can also be supplied directly for an offline run.

~~~sh
python -B -m bond_risk --treasury-csv scratch/data/treasury-par-yields.csv
~~~

The daily dated benchmark uses the [research notebook](../notebooks/bond_portfolio_risk.ipynb)
and its bundled data. Custom mark and term files can be evaluated separately
with the reconciliation CLI. The marks CSV uses `cusip`, `mark_date`,
`settlement_date` and `clean_price` per $100 face. The terms CSV uses
`cusip`, `dated_date`, `maturity_date` and `coupon_pct`.

~~~sh
python -B -m bond_risk.reconcile \
  --marks scratch/data/marks.csv --terms scratch/data/security_terms.csv \
  --treasury-csv scratch/data/treasury-par-yields.csv
~~~

## Rates-and-credit example

The mixed portfolio uses the daily ICE BofA BBB US Corporate and US High Yield
index OAS series. These indices supply segment spread proxies. A bond assigned
to a segment uses that segment's OAS for cash-flow discounting. The original
simultaneous Treasury and spread changes preserve their empirical dependence
under historical repricing. Input OAS values in percent are converted to
basis points with the same convention as Treasury quotes. [BBB index OAS](https://fred.stlouisfed.org/series/BAMLC0A4CBBB) ·
[High-yield index OAS](https://fred.stlouisfed.org/series/BAMLH0A0HYM2)

Run the example with a local FRED export. The provider makes a rolling window
available. The fixed sample below may require an earlier saved download as
history rolls forward. Adjust the bounds to the available range for a new
study. Keep ICE inputs and outputs local under the series' terms.

~~~sh
mkdir -p scratch/data
curl --fail --location \
  'https://fred.stlouisfed.org/graph/fredgraph.csv?id=BAMLC0A4CBBB,BAMLH0A0HYM2&cosd=2024-01-01&coed=2026-09-30' \
  -o scratch/data/ice-oas.csv
python -B -m bond_risk --start 2024-01-01 --end 2026-09-30 \
  --portfolio examples/portfolios/rates_and_credit.csv --credit-csv scratch/data/ice-oas.csv \
  --output scratch/runs/rates-and-credit
~~~

## Output files

| File | Contents |
| --- | --- |
| `positions.csv`, `factor_risk.csv` | Portfolio marks, USD/bp sensitivities and Euler variance contributions |
| `snapshot_risk.csv`, `sample_covariance_bp2.csv`, `pca_loadings.csv` | Latest risk forecasts, sample covariance and PCA loadings |
| `forecasts.csv`, `backtest_summary.csv` | Valuation, estimation cutoff and loss dates, VaR, ES and forecast diagnostics |
| `pnl_attribution.csv` | Realized full-repricing P&L, linear approximations and nonlinear residual |
| `stress.csv`, `stress_shocks_bp.csv` | Full and first-order scenario marks, rate/spread attribution and input shocks |
| `hedge_summary.csv`, `hedge_key_rates.csv`, `hedge_stress_pnl.csv` | Matched bullet and barbell study |
| `run.json` | Effective sample, model settings, source identities and package versions |
| `treasury_marks.csv`, `treasury_pnl.csv` | Dated mark differences, coupon cash, P&L attribution and observed-minus-modeled P&L |

Timestamp-aligned marks would support a closer comparison of fitted-curve residuals.
A security-level credit study would require corporate bond-day prices, instrument
terms and ratings histories.
