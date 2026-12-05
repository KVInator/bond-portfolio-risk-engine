# Bond Portfolio Risk Engine

This Python study prices USD fixed-rate bonds, measures where portfolios are
exposed along the Treasury curve, and tests one-session loss forecasts against
published Treasury marks. A smaller corporate bond study examines whether
industry and maturity help explain daily spread returns on held-out issuers.

[Research notebook](notebooks/bond_portfolio_risk.ipynb) ·
[Validation design and full results](docs/validation_design.md) ·
[Valuation methods and data sources](docs/reproducibility.md)

## Same parallel DV01, different losses

A 5Y bullet and a 2Y/10Y barbell each start with USD 100 million of PV and
USD 44,555/bp of parallel DV01. In the par-coupon example, a 75 bp selloff at
5Y costs the bullet USD 3.31 million and leaves the barbell at par. A bear
steepener reverses the ordering, with losses of USD 0.83 million and
USD 1.65 million, respectively.

![Key-rate DV01 and scenario P&L for the matched bullet and barbell](docs/figures/duration_matched_curve_risk.png)

## What held up in the data

The Treasury study uses 400,390 historical marks on 530 CUSIPs and 80,841
additional 2022 marks on 378 CUSIPs. Portfolios are formed on six dates and
matched on opening PV and parallel DV01. The later-period comparison uses
247 common forecast dates per book and published-mark P&L.

| Question | Finding |
| --- | --- |
| Do curve-aware methods improve 97.5% VaR? | In 2022, full historical repricing reduced mean quantile loss by **22.3–30.8%** relative to parallel normal. Key-rate EWMA scored lowest across all three books. |
| How well was the tail calibrated? | Full historical repricing recorded **16–17 exceptions per book**, versus **29–35** for parallel normal and approximately **6.2** expected at the nominal level. |
| Does the choice of discount curve matter? | The Federal Reserve Svensson curve lowered published-mark P&L error on two books and raised it on the 2Y/10Y barbell. The attribution separates curve effects from the remaining price basis. |
| Does more granular credit calibration help? | Across 406,953 held-out adjacent pairs on 250 dates in 2024, industry and maturity reduced relative-spread model error by **0.84 bp**. The market-only absolute-spread model had the lowest error across all four variants. |

![Treasury VaR exception counts and paired quantile-loss differences](docs/figures/treasury_forecast_validation.png)

The Treasury forecasts use only information available at the forecast date.
The corporate comparison measures same-session explanatory power on unseen
issuers using a duration-based spread-return proxy. The
[validation protocol](docs/validation_design.md) details the samples,
benchmark definitions, paired uncertainty estimates and scope of the results.

## Pricing and risk model

The engine bootstraps discount factors from interpolated Treasury par yields,
values dated coupon and principal cash flows, and subtracts actual-over-actual
accrued interest to recover clean prices. For a vector of market quotes $q$ in
basis points and a one-basis-point bump $b$, the signed sensitivity at quote
$i$ is

$$
d_i=\frac{V(q-be_i)-V(q+be_i)}{2b}.
$$

Here $e_i$ selects a Treasury tenor or a credit spread. A positive $d_i$
measures the dollar loss per basis point of widening at that coordinate.
For normal risk forecasts with quote-change covariance $\Sigma$,
the portfolio loss variance is $d^\top\Sigma d$. The implementation compares
parallel, three-PC and full key-rate exposures, including EWMA and diagonal
shrinkage. Historical simulation reprices each trailing market shock against
the current portfolio. The
[methods and reference experiments](docs/reproducibility.md#curve-construction-and-pricing)
give the bootstrap, P&L attribution, VaR and ES estimators, and backtest
likelihoods.

## Reproduce the study

From the repository root on macOS or Linux, use Python 3.11 or newer.

~~~sh
python3 -m venv scratch/venv
scratch/venv/bin/python -m pip install -r requirements.txt
scratch/venv/bin/python -B -m bond_risk.validation
scratch/venv/bin/python -B -m bond_risk.validation_charts \
  --treasury-results scratch/runs/validation --out scratch/runs/figures
~~~

After dependency installation, the commands use bundled inputs and write under
`scratch/runs/`. The figure command reads the retained corporate aggregates.
The [validation protocol](docs/validation_design.md#reproduce) gives the
commands to rebuild those aggregates from the pinned source. On Windows, use
`scratch\venv\Scripts\python.exe` for the virtual environment interpreter.

## Interactive research notebook

The [executed notebook](notebooks/bond_portfolio_risk.ipynb) shows the data,
cash-flow PVs, curve exposures, benchmark P&L, forecast comparisons and
corporate spread results in the order they are calculated. Launch it from
the repository root.

~~~sh
scratch/venv/bin/python -m pip install jupyterlab
PYTHONPATH="$PWD" PYTHONDONTWRITEBYTECODE=1 scratch/venv/bin/python -m jupyterlab notebooks/bond_portfolio_risk.ipynb
~~~

For VS Code, install and register the project kernel once from the repository
root. Select **Python (Bond Portfolio Risk)** in the notebook and run all cells.

~~~sh
scratch/venv/bin/python -m pip install ipykernel
scratch/venv/bin/python -m ipykernel install --user --name bond-portfolio-risk \
  --display-name "Python (Bond Portfolio Risk)" --env PYTHONPATH "$PWD"
~~~

## Repository layout

| Path | Contents |
| --- | --- |
| [`bond_risk/`](bond_risk/) | Curve and bond pricing, risk forecasts, reconciliation and validation |
| [`data/`](data/) | Retained Treasury marks, terms and curves, with corporate validation aggregates |
| [`docs/`](docs/) | Data provenance, methodology, full results and figures |
| [`examples/`](examples/) | Portfolio inputs for the [constant-tenor reference CLI](docs/reproducibility.md#reproduce-the-rate-study) |
| [`notebooks/`](notebooks/) | Executed research notebook |
| [`tests/`](tests/) | Validation checks for data hashes, forecast dates, issuer partitions and P&L reconciliation |

~~~sh
scratch/venv/bin/python -m pip install pytest
scratch/venv/bin/python -B -m pytest tests -o cache_dir=scratch/cache/pytest
~~~

## Author

Kartik Vij
