# Treasury and corporate credit validation design

The fixed Treasury study on the bundled 2010–2016 panel supplies the historical
reference. The later-period comparison applies the same six risk models to
FedInvest marks from 2022. Treasury forecasts use only curve moves through
each opening date. The source is a historical vintage and the windows are
later-period historical comparisons, with no claim of prospective validation.

| Role | Cohort formation | End |
| --- | --- | --- |
| Historical reference | First complete Treasury session in January, 2012–2015 | Last Treasury session in June of each year |
| Later-period evaluation | First complete Treasury session in January and July, 2022 | Last Treasury session of the corresponding half-year |

Each cohort chooses the closest observed at-formation securities to 2Y, 3Y,
5Y, 7Y and 10Y, within six months. It holds the bullet, wide barbell and
narrow barbell fixed over the interval, each with the same opening model PV
and parallel DV01. A session is eligible for scoring when the selected bonds
have adjacent published marks and the curve and 250-move forecast window
are available. Coverage is reported against the curve calendar.

The primary metric is 97.5% VaR quantile loss. The report also shows
exceptions, their nominal expectation, and P&L attribution errors. Paired
intervals for model score differences resample blocks of 10 sessions within
each cohort, with all portfolios on a date kept together. Intervals measure
time-sampling variation within the evaluated cohorts. The six model
specifications, cohort windows and exposure-rule thresholds are fixed before
reviewing later-period scores.

An exposure-based rule uses full historical repricing when the opening
full-key-rate forecast volatility is at least 10% above the parallel-model
volatility. It uses parallel normal otherwise. This threshold is a fixed
materiality choice. The evaluation reports gains or losses against both
constituents. The opening variance share omitted by three PCA factors is
reported as a separate diagnostic.

The Gürkaynak–Sack–Wright curve is a challenger for dated mark and P&L
attribution on common dates. It uses the same bond cash flows and the Federal
Reserve's fitted Svensson zero curve. Both curves are compared to the same
FedInvest marks.

The corporate study compares pooled spread changes with a market,
industry and maturity model on recent TRACE-derived observations from
Open Source Bond Asset Pricing. It forms a fixed issuer split using the first
six CUSIP characters and a SHA-256 bucket, and estimates each day's factors
from the fit issuers only. The held-out issuers and 2024 headline dates are
scored on matched rows. The target is a duration-scaled spread return
approximation using consecutive observations. The comparison measures
same-session cross-sectional explanation from other issuers' marks.

## Datasets and eligibility

The contemporary Treasury snapshot contains 80,841 FedInvest marks over 249
sessions on 378 CUSIPs. The 2020–2022 Treasury par-curve file supplies
forecast warm-up. The historical and later cohorts retain every planned
adjacent interval, including 495 historical dates and 247 later dates
across cohort windows. Each date contributes three portfolio observations.
The curves and bond marks are publication-date aligned. Intraday pricing
cutoffs and executable bid/offer observations remain unavailable.

