# Valuation methods, market data and reproduction

[Project findings](../README.md) · [Validation protocol](validation_design.md) ·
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
positions and is defined in [the Treasury portfolio](../examples/treasury.csv).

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
  --portfolio examples/rates_and_credit.csv --credit-csv scratch/data/ice-oas.csv \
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

## Baseline par-coupon stress reference

![Key-rate DV01 and stress P&L for a five-year bullet and a two-year/ten-year barbell](figures/duration_matched_curve_risk.png)

Both books have **100 million USD** of PV and **44,555 USD/bp** of parallel
DV01 on 31 December 2024. The five-year bullet loses **3.31 million USD** in
the five-year selloff. The barbell stays at par because its 2Y and 10Y coupons
match their unchanged par quotes. In a bear steepener, the barbell loses
approximately twice as much as the bullet. The example isolates the curve
shape that the parallel DV01 cannot distinguish.

| Scenario, full repricing | Five-year bullet | Two-year/ten-year barbell |
| --- | ---: | ---: |
| Parallel +100 bp | −4.34m USD | −4.29m USD |
| Bear steepener | −0.83m USD | −1.65m USD |
| Five-year belly +75 bp | −3.31m USD | 0.00m USD |
| March 2020 Treasury move | −1.46m USD | −2.27m USD |

The long-end shock in the bear steepener is +50 bp at 10Y and +100 bp at 30Y.
Historical scenarios apply the recorded endpoint changes to the same December
2024 market snapshot. The difference between the two books under the large
parallel shock comes from nonlinear price response.

## Instruments, data and measurement

| Study | Positions or observations | Market inputs | Measurement |
| --- | --- | --- | --- |
| Treasury risk | Illustrative 2Y, 5Y, 10Y and 30Y coupon bonds with 100m USD total face | Nine H.15 Treasury par yields from 6M to 30Y | Hypothetical one-session market-move P&L |
| Rates and credit | Illustrative Treasury, BBB and high-yield holdings | The same rate panel plus two ICE BofA corporate index OAS series | Joint rates and spread risk under a flat spread overlay |
| Daily dated Treasury study | 400,390 published marks across 530 CUSIPs | FedInvest, original auction terms and Treasury par curves | Published-mark, full-repricing and factor P&L on common portfolio dates |

