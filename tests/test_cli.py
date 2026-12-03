import json
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from fifr.market import TREASURY_RATES


def test_cli_accepts_an_offline_treasury_csv(tmp_path):
    dates = pd.bdate_range("2024-06-03", periods=40)
    rng = np.random.default_rng(6)
    quotes = pd.DataFrame(4.0 + rng.normal(0, 0.02, (len(dates), 9)).cumsum(axis=0), columns=TREASURY_RATES)
    quotes["Date"] = dates.strftime("%m/%d/%Y")
    data_path = tmp_path / "treasury.csv"
    output = tmp_path / "results"
    quotes.to_csv(data_path, index=False)
    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "run_pipeline.py"),
        "--start",
        "2024-06-01",
        "--end",
        "2024-07-31",
        "--treasury-csv",
        str(data_path),
        "--window",
        "20",
        "--output",
        str(output),
    ]
    subprocess.run(
        command,
        cwd=tmp_path,
        check=True,
        capture_output=True,
        env={**os.environ, "MPLCONFIGDIR": str(tmp_path)},
    )
    report = json.loads((output / "run.json").read_text())
    assert report["usable_moves"] == 39
    assert (output / "duration_matched_curve_risk.png").stat().st_size > 1000
    summary = pd.read_csv(output / "backtest_summary.csv")
    assert set(summary["forecasts"]) == {19}