The Fed challenger uses the Board staff's Svensson parameter file. It
discounts using continuously compounded zero rates evaluated at each dated
cash flow. The two pricers share cash-flow amounts, accrual and dates. The
Treasury panel manifests record file hashes and original public endpoints.
[Fed nominal yield curve](https://www.federalreserve.gov/data/nominal-yield-curve.htm)

The corporate sample uses the pinned 2026 daily OSBAP release, July 2023
through December 2024, with enhanced and 144A TRACE data. The documented
spread subtracts a maturity-matched Treasury yield from the bond yield.
It is used as a spread proxy. Filters require a nine-character CUSIP,
an industry code from 1 to 12, at least two trades per observation,
maturity from 0.5 to 30 years, modified duration from 0.25 to 25 years,
and a spread between 5 and 1,500 bp at both session endpoints. Effect
categories use the opening industry and maturity. The latter has three
buckets with boundaries at 3 and 7 years. A session enters the analysis
with at least 60 fit pairs and 15 holdout pairs.

The fixed hash assignment places about one quarter of issuer prefixes
on the holdout side. A prefix is the grouping key, which can differ from
a legal parent entity. For the market-only model, use an equal-weight
cross-sectional mean of the fit sample's spread moves. For the augmented
model, add industry and maturity effects with an unpenalized intercept
and a ridge penalty of 25 on each effect. For relative shocks, estimate
changes as a fraction of the prior spread and multiply by each held-out
bond's own prior spread before comparing. Both variants convert changes
to an approximate spread return by multiplying by negative lagged
modified duration. The 2024 comparisons average daily held-out MAEs
with each date given equal weight. The same-day fits are descriptive
credit attribution, using contemporaneous marks from fit issuers. Quote
timing, contractual repricing, ratings, and executable return data are
outside this target. [OSBAP data and attribution](https://openbondassetpricing.com/data/) ·
[Stage 1 dictionary](https://github.com/Alexander-M-Dickerson/trace-data-pipeline/blob/main/stage1/DATA_DICTIONARY.md)

## Results

### Treasury forecast scores

| Book | 2022 parallel quantile loss | Full historical quantile loss | Full historical reduction | Parallel to historical exceptions |
| --- | ---: | ---: | ---: | ---: |
| 5Y bullet | $41,033 | $28,393 | 30.8% | 35 to 16 |
| 3Y/7Y barbell | $37,345 | $27,115 | 27.4% | 32 to 17 |
| 2Y/10Y barbell | $31,413 | $24,402 | 22.3% | 29 to 16 |

The paired 95% block intervals for these differences exclude zero in this
sample. Nominal coverage implies 6.175 expected exceptions per book. Even
the improved counts are above that expectation. EWMA has the lowest mean
quantile loss among the seven reported rows for each book in 2022. The
exposure rule chose full historical every time in 2022, so it reproduced
that method's results exactly. For the historical bullet, the rule selected
full historical on 89.9% of dates. The evaluated threshold gives little
evidence of useful switching. A fixed 2012–2013 bullet from the original
notebook showed a different model ranking from these re-formed cohorts.

### Pricing and attribution

| 2022 book | Parallel MAE | Three-PC MAE | Key-rate MAE | Full par-curve MAE | Svensson MAE |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5Y bullet | $78,875 | $31,566 | $24,857 | $24,722 | $22,787 |
| 3Y/7Y barbell | $66,949 | $22,765 | $16,433 | $16,476 | $16,181 |
| 2Y/10Y barbell | $49,237 | $20,589 | $19,778 | $19,808 | $27,409 |

Each MAE uses common-date, published-mark P&L as the target. The fitted
curve improved two books and widened the 2Y/10Y book's error. Across the
matched 2022 bond-date marks, clean-price MAE was $0.082 per $100 face under
the par bootstrap and $0.160 under Svensson. Level fit and changes in
pricing basis measure different quantities. The worst parallel VaR misses
are traced in the notebook using the signed decomposition

$$
\Pi_{\rm mark}-\Pi_{\rm parallel}
=(\Pi_{\rm mark}-\Pi_{\rm Svensson})
+(\Pi_{\rm Svensson}-\Pi_{\rm par})
+(\Pi_{\rm par}-\Pi_{\rm KRD})
+(\Pi_{\rm KRD}-\Pi_{\rm parallel}).
$$

![Compare the dated pricing curves and decompose the largest parallel VaR misses](figures/treasury_curve_attribution.png)

### Corporate issuer holdout

| Shock scale | Market-only MAE | Industry and maturity MAE | Paired difference | Date-block 95% interval |
| --- | ---: | ---: | ---: | ---: |
| Absolute | 22.527 bp | 22.566 bp | +0.039 bp | [−0.163, +0.247] bp |
| Relative | 24.792 bp | 23.949 bp | −0.843 bp | [−1.107, −0.632] bp |

The held-out sample covers 406,953 pairs over 250 sessions on 4,231 CUSIPs
and 804 issuer prefixes. Industry and maturity improved the relative
specification. Absolute market-only had the lowest error across all four
models. The additional effects show incremental value conditional on
normalization. Paired date blocks retain dependence among bonds trading on
the same day. Intervals condition on the issuer split, historical vintages,
period and specification.

## Reproduce

From the repository root, install the core requirements. The Treasury
snapshot and curve parameters are included. The following commands regenerate the Treasury tables and all three publication figures.

~~~sh
python -B -m bond_risk.validation
python -B -m bond_risk.validation_charts \
  --treasury-results scratch/runs/validation --out scratch/runs/figures
~~~

The notebook uses the retained corporate daily aggregates by default.
The full corporate run reads only the listed columns and date range from
the pinned source, or a local copy of the Parquet file. The source is about
1.9 GB before projection. Install DuckDB for raw reproduction. For remote
reads, install its `httpfs` extension first.

~~~sh
python -m pip install duckdb
python -c "import duckdb; duckdb.connect().execute('INSTALL httpfs')"
python -B -m bond_risk.credit
~~~

The `--source` option accepts a local Parquet. The output tables preserve
paired daily errors, coverage and the final effects. The committed data
directory includes those aggregates, the exact session calendar, the
pinned source URL, source hash and aggregate hashes.
