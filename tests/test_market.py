from datetime import date

import numpy as np
import pandas as pd
import pytest

from fifr.market import TREASURY_RATES, load_history


def write_treasury(path):
    quotes = pd.DataFrame(
        [[4.0] * 9, [np.nan] * 9, [4.1] * 9, [4.2] * 8 + [np.nan], [4.3] * 9, [4.4] * 9],
        columns=TREASURY_RATES,
    )
    quotes["Date"] = ["01/02/2024", "01/03/2024", "01/04/2024", "01/05/2024", "01/08/2024", "01/09/2024"]
    quotes.iloc[::-1].to_csv(path, index=False)


def test_units_and_partial_quote_day_handling(tmp_path):
    rates = tmp_path / "rates.csv"
    write_treasury(rates)
    history = load_history(date(2024, 1, 2), date(2024, 1, 9), tmp_path, treasury_csv=rates)
    assert history.quotes.index.is_monotonic_increasing
    assert history.unpublished_treasury_rows == 1
    assert history.quotes.iloc[0]["6m"] == 400
    assert pd.isna(history.quotes.loc["2024-01-05", "30y"])
    assert history.changes().index.to_list() == pd.to_datetime(["2024-01-04", "2024-01-09"]).to_list()
    np.testing.assert_allclose(history.changes(), 10.0, rtol=0, atol=1e-10)
    assert len(history.sources[0].sha256) == 64


def test_credit_alignment_uses_treasury_dates_and_keeps_missing_values(tmp_path):
    rates = tmp_path / "rates.csv"
    write_treasury(rates)
    credit = tmp_path / "credit.csv"
    credit.write_text(
        "observation_date,BAMLC0A4CBBB\n2024-01-02,1.75\n2024-01-04,1.8\n2024-01-06,2.01\n2024-01-09,1.85\n",
        encoding="utf-8",
    )
    history = load_history(date(2024, 1, 2), date(2024, 1, 9), tmp_path, ("BBB",), rates, credit)
    assert history.quotes.loc["2024-01-02", "BBB"] == 175
    assert pd.isna(history.quotes.loc["2024-01-08", "BBB"])
    assert history.changes().index.to_list() == [pd.Timestamp("2024-01-04")]
    with pytest.raises(ValueError, match="--credit-csv"):
        load_history(date(2024, 1, 2), date(2024, 1, 9), tmp_path, ("BBB",), rates)


def test_bad_schema_is_reported(tmp_path):
    rates = tmp_path / "rates.csv"
    rates.write_text("Date,10 Yr\n01/02/2024,4\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Missing market data columns"):
        load_history(date(2024, 1, 2), date(2024, 1, 9), tmp_path, treasury_csv=rates)