The reference rate panel has **1,750 sessions** from 2 January 2018 to
31 December 2024. All 15,750 selected H.15 quotes match the corresponding
U.S. Treasury archive entries. The published par series spans Treasury's
December 2021 curve-methodology change. The engine bootstraps its own
discount factors from those quotes. [Federal Reserve H.15](https://www.federalreserve.gov/releases/h15/) ·
[U.S. Treasury curve methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)

A closing quote is represented in basis points. Rate and spread observations
are aligned to Treasury publication dates. An incomplete row breaks adjacent
one-session changes on either side. The window counts usable observations and
can span outages. The recorded data are a historical download vintage, so the
study does not reconstruct earlier revisions or publication latency. [Input fields and inclusion rules](#treasury-rate-panel)

The hypothetical book holds fixed remaining tenors and faces from one forecast
to the next. Its coupon cash flows are frozen within each one-session
comparison. That loss series therefore measures market moves with constant
tenors. The dated Treasury study follows the same security over time and
accounts for accrual, coupon cash and aging separately.

## Curve construction and pricing

### Discount factors from par rates

The rate inputs are par yields, quoted in basis points. The engine linearly
interpolates the par yields to semiannual maturities $t_j=j/2$, with a
per-period par coupon $c_j=y(t_j)/2$ when the interpolated yield $y$ is in
decimal units. A unit-face par bond at maturity $t_j$ has price one. Its
coupon stream through $t_{j-1}$ and its final coupon and principal imply

$$
1=c_j\sum_{k=1}^{j-1}D_k+(1+c_j)D_j,
\qquad
D_j=\frac{1-c_j\sum_{k=1}^{j-1}D_k}{1+c_j}.
$$

The recursion fixes every discount factor on the cash-flow grid. Dated
valuations interpolate $\log D(t)$ between grid points with $D(0)=1$,
equivalent to a constant instantaneous forward rate on each interval.
The implementation rejects nonpositive discount factors. Negative rates can
legitimately give discount factors above one.

### Coupon bonds and credit spreads

For signed USD cash flows $C_{i,j}$ of bond $i$, the portfolio value is

$$
V=\sum_i\sum_j C_{i,j}D(t_{i,j})\exp(-s_i t_{i,j}).
$$

Treasury holdings have $s_i=0$. Each corporate holding receives a flat
continuously compounded spread $s_i$ from its BBB or high-yield index,
converted from basis points to decimal. This illustrates the price response
to a segment spread move. Issuer basis, default cash flows, recovery,
liquidity, and embedded option valuation are outside the model.

For an actual Treasury note or bond, dates follow the regular semiannual
schedule anchored at maturity. If settlement falls between coupon dates
$d_0$ and $d_1$, the actual-over-actual fraction elapsed in the coupon period
is $f=(d-d_0)/(d_1-d_0)$ using calendar-day counts. For an annual coupon
of $C$ USD per 100 USD face, accrued interest and the clean price follow

$$
A(d)=\frac{C}{2}f,\qquad
P_{\mathrm{clean}}(d)=P_{\mathrm{dirty}}(d)-A(d).
$$

The time to the next cash flow is $(1-f)/2$ years. Each subsequent regular
period contributes another half-year. The supported instruments have regular
coupons and fixed principal. [Treasury accrued-interest conventions](https://www.treasurydirect.gov/files/laws-and-regulations/auction-regulations-uoc/31-cfr-part-356.pdf)

## Sensitivities and stress P&L

For a market quote vector $q$ in basis points, a unit coordinate $e_i$, and
a centered bump $b=1$ bp, the reported sensitivity is

$$
d_i=\frac{V(q-be_i)-V(q+be_i)}{2b}.
$$

Its units are USD loss per 1 bp increase. A Treasury coordinate is a
quote-space key-rate DV01. A credit index coordinate is a CS01. Rate bumps
rebuild the discount curve from the bumped par inputs. Summing the rate
sensitivities gives the first-order parallel DV01.

For a shock $\Delta q$, the first-order P&L is $-d^\top\Delta q$. The stress
engine also evaluates $V(q+\Delta q)-V(q)$, preserving curvature and rate–spread
interaction. For joint shocks it averages each group's P&L contribution in
the two orders, rates first and spreads first. The group contributions sum
to the full price change.

## Factor models and next-session risk

### Covariance and curve dimension

For trailing changes $x_j$ in basis points and normalized weights $w_j$,
the estimator centers on $\bar{x}_w=\sum_j w_j x_j$ and uses a finite-sample
weight correction.

$$
\Sigma_w=
\frac{\sum_j w_j(x_j-\bar{x}_w)(x_j-\bar{x}_w)^\top}
{1-\sum_j w_j^2}.
$$

Equal weights give the sample covariance. EWMA sets $w_j$ proportional to
$2^{-a_j/60}$ for observation age $a_j$. The shrinkage model blends 80% sample
covariance with 20% of its diagonal. Its shrinkage acts in market-quote
coordinates and reduces the size of off-diagonal covariance terms.

The three-factor model performs PCA on the Treasury block of the sample
covariance. It uses unstandardized bp changes. If $U_3$ contains the first
three orthonormal eigenvectors, it projects Treasury exposure onto
$U_3U_3^\top d_{\mathrm{rates}}$. Credit sensitivities remain in their original
coordinates. The joint covariance preserves their dependence on the retained
rate directions. The parallel model replaces the Treasury move by its
cross-tenor mean and keeps credit exposures unchanged.

### Forecast distributions

| Model | Loss construction |
| --- | --- |
| Parallel normal | Sum of rate DV01s against the mean rate change, plus credit spread risk if present |
| Three-PC normal | Three projected Treasury components, plus the original spread exposure |
| Full key-rate normal | All quote exposures and the sample covariance |
| Key-rate EWMA normal | All quote exposures and recency-weighted covariance |
| Key-rate diagonal shrinkage | All quote exposures and a fixed diagonal blend |
| Full historical simulation | One full repricing for each previous quote move, applied to the current quote state |

For a zero-mean normal loss with exposure vector $d$ for the chosen model,
$\sigma^2=d^\top\Sigma d$. At confidence $\alpha$, the forecast is

$$
\mathrm{VaR}_\alpha=\sigma\Phi^{-1}(\alpha),\qquad
\mathrm{ES}_\alpha=\sigma\,\frac{\phi(\Phi^{-1}(\alpha))}{1-\alpha},
$$

where $\Phi$ and $\phi$ are the standard normal distribution and density.
For the sample covariance, $d_i(\Sigma d)_i$ gives the factor's Euler
contribution to variance. Contributions sum to total variance and can be
negative where exposures hedge one another.

The historical estimator uses the empirical loss order statistic at rank
$\lceil n\alpha\rceil$. Its ES averages the worst $n(1-\alpha)$ observations'
worth of probability mass, with a fractional weight at the boundary.
A 250-observation window at 97.5% confidence has only 6.25 observations'
worth of tail mass.

## Walk-forward results

The forecast for the move from close $t$ to close $t+1$ uses the quote state at $t$
and only rate and spread changes ending at or before $t$. PCA, covariance and
the set of historical shocks update with the same past-only 250-observation
window. Each forecast is scored against full next-session repricing of the
same frozen cash flows. The Treasury run has **1,499 forecast dates** from
4 January 2019 to 31 December 2024, with coverage targeting 2.5% exceptions.

An exception occurs when observed loss exceeds forecast VaR. For loss $L$,
forecast quantile $q_\alpha$ and error $e=L-q_\alpha$, the quantile score is
$\max(\alpha e,(\alpha-1)e)$ in USD. Kupiec's test compares the observed hit
rate with 2.5%. Christoffersen's independence test compares a first-order
transition model with a common transition probability. The conditional
coverage test compares that transition model against a fixed 2.5% probability,
conditioning both likelihoods on the first observation. Conditional coverage
requires an unbroken sequence with both preceding states observed.

For transition counts $n_{ij}$ with preceding state $i$ and following state
$j$, let $\pi_i$ be the probability of a hit given state $i$. The conditional
log-likelihood is

$$
\ell(\pi_0,\pi_1)=\sum_{i=0}^1\big[n_{i0}\log(1-\pi_i)+n_{i1}\log\pi_i\big].
$$

The independence null restricts the two probabilities to a common fitted
value. The conditional-coverage null fixes both to $1-\alpha$. Both
likelihood-ratio tests use only observed transitions.

| Model | Exceptions | Exception rate | Mean quantile loss | Kupiec p | Conditional coverage p |
| --- | ---: | ---: | ---: | ---: | ---: |
| Parallel normal | 88 | 5.87% | 37,547 USD | <0.001 | <0.001 |
| Three-PC normal | 51 | 3.40% | 34,179 USD | 0.034 | 0.091 |
| Full key-rate normal | 51 | 3.40% | 34,170 USD | 0.034 | 0.091 |
| Key-rate EWMA normal | 44 | 2.94% | 32,875 USD | 0.293 | 0.648 |
| Key-rate diagonal shrinkage | 63 | 4.20% | 34,824 USD | <0.001 | <0.001 |
| Full historical simulation | 48 | 3.20% | 33,684 USD | 0.095 | 0.169 |

EWMA had the lowest quantile loss and the exception rate closest to the
target in this sample. Historical simulation had the smallest mean
loss minus forecast ES on its VaR breaches, at 72,063 USD against
87,009 USD for EWMA. This severity measure compares each model on the dates
it breached, so its sample changes with the method. The results support the
value of curve and volatility dynamics for this book and period.

The three PCs captured **98.15%** of Treasury quote-change variance in the
last window. Across the out-of-sample dates, applying the realized moves to the
parallel, rolling three-PC and full key-rate exposures gave mean absolute
errors of **121,241 USD**, **19,166 USD**, and **2,282 USD** against full
repricing. These are subsequent P&L approximation errors. The VaR table
measures forecast performance before the moves occurred.

## Numerical verification

The bootstrap recovers the analytical flat curve and reprices par-coupon bonds
at each input tenor. Three independently published regular Treasury auction
prices match to quoted precision when priced at their auction yields. The
largest absolute difference was **0.00000028 USD per 100 USD face**. Zero-coupon
derivatives independently check signed DV01 and CS01. The dated-pricer checks
cover end-of-month schedules, accrued interest and coupon entitlement across a
payment date.

The risk tests cover covariance, PCA on a rank-one curve, fractional historical
ES, transition likelihoods, missing quotes and walk-forward conditioning. In
the conditioning check, perturbing the outcome date and all later quotes changes
the realized loss while leaving the earlier forecast unchanged. The dated
study checks the same timing rule against published-mark targets. The current
validation tests check the retained data hashes, matched forecast dates, issuer
partitioning and the P&L decomposition.

[Current validation tests](../tests/test_extended_validation.py) ·
[Historical verification suite and auction fixtures](https://github.com/KVInator/bond-portfolio-risk-engine/tree/3c61ce4fe5707a1cdf682fc5d539892364f2a90c/tests)

## References

- Robert Litterman and José Scheinkman (1991), [Common Factors Affecting Bond Returns](https://math.nyu.edu/inmemoriam/avellaneda/Litterman1991.pdf).
- Paul H. Kupiec (1995), [Techniques for Verifying the Accuracy of Risk Measurement Models](https://fedinprint.org/item/fedgfe/34596/original).
- Peter F. Christoffersen (1998), [Evaluating Interval Forecasts](https://users.ssc.wisc.edu/~behansen/718/Christoffersen1998.pdf).
- U.S. Treasury Fiscal Data, [Treasury Securities Auction Data](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data).
