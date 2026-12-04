# Bond Portfolio Risk Engine

A valuation and risk study for **USD fixed-rate bond portfolios**. The engine
bootstraps Treasury discount factors, prices coupon cash flows, and measures
exposure to individual Treasury tenors and corporate spread factors. It compares
six one-session risk forecasts and reconciles dated Treasury valuations and P&L
against published buyback prices.

The research asks how much risk a single parallel DV01 misses, how well a
three-factor approximation recovers it, and whether the additional curve
information improves out-of-sample VaR. A separate study measures the price
basis between a fitted Treasury curve and executed buyback observations.

[Data and reproducibility](docs/reproducibility.md) ·
[Treasury buyback evidence](docs/treasury_reconciliation.md) ·
[Run the project](#implementation-and-reproduction)

## Interactive research notebook

The [executed notebook](notebooks/bond_portfolio_risk.ipynb) prices actual
Treasury cash flows, rebuilds the bullet/barbell example, and compares curve
sensitivities, full repricing and six risk forecasts against published bond
marks. Its default dataset contains **400,390 daily prices on 530 Treasury
CUSIPs** from January 2010 to February 2016. Across the 498 shared forecast
dates, full historical repricing had the lowest mean VaR quantile loss for
the barbell and parallel normal had the lowest for the bullet.
[Dataset construction and dated results](docs/treasury_history.md)

Launch from the repository root with the existing environment. The notebook
can rerun from the checked-in Treasury snapshot without fetching market data.

~~~sh
scratch/venv/bin/python -m pip install jupyterlab
PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 scratch/venv/bin/python -m jupyterlab notebooks/bond_portfolio_risk.ipynb
~~~

## Curve risk in a duration-matched book

![Key-rate DV01 and stress P&L for a five-year bullet and a two-year/ten-year barbell](docs/figures/duration_matched_curve_risk.png)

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
| Dated Treasury buybacks | 112 accepted buyback prices on 44 CUSIPs | Fiscal Data auction terms, buyback prices and settlement dates | Clean-price errors and P&L over successive observations in the same CUSIP |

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
study does not reconstruct earlier revisions or publication latency. [Input fields and inclusion rules](docs/reproducibility.md)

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

## Observed Treasury price and P&L reconciliation

For each CUSIP, the engine values its dated cash flows against the operation-date
curve and settlement date. Net coupon cash $C_{01}$ over the two settlements
and the dirty marks give interval P&L.

$$
\Pi_{01}=P_{\mathrm{dirty},1}-P_{\mathrm{dirty},0}+C_{01}.
$$

The modeled P&L splits into carry $C_{01}+A_1-A_0$, the change in clean price
as settlement moves forward on the opening curve, and the effect of moving
from the opening to the closing curve at the ending settlement. Observed
dirty marks combine accepted clean prices with modeled accrued interest.
The observed-minus-modeled interval residual therefore reflects the change
in clean-price basis.

| Quantity | Sample | USD per 100 USD face |
| --- | ---: | ---: |
| Mean absolute clean-price error | 112 marks | 0.472455 |
| Mean signed clean-price error, modeled minus observed | 112 marks | +0.469033 |
| Mean absolute interval P&L error | 68 intervals | 0.130425 |
| Largest absolute P&L attribution residual | 68 intervals | $1.33\times10^{-14}$ |

The mostly positive level error shows a persistent gap between the benchmark
curve and the accepted buyback prices. The smaller interval error measures the
change in that gap. Buybacks cover selected off-the-run securities at operation
times, while the curve comes from a later daily snapshot. The observed intervals
span 16 to 111 Treasury sessions. [Buyback sample and conventions](docs/treasury_reconciliation.md)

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
the realized loss while leaving the earlier forecast unchanged. The auction
and buyback comparisons exercise different questions. The former checks pricing
conventions at issuance, and the latter measures fitted-curve errors against
security-level price observations. [Retained verification suite and auction fixtures](https://github.com/KVInator/bond-portfolio-risk-engine/tree/3c61ce4fe5707a1cdf682fc5d539892364f2a90c/tests)

## Implementation and reproduction

Python 3.11 or newer is required. Run from the repository root on macOS or
Linux.

~~~sh
python3 -m venv scratch/venv
scratch/venv/bin/python -m pip install -r requirements.txt
scratch/venv/bin/python -B -m bond_risk
scratch/venv/bin/python -B -m bond_risk.reconcile
~~~

On Windows, create the environment with Python and use
`scratch\venv\Scripts\python.exe` in place of `scratch/venv/bin/python`.
The default Treasury study downloads H.15 inputs via FRED and saves report
tables, the chart and an input manifest under `scratch/runs/treasury`.
The reconciliation reads retained buyback inputs and writes the two price and
P&L tables under `scratch/runs/reconciliation`. Both accept an official
Treasury flat file through `--treasury-csv` for offline runs. The mixed
book uses a locally supplied FRED OAS export. [Source queries, environment and output schemas](docs/reproducibility.md)

| Location | Responsibility |
| --- | --- |
| `bond_risk/market.py` | Market input validation, date alignment and one-session changes |
| `bond_risk/pricing.py`, `bond_risk/treasury.py` | Shared par curve, signed portfolio repricing and dated Treasury cash flows |
| `bond_risk/risk.py`, `bond_risk/scenarios.py` | Risk estimation, backtesting, exposure matching and scenario P&L |
| `bond_risk/__main__.py`, `bond_risk/report.py`, `bond_risk/reconcile.py` | Study entry points, reporting and mark reconciliation |
| `data/portfolios/`, `data/treasury_buybacks/` | Illustrative positions and published Treasury buyback inputs |
| `data/treasury_history/`, `notebooks/` | Daily security marks, Treasury terms and the executed portfolio study |
| `docs/`, `docs/figures/` | Study methods, source details and retained figures |

## References

- Robert Litterman and José Scheinkman (1991), [Common Factors Affecting Bond Returns](https://math.nyu.edu/inmemoriam/avellaneda/Litterman1991.pdf).
- Paul H. Kupiec (1995), [Techniques for Verifying the Accuracy of Risk Measurement Models](https://fedinprint.org/item/fedgfe/34596/original).
- Peter F. Christoffersen (1998), [Evaluating Interval Forecasts](https://users.ssc.wisc.edu/~behansen/718/Christoffersen1998.pdf).
- U.S. Treasury Fiscal Data, [Treasury Securities Buybacks](https://fiscaldata.treasury.gov/datasets/treasury-securities-buybacks/) and [Treasury Securities Auction Data](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data).

## Author

Kartik Vij
