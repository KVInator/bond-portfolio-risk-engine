# Bond Portfolio Risk Engine

A Python valuation and market-risk study for **USD fixed-rate bond portfolios**.
The engine bootstraps Treasury discount curves, values dated coupon cash flows,
measures key-rate and credit-spread sensitivities, and backtests one-session
VaR against published Treasury marks. A separate TRACE-derived study tests
whether industry and maturity effects explain spread returns on held-out
corporate issuers.

[Executed research notebook](notebooks/bond_portfolio_risk.ipynb) ·
[Treasury results](#treasury-walk-forward-validation) ·
[Corporate results](#corporate-spread-risk) ·
[Reproduction](#implementation-and-reproduction)

![Key-rate DV01 and scenario P&L for duration-matched Treasury portfolios](figures/duration_matched_curve_risk.png)

On 31 December 2024, the illustrative 5Y bullet and 2Y/10Y barbell both have
**USD 100 million of PV** and **USD 44,555/bp of parallel DV01**. A 75 bp selloff
at the five-year point costs the bullet USD 3.31 million. The par-coupon
barbell stays at par because its two maturity quotes are unchanged. With a
bear steepener, the barbell loses roughly twice as much as the bullet.

## Results at a glance

| Question | Result |
| --- | --- |
| How much can parallel DV01 miss? | Under the bear steepener, the par-coupon bullet lost USD 0.83m and the barbell USD 1.65m in full repricing. Under a parallel +100 bp move, their losses were USD 4.34m and USD 4.29m. |
| Do curve-aware forecasts improve on the parallel model? | Across 247 common 2022 dates per Treasury book, full historical repricing cut mean 97.5% VaR quantile loss by **22.3–30.8%**. Key-rate EWMA had the lowest mean score on each book. |
| Were the 2022 tails well calibrated? | Full historical repricing recorded **16–17 breaches per book**, down from **29–35** for parallel normal. The nominal expectation was **6.175**. |
| Does a different discount curve improve observed P&L? | The Fed Svensson curve lowered P&L MAE for the bullet and 3Y/7Y barbell, and raised it for the 2Y/10Y barbell. |
| Do industry and maturity effects improve spread attribution? | On 406,953 held-out corporate bond-session pairs, they reduced error by **0.843 bp** under relative spread moves. The absolute market-only model had the smallest error overall. |

## Contents

- [Market data and sample construction](#market-data-and-sample-construction)
- [Curve construction and bond valuation](#curve-construction-and-bond-valuation)
- [Key-rate exposure and stress testing](#key-rate-exposure-and-stress-testing)
- [Portfolio P&L and pricing attribution](#portfolio-pl-and-pricing-attribution)
- [Risk forecasts and evaluation](#risk-forecasts-and-evaluation)
- [Treasury walk-forward validation](#treasury-walk-forward-validation)
- [Corporate spread risk](#corporate-spread-risk)
- [Numerical verification](#numerical-verification)
- [Implementation and reproduction](#implementation-and-reproduction)

## Market data and sample construction

| Input | Coverage | Role |
| --- | --- | --- |
| Historical FedInvest marks | 4 Jan 2010–23 Feb 2016. 400,390 marks on 530 CUSIPs, with 399,276 adjacent same-security pairs. | Original dated experiment and four historical validation cohorts. |
| Later FedInvest marks | 3 Jan–30 Dec 2022. 80,841 marks on 378 CUSIPs across 249 sessions. | Two half-year validation cohorts. Earlier curve observations supply the forecast warm-up. |
| Treasury original auction terms | Coupon, dated date, issue date and maturity for each retained security. | Contractual regular cash flows. Reopenings use the original terms. |
| Treasury par yields and Fed Svensson parameters | Daily par yields at 6M, 1Y, 2Y, 3Y, 5Y, 7Y, 10Y, 20Y and 30Y. A separate zero-curve parameter series supplies the challenger. | Bootstrapped pricing and an independent fitted-curve comparison. |
| H.15 constant-maturity rates | 1,750 complete sessions from 2 Jan 2018–31 Dec 2024. | Constant-tenor reference portfolio and repeatable curve-shock benchmarks. |
| TRACE-derived OSBAP data | Jul 2023–Dec 2024. 3,319,858 source rows and 2,290,860 eligible consecutive pairs before the split. | Corporate spread factor comparison on held-out issuers. |

The Treasury security panel contains noncallable nominal coupon notes and bonds.
The historical build removed 202 off-calendar rows and 585 invalid closing
prices from 401,177 nominal observations. Marks cover 1,535 of 1,537 curve
sessions. The pinned archive matches **all 828 closing prices** checked
against FedInvest on 3 Jan 2012, 20 Jun 2013 and 23 Feb 2016 at the displayed
precision. The closing field is treated as clean price per USD 100 face and
accrual is calculated on the same date. Published marks provide a valuation
benchmark with an unspecified intraday cutoff and trade settlement convention.
[FedInvest historical prices](https://www.treasurydirect.gov/GA-FI/FedInvest/selectSecurityPriceDate) ·
[Pinned FedInvest archive](https://github.com/grfiv/ustreasuries/blob/9047d4f3f23df7191b2a91f6186ffff93d8baa90/R/sysdata.rda) ·
[Treasury Fiscal Data auction records](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/)

Source percentages are converted to basis points at ingestion. A quote change
requires two complete consecutive Treasury sessions. An incomplete row breaks
adjacency on either side, and there is no forward fill. The H.15 series use
`DGS6MO` and `DGS1` through `DGS30` at the listed tenors. All 15,750 selected
H.15 quotes matched the corresponding Treasury archive entries. The study
uses retained publication vintages, including the Treasury's December 2021
curve-methodology change.
[Federal Reserve H.15](https://www.federalreserve.gov/releases/h15/) ·
[Treasury par yield archive](https://home.treasury.gov/interest-rates-data-csv-archive/) ·
[Treasury curve methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)

The Treasury panels retain compressed clean marks, security terms, par yields
and SHA-256 manifests. The 2022 panel also includes the fitted zero-curve
parameters. Corporate data in the repository comprise the exact scoring
calendar, daily errors, summary statistics and a manifest for the pinned raw
source.
[Historical snapshot](data/treasury_history/manifest.json) ·
[2022 snapshot](data/treasury_validation/manifest.json) ·
[Credit data manifest](data/credit_validation/manifest.json)

## Curve construction and bond valuation

### Bootstrap from par rates

Interpolate the quoted par curve onto semiannual maturities $t_j=j/2$. For a
unit-face par bond at $t_j$, the per-period coupon is $c_j=y(t_j)/2$ when the
par yield $y$ is in decimal units. Its present value is one, which gives the
recursive discount factor

~~~math
1=c_j\sum_{k=1}^{j-1}D_k+(1+c_j)D_j,\qquad
D_j=\frac{1-c_j\sum_{k=1}^{j-1}D_k}{1+c_j}.
~~~

Dated cash flows use log-linear interpolation of $D(t)$, with $D(0)=1$.
This implies a constant instantaneous forward within each grid interval.
The bootstrap requires positive discounts and permits discounts above one
when rates are negative.

### Dated coupons and clean prices

For a regular Treasury note or bond, the coupon schedule is anchored at
maturity. For settlement $d$ between coupon dates $d_0$ and $d_1$, the
elapsed fraction is $f=(d-d_0)/(d_1-d_0)$ in actual calendar days. With
annual coupon $C$ per USD 100 face, accrued interest is $A(d)=Cf/2$ and the
time to the next cash flow is $(1-f)/2$ years. Subsequent regular periods
add half a year each.

~~~math
P_{\mathrm{dirty}}(d)=\sum_j C_jD(t_j),\qquad
P_{\mathrm{clean}}(d)=P_{\mathrm{dirty}}(d)-A(d).
~~~

The final $C_j$ includes the principal. For the illustrative fixed-tenor
rates-and-credit portfolio, each discount is multiplied by
$\exp(-s_i t_j)$ using the holding's flat index spread $s_i$ in decimal units.
Treasuries have $s_i=0$. The BBB and high-yield index series supply segment
spread proxies. The instrument scope covers regular fixed-rate coupons and
fixed principal.
[Treasury auction and accrual conventions](https://www.treasurydirect.gov/files/laws-and-regulations/auction-regulations-uoc/31-cfr-part-356.pdf) ·
[BBB index OAS](https://fred.stlouisfed.org/series/BAMLC0A4CBBB) ·
[High-yield index OAS](https://fred.stlouisfed.org/series/BAMLH0A0HYM2)

### Fitted zero-curve challenger

The Gürkaynak–Sack–Wright series supplies daily Svensson parameters. With
$g(x)=(1-e^{-x})/x$, $g(0)=1$, and $x_k=t/\tau_k$, the fitted continuous
zero rate in percent and its discount factor are

~~~math
\begin{aligned}
z(t)&=\beta_0+\beta_1g(x_1)+\beta_2[g(x_1)-e^{-x_1}]
+\beta_3[g(x_2)-e^{-x_2}],\\
D_{\mathrm{SV}}(t)&=\exp[-tz(t)/100].
\end{aligned}
~~~

Both pricers use the same coupon schedule, accrual, settlement dates and
cash-flow amounts. Their difference on a common date therefore measures the
effect of the curve specification under those conventions.
[Federal Reserve nominal yield curve](https://www.federalreserve.gov/data/nominal-yield-curve.htm)

## Key-rate exposure and stress testing

For market quote vector $q$ in basis points, unit coordinate $e_i$ and
bump $b=1$ bp, the signed loss sensitivity at coordinate $i$ is

~~~math
d_i=\frac{V(q-be_i)-V(q+be_i)}{2b},\qquad
\Delta V_{\mathrm{linear}}=-d^\top\Delta q.
~~~

Rate bumps rebuild the discount curve. A Treasury input produces a
quote-space key-rate DV01, and a credit spread input produces CS01. Positive
sensitivity means a loss on an increase in the quote. The sum of the
Treasury sensitivities gives first-order parallel DV01. Full scenario
revaluation uses $V(q+\Delta q)-V(q)$, preserving nonlinear price response.
For joint rate–spread scenarios, averaging the effects in both shock orders
allocates their interaction and makes the two contributions sum to total P&L.

To construct a matched barbell, let $p_i$ and $d_i$ be dirty PV and parallel
DV01 per USD 100 face for each wing. Solve for holdings $n_S,n_L$ in units
of USD 100 face against the bullet's target value $V_*$ and DV01 $D_*$.

~~~math
\begin{bmatrix}p_S & p_L\\ d_S & d_L\end{bmatrix}
\begin{bmatrix}n_S\\n_L\end{bmatrix}
=\begin{bmatrix}V_*\\D_*\end{bmatrix}.
~~~

| Scenario on the 31 Dec 2024 curve | 5Y bullet P&L | 2Y/10Y barbell P&L |
| --- | ---: | ---: |
| Parallel +100 bp | −USD 4.34m | −USD 4.29m |
| Bear steepener | −USD 0.83m | −USD 1.65m |
| Five-year belly +75 bp | −USD 3.31m | USD 0.00m |
| March 2020 Treasury move | −USD 1.46m | −USD 2.27m |

The bear steepener is zero through 2Y, +50 bp at 10Y, and +100 bp at 30Y.
The belly shock tapers to zero at 2Y and 10Y. The historical scenario applies
the 9–18 March 2020 endpoint move to the December 2024 portfolio. Equal
parallel DV01 constrains exposure in one direction. The residual gap under
a large parallel shock reflects nonlinear repricing, and the shaped shocks
expose differences in where the two books carry risk.

## Portfolio P&L and pricing attribution

Let $M_t$ be a published clean mark, $P_t$ the modeled clean price and
$P_{t+1\mid t}$ the modeled end-date clean price using the opening curve.
Let $K_{t,t+1}$ be cash paid over the interval and $\Delta A$ the change in
accrued interest. Per USD 100 face,

~~~math
\begin{aligned}
\Pi_{\mathrm{mark}} &= (M_{t+1}-M_t)+\Delta A+K_{t,t+1},\\
\mathrm{Carry} &= \Delta A+K_{t,t+1},\\
\mathrm{Roll} &= P_{t+1\mid t}-P_t,\\
\mathrm{Curve} &= P_{t+1}-P_{t+1\mid t},\\
\Pi_{\mathrm{model}} &= \mathrm{Carry}+\mathrm{Roll}+\mathrm{Curve}.
\end{aligned}
~~~

Scaling each security result by signed face divided by 100 and summing gives
portfolio P&L. The forecast adds the known-at-opening carry and roll to model
P&L, equivalently subtracting it from loss VaR and ES. For attribution after
the quote move, the parallel, PCA and full key-rate methods replace the curve
term with a linear approximation. Reconciliation tracks the residual against
published marks separately from the error against full model repricing.

## Risk forecasts and evaluation

### Covariance and factor exposures

Let $x_j$ be a vector of trailing one-session quote changes in bp, and $w_j$
nonnegative weights summing to one. The weighted covariance uses the
finite-sample correction

~~~math
\bar{x}_w=\sum_j w_jx_j,\qquad
\Sigma_w=
\frac{\sum_j w_j(x_j-\bar{x}_w)(x_j-\bar{x}_w)^\top}
{1-\sum_jw_j^2}.
~~~

The default window has 250 usable moves. Equal weights give sample covariance.
EWMA uses weights proportional to $2^{-a_j/60}$ for observation age $a_j$.
Diagonal shrinkage uses $0.8\Sigma+0.2\,\mathrm{diag}(\Sigma)$, with the
diagonal treated as a matrix. PCA uses unstandardized bp changes from the
Treasury covariance block and projects rate exposures onto $U_3U_3^\top$.
Credit exposures retain their original coordinates in the joint covariance.

| Model | One-session risk construction |
| --- | --- |
| Parallel normal | Total rate DV01 applied to the cross-tenor mean move. |
| Three-PC normal | Rate DV01 projected onto the first three Treasury components. |
| Full key-rate normal | All quote-space sensitivities with sample covariance. |
| Key-rate EWMA normal | All quote-space sensitivities with recency-weighted covariance. |
| Key-rate diagonal shrinkage | All quote-space sensitivities with off-diagonal covariance terms shrunk toward zero. |
| Full historical repricing | Revalue the current portfolio once for every prior joint quote shock in the estimation window. |

The normal models include unprojected spread exposures when the portfolio
contains corresponding holdings. For effective exposure vector $d$,
zero-mean normal market-move loss has volatility
$\sigma=\sqrt{d^\top\Sigma d}$. Euler contributions to variance are
$d_i(\Sigma d)_i$ and sum to the total. Offset exposures can contribute
negatively. At confidence $\alpha$, market-move VaR and ES are

~~~math
\mathrm{VaR}_\alpha=\sigma\Phi^{-1}(\alpha),\qquad
\mathrm{ES}_\alpha=\sigma\frac{\phi(\Phi^{-1}(\alpha))}{1-\alpha}.
~~~

Historical VaR is the loss order statistic at rank $\lceil n\alpha\rceil$.
Historical ES averages the worst $n(1-\alpha)$ observations' worth of
[Latest release (v1.0.0)](https://github.com/KVInator/bond-portfolio-risk-engine/releases/tag/v1.0.0)

probability, assigning the fractional part to the boundary observation. A
250-observation window at 97.5% confidence supplies 6.25 observations' worth
of tail mass.

### Backtest design

The forecast made on $t$ uses the quote state on $t$ and only changes ending
at or before $t$. The next eligible one-session P&L sets the realized loss.
An exception occurs when observed loss exceeds forecast VaR. For loss
$L$ (negative P&L), forecast $q_\alpha$ and $e=L-q_\alpha$, the quantile score in USD is

~~~math
\ell_\alpha(L,q_\alpha)=\max\{\alpha e,(\alpha-1)e\}.
~~~

Lower is better. Kupiec tests the exception frequency against $1-\alpha$.
Christoffersen independence compares one common hit probability with
separate hit probabilities $\pi_i$ conditional on the preceding state $i$.
The conditional-coverage test compares the transition model against a fixed
$1-\alpha$. With transition counts $n_{ij}$ the conditional log-likelihood is

~~~math
\ell(\pi_0,\pi_1)=
\sum_{i=0}^{1}\left[n_{i0}\log(1-\pi_i)+n_{i1}\log\pi_i\right].
~~~

The transition likelihoods condition on the first observation. Conditional
coverage requires a contiguous hit sequence and observations of both
preceding states.


## Treasury walk-forward validation

### One fixed cohort, then repeated portfolio formation

The worked notebook cohort forms a 5Y bullet and a 2Y/10Y barbell on
3 Jan 2012, using the closest observed securities at each target maturity.
Both books open at USD 100 million model dirty PV and USD 46,878.64/bp
parallel DV01. The positions stay fixed for 498 shared adjacent intervals
ending through 30 Dec 2013.

| Book | Parallel P&L MAE | Three-PC MAE | Key-rate MAE | Full repricing MAE | Lowest VaR quantile score |
| --- | ---: | ---: | ---: | ---: | --- |
| 5Y bullet | USD 34,305 | USD 20,711 | USD 21,512 | USD 21,553 | Parallel normal, USD 8,868, 18/498 breaches |
| 2Y/10Y barbell | USD 38,246 | USD 16,428 | USD 16,437 | USD 16,454 | Full historical, USD 11,351, 16/498 breaches |

All four MAEs in the table use published-mark P&L. Against full model
repricing, key-rate approximation error was only USD 179 for the bullet
and USD 261 for the barbell. For the bullet, the parallel VaR frequency
test gave $p=0.135$ while the exception-independence test gave $p=0.023$.
The barbell's parallel model breached on 38 dates. The same six estimators
can behave differently across portfolios built on the same formation date.

The repeated study adds a 3Y/7Y barbell and forms new books on the first
complete session of each listed half-year. The chosen securities must be
within six months of the 2Y, 3Y, 5Y, 7Y and 10Y targets. Every portfolio
in a cohort is scored on the same intervals. A scored interval requires
adjacent marks for all selected bonds, complete par quotes on both dates, and
250 trailing quote changes. The curve challenger also requires fitted Svensson
parameters on both dates. The six estimators and the switching threshold are fixed for
the later-period comparison.

| Cohort | Formation date | End date | Common forecast dates per book |
| --- | --- | --- | ---: |
| 2012 H1 | 3 Jan 2012 | 29 Jun 2012 | 125 |
| 2013 H1 | 2 Jan 2013 | 28 Jun 2013 | 123 |
| 2014 H1 | 2 Jan 2014 | 30 Jun 2014 | 123 |
| 2015 H1 | 2 Jan 2015 | 30 Jun 2015 | 124 |
| 2022 H1 | 3 Jan 2022 | 30 Jun 2022 | 123 |
| 2022 H2 | 1 Jul 2022 | 30 Dec 2022 | 124 |

### Forecast scores in 2022

| Book | Parallel normal score | Full historical score | Key-rate EWMA score | Historical minus parallel, 95% interval | Exceptions, parallel to historical |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5Y bullet | USD 41,033 | USD 28,393 | USD 27,815 | −USD 12,639 [−19,457, −7,316] | 35 to 16 |
| 3Y/7Y barbell | USD 37,345 | USD 27,115 | USD 26,019 | −USD 10,230 [−16,075, −5,726] | 32 to 17 |
| 2Y/10Y barbell | USD 31,413 | USD 24,402 | USD 23,257 | −USD 7,011 [−10,588, −4,346] | 29 to 16 |

![Treasury VaR exceptions and paired quantile-loss differences for the 2022 portfolios](figures/treasury_forecast_validation.png)

The paired intervals resample 10-session blocks within each cohort
with 2,000 replicates. Score differences are computed on common dates
within each book, so the intervals measure time-sampling variation within
the stated cohorts. They are conditional on the retained vintages and book
design. The later study is a historical comparison across two half-year
cohorts, with just over six nominal exceptions expected per book.

An exposure rule chooses full historical repricing when opening full key-rate
forecast volatility is at least 10% above parallel-model volatility. It chooses
parallel normal otherwise. The rule picked full historical on every 2022 date
and reproduced its scores exactly. For the re-formed historical bullet it
picked full historical on 89.9% of dates. The fixed threshold provided
little evidence of useful switching on these samples.

### Where the published-mark P&L error comes from

| 2022 book | Parallel MAE | Three-PC MAE | Key-rate MAE | Full par repricing MAE | Full Svensson repricing MAE |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5Y bullet | USD 78,875 | USD 31,566 | USD 24,857 | USD 24,722 | USD 22,787 |
| 3Y/7Y barbell | USD 66,949 | USD 22,765 | USD 16,433 | USD 16,476 | USD 16,181 |
| 2Y/10Y barbell | USD 49,237 | USD 20,589 | USD 19,778 | USD 19,808 | USD 27,409 |

Each column uses the same common-date mark P&L. Clean-price MAE was
USD 0.082 per USD 100 face under the par bootstrap, versus USD 0.160 under
Svensson. The fitted curve improved daily P&L on two books despite its
larger clean-price error across the matched bond-date marks. Price levels
and changes in pricing basis measure different aspects of fit.

For the largest parallel VaR misses, the notebook decomposes the signed P&L
difference into a residual to Svensson, a curve-choice effect, a key-rate
linearization error, and the effect of replacing the quote vector with a
parallel move.

~~~math
\begin{aligned}
\Pi_{\mathrm{mark}}-\Pi_{\mathrm{parallel}}
={}&(\Pi_{\mathrm{mark}}-\Pi_{\mathrm{SV}})
  +(\Pi_{\mathrm{SV}}-\Pi_{\mathrm{par}})\\
 &+(\Pi_{\mathrm{par}}-\Pi_{\mathrm{KRD}})
  +(\Pi_{\mathrm{KRD}}-\Pi_{\mathrm{parallel}}).
\end{aligned}
~~~

![Dated curve comparison and decomposition of large parallel VaR misses](figures/treasury_curve_attribution.png)

### Constant-tenor reference

A separate illustrative book holds fixed 2Y, 5Y, 10Y and 30Y tenors with
USD 100 million total face. Its 1,499 forecasts from 4 Jan 2019 to
31 Dec 2024 use full next-session repricing of frozen cash flows as the
outcome. That isolates market-move P&L against a model reference.

| Model | Exceptions | Exception rate | Mean quantile loss | Kupiec p | Conditional coverage p |
| --- | ---: | ---: | ---: | ---: | ---: |
| Parallel normal | 88 | 5.87% | USD 37,547 | <0.001 | <0.001 |
| Three-PC normal | 51 | 3.40% | USD 34,179 | 0.034 | 0.091 |
| Full key-rate normal | 51 | 3.40% | USD 34,170 | 0.034 | 0.091 |
| Key-rate EWMA normal | 44 | 2.94% | USD 32,875 | 0.293 | 0.648 |
| Key-rate diagonal shrinkage | 63 | 4.20% | USD 34,824 | <0.001 | <0.001 |
| Full historical repricing | 48 | 3.20% | USD 33,684 | 0.095 | 0.169 |

The final three-PC fit captured 98.15% of Treasury quote-change variance.
Across the forecast dates, parallel, three-PC and full key-rate P&L
approximations gave MAEs of USD 121,241, USD 19,166 and USD 2,282 against
subsequent full repricing. Those error measurements use realized quote
moves. The VaR comparison evaluates forecasts made before the moves.

## Corporate spread risk

### Issuer split and factor calibration

The source is the pinned 2026 daily release of **Open Source Bond Asset
Pricing**, built from enhanced and 144A TRACE observations. Its spread
subtracts a maturity-matched Treasury yield from the bond yield. Both
endpoints must pass the filters below and be consecutive on the retained
Treasury calendar.
[OSBAP data and attribution](https://openbondassetpricing.com/data/) ·
[Stage 1 data dictionary](https://github.com/Alexander-M-Dickerson/trace-data-pipeline/blob/main/stage1/DATA_DICTIONARY.md)

| Filter | Requirement |
| --- | --- |
| Identity and industry | Nine-character CUSIP and industry code 1–12 |
| Liquidity proxy | At least two trades per daily observation |
| Remaining maturity and modified duration | 0.5–30 years and 0.25–25 years, respectively |
| Opening and closing spreads | 5–1,500 bp |
| Minimum daily sample | 60 fit pairs and 15 holdout pairs |

The first six CUSIP characters define the issuer grouping key. About
one quarter of these prefixes are held out via a deterministic SHA-256
split. All bonds from the same prefix stay on the same side. For each day
the fit uses only contemporaneous observations from the fit issuers.
Maturity buckets have boundaries at three and seven years and all effect
categories use opening characteristics.

For spread $s_{i,t-1}$ in decimals and lagged modified duration $D_{i,t-1}$,
the target spread-return proxy is $R^{\mathrm{spr}}_{i,t}\approx
-10^4D_{i,t-1}\Delta s_{i,t}$ in return bp. The fit response
$y_{i,t}$ is either absolute $\Delta s_{i,t}$ or relative
$\Delta s_{i,t}/s_{i,t-1}$. The market fit uses the daily cross-sectional
mean. The expanded fit adds industry and maturity indicators $x_i$
with an unpenalized intercept $a$.

~~~math
(\widehat a_t,\widehat\beta_t)=
\mathop{\mathrm{argmin}}_{a,\beta}
\left[
\sum_{i\in\mathrm{fit}(t)}(y_{i,t}-a-x_i^\top\beta)^2+
25\|\beta\|_2^2
\right].
~~~

A relative prediction is multiplied by the held-out bond's prior spread
to restore an absolute move. Both predictions use the same lagged duration
conversion before scoring. Each date receives equal weight in the headline
MAE, and paired inference resamples date blocks rather than treating bond-day
pairs as independent.

### Corporate results

The 2024 evaluation covers **406,953 held-out pairs over 250 sessions**
on 4,231 CUSIPs and 804 issuer prefixes.

| Shock convention | Market-only MAE | Industry and maturity MAE | Expanded minus market | Paired 95% interval |
| --- | ---: | ---: | ---: | ---: |
| Absolute | 22.527 bp | 22.566 bp | +0.039 bp | [−0.163, +0.247] bp |
| Relative | 24.792 bp | 23.949 bp | −0.843 bp | [−1.107, −0.632] bp |

![Corporate spread-return MAE and paired effects of industry and maturity](figures/corporate_spread_validation.png)

Industry and maturity improved the relative model. The absolute market-only
model scored best overall. This comparison measures same-session explanation
on unseen issuer prefixes using other issuers' marks. It does not estimate a
prior-day forecast of the next spread move or a contract-level option-adjusted
return.

## Numerical verification

| Check | Reference |
| --- | --- |
| Curve recursion and cash-flow PV | Analytical flat curve and par-coupon bonds at the curve input tenors |
| Dated pricing | Three Treasury auction prices reproduced at published precision. Largest absolute difference was USD 0.00000028 per USD 100 face. |
| Sensitivity signs and units | Independent zero-coupon derivatives for rate and spread moves |
| Coupon and calendar handling | End-of-month schedules, actual-over-actual accrued interest and coupon entitlement through a payment date |
| Forecast timing | Perturbing the outcome date and subsequent quotes changes realized loss while preserving the earlier forecast. |
| Release evidence | Snapshot hashes, common forecast coverage, the signed P&L identity and issuer partitioning |

The empirical comparisons condition on the retained pricing vintages and
calendar. A wider set of later-period regimes and timestamp-aligned security
marks would distinguish persistent model performance from sample-specific
results and mark timing effects.

## Implementation and reproduction

### Run the retained studies

Use **Python 3.11 or newer** from the repository root. The reference rate
run used Python 3.12.16 with NumPy 2.3.5, pandas 2.2.3, SciPy 1.17.0 and
Matplotlib 3.10.8.

~~~sh
python3 -m venv scratch/venv
source scratch/venv/bin/activate
python -m pip install -r requirements.txt
python -B -m bond_risk.validation
python -B -m bond_risk.validation_charts \
  --treasury-results scratch/runs/validation --out scratch/runs/figures
~~~

After installation, the cohort run and figure generation use bundled inputs.
Treasury outputs include coverage, scores, paired differences, P&L attribution,
curve residuals, routing decisions and clean-price errors. The figure command
uses the retained corporate aggregates. Windows activation uses
`.\scratch\venv\Scripts\Activate.ps1` in PowerShell.

### Interactive research notebook

[Open the executed notebook](notebooks/bond_portfolio_risk.ipynb) for the
bond cash-flow audit, scenario revaluation, individual forecast breaches,
PCA loadings and the full comparative tables. Run JupyterLab from the
repository root with the project environment active.

~~~sh
python -m pip install jupyterlab
PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 python -m jupyterlab notebooks/bond_portfolio_risk.ipynb
~~~

For VS Code, register the same environment once and select
**Python (Bond Portfolio Risk)** before running all cells.

~~~sh
python -m pip install ipykernel
python -m ipykernel install --user --name bond-portfolio-risk \
  --display-name "Python (Bond Portfolio Risk)" --env PYTHONPATH "$PWD"
~~~

### Reference portfolios and source reconstruction

The constant-tenor reference reads H.15 from FRED by default or accepts the
official Treasury par curve CSV through `--treasury-csv`. Portfolio inputs
specify signed face, annual coupon, remaining tenor and spread factor.
Tenors must lie on the 0.5–30Y semiannual grid. For the mixed portfolio,
supply a local FRED export with BBB and high-yield OAS columns and set the
date bounds to the available history.

~~~sh
python -B -m bond_risk
python -B -m bond_risk --treasury-csv scratch/data/treasury-archive.csv
python -B -m bond_risk --start 2024-01-01 --end 2026-09-30 \
  --portfolio data/portfolios/rates_and_credit.csv --credit-csv scratch/data/ice-oas.csv \
  --output scratch/runs/rates-and-credit
~~~

To rebuild the historical Treasury input, supply the [official par curve
archive CSV](https://home.treasury.gov/interest-rates-data-csv-archive/) at
`scratch/data/treasury-archive.csv`. The builder reads the pinned R archive
and fetches original auction terms. The later panel uses date-by-date
FedInvest downloads, with validated daily files reused on restart. The
later start date for normalization includes 2020–2021 curve warm-up even
though the mark downloads start on 3 Jan 2022.

~~~sh
python -m pip install pyreadr
python -B -m bond_risk.treasury_data --historical-archive \
  --start 2010-01-04 --end 2016-02-23 \
  --treasury-csv scratch/data/treasury-archive.csv --output scratch/data/treasury-history

python -B -m bond_risk.fedinvest --start 2022-01-03 --end 2022-12-30 \
  --treasury-csv scratch/data/treasury-archive.csv
python -B -m bond_risk.treasury_data --snapshots scratch/data/fedinvest \
  --start 2020-01-01 --end 2022-12-31 \
  --treasury-csv scratch/data/treasury-archive.csv --output scratch/data/treasury-2022
~~~

The corporate experiment reads only the required columns and date range
from the pinned Parquet source, about 1.9 GB before projection. To use a
local copy, pass `--source path/to/stage1_daily_panel_2026.parquet`.

~~~sh
python -m pip install duckdb
python -c "import duckdb; duckdb.connect().execute('INSTALL httpfs')"
python -B -m bond_risk.credit
~~~

| Path | Responsibility |
| --- | --- |
| [`bond_risk/`](bond_risk/) | Curve construction, bond valuation, market risk, reconciliation and empirical validation |
| [`data/`](data/) | Treasury snapshots, retained credit statistics, source manifests and portfolio input CSVs |
| [`figures/`](figures/) | Published stress, forecast, attribution and credit results |
| [`notebooks/`](notebooks/) | Executed research notebook backed by the Python package |

### Report outputs

| Output | Contents |
| --- | --- |
| `treasury_coverage.csv`, `treasury_forecasts.csv` | Cohort formation, common dates, VaR scores and exceptions |
| `treasury_paired_scores.csv`, `treasury_decisions.csv` | Paired score intervals and model selection at the forecast origin |
| `treasury_attribution.csv`, `treasury_residuals.csv`, `treasury_clean_marks.csv` | Portfolio MAEs, signed daily attribution and security-level price errors |
| `forecasts.csv`, `backtest_summary.csv`, `run.json` | Constant-tenor VaR and ES, coverage diagnostics and input identities |
| `factor_risk.csv`, `pnl_attribution.csv`, `stress.csv` | Constant-tenor variance contributions, realized attribution and stress P&L |
| `credit_daily_errors.csv`, `credit_summary.csv`, `credit_coverage.csv` | Daily held-out MAE, paired effects and corporate panel coverage |

## References

- Robert Litterman and José Scheinkman (1991), [Common Factors Affecting Bond Returns](https://math.nyu.edu/inmemoriam/avellaneda/Litterman1991.pdf).
- Paul H. Kupiec (1995), [Techniques for Verifying the Accuracy of Risk Measurement Models](https://fedinprint.org/item/fedgfe/34596/original).
- Peter F. Christoffersen (1998), [Evaluating Interval Forecasts](https://users.ssc.wisc.edu/~behansen/718/Christoffersen1998.pdf).
- Refet S. Gürkaynak, Brian Sack and Jonathan H. Wright (2007), [The U.S. Treasury Yield Curve: 1961 to the Present](https://www.federalreserve.gov/data/nominal-yield-curve.htm).
- U.S. Treasury Fiscal Data, [Treasury Securities Auction Data](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/treasury-securities-auctions-data).
- Open Source Bond Asset Pricing, [Corporate bond data and methodology](https://openbondassetpricing.com/data/).

## Author

Kartik Vij
