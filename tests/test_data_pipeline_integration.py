"""Synthetic-only integration tests for exploratory preparation orchestration."""
import json

import pandas as pd
import pytest

from quantitative_etf import data_pipeline as pipeline
from quantitative_etf.data_loader import normalize_bars


DATES = pd.to_datetime(["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"])


@pytest.fixture
def source_fixture(tmp_path, monkeypatch):
    market = pd.DataFrame({
        "Date": DATES, "Open": [100.0] * 4, "High": [101.0] * 4,
        "Low": [99.0] * 4, "Close": [100.0] * 4,
        "Volume": [1000] * 4, "Adj Close": [100.0] * 4,
    })
    bars = {sym: normalize_bars(market) for sym in pipeline.SYMBOLS}
    bars["MID150BEES.NS"] = bars["MID150BEES.NS"].drop(DATES[1])
    bars[pipeline.CASH]["Adj Close"] = 98.0
    sources = {}
    for name in ("yahoo.zip", "mid.csv", "fund.xls", "nse.csv"):
        path = tmp_path / name
        path.write_bytes(("synthetic:" + name).encode("utf-8"))
        sources[name] = path

    def fake_yahoo(path, symbols):
        assert list(symbols) == pipeline.SYMBOLS
        assert path == sources["yahoo.zip"]
        return bars

    monkeypatch.setattr(pipeline, "read_yahoo", fake_yahoo)
    monkeypatch.setattr(
        pipeline, "read_google", lambda path: normalize_bars(market).loc[[DATES[1]]]
    )
    monkeypatch.setattr(
        pipeline, "read_liquid_rates",
        lambda path, conflict: (pd.Series([0.1, 0.2, 0.3, 0.4], index=DATES), []),
    )
    monkeypatch.setattr(
        pipeline, "read_nse",
        lambda path: {"BANKBEES.NS": bars["BANKBEES.NS"].loc[[DATES[2]]]},
    )

    def prepare(**kwargs):
        return pipeline.prepare(
            sources["yahoo.zip"], sources["mid.csv"], sources["fund.xls"],
            tmp_path / "processed", start="2025-01-02", end="2025-01-07",
            **kwargs,
        )

    return {"bars": bars, "sources": sources, "prepare": prepare,
            "output": tmp_path / "processed", "root": tmp_path}


def test_preparation_recovers_missing_mid_without_certifying(source_fixture):
    f = source_fixture
    report = f["prepare"]()
    assert report["primary_ready"] is False
    assert report["mode"] == "exploratory_audit"
    assert report["sessions"] == 4
    assert report["repairs"] == [
        {"symbol": "MID150BEES.NS", "date": "2025-01-03",
         "source": "Google Finance"}
    ]
    assert report["quality"]["MID150BEES.NS"]["invalid_dates"] == []
    assert "No authoritative exchange calendar supplied" in report["blockers"]
    assert "Fund rate units and pre-open entitlement/credit timing are provisional" in report["blockers"]
    close = pd.read_csv(f["output"] / "close.csv", index_col="Date")
    adjusted = pd.read_csv(f["output"] / "adj_close.csv", index_col="Date")
    distribution = pd.read_csv(
        f["output"] / "liquid_distributions_provisional.csv", index_col="Date"
    )
    assert close.shape == (4, 10)
    assert close.loc["2025-01-03", "MID150BEES.NS"] == 100.0
    assert adjusted["LIQUIDBEES.NS"].equals(close["LIQUIDBEES.NS"])
    assert distribution["Distribution"].sum() == pytest.approx(1.0)
    quality = json.loads((f["output"] / "quality.json").read_text())
    provenance = json.loads((f["output"] / "provenance.json").read_text())
    assert quality["primary_ready"] is False
    assert provenance["schema_version"] == 2
    assert provenance["inputs"]["yahoo"]["sha256"]
    assert provenance["output_sha256"]["close.csv"]
    assert provenance["assumptions"]["alignment"].startswith("first session")


def test_calendar_rejects_unexpected_observed_session(source_fixture):
    f = source_fixture
    calendar = f["root"] / "calendar.csv"
    calendar.write_text(
        "Date,Source\n2025-01-02,synthetic\n2025-01-03,synthetic\n"
        "2025-01-07,synthetic\n2025-02-03,synthetic\n"
    )
    report = f["prepare"](calendar=calendar)
    assert report["sessions"] == 3
    assert report["unexpected_sessions"] == ["2025-01-06"]
    assert "Observed dates outside supplied exchange calendar" in report["blockers"]
    assert "No authoritative exchange calendar supplied" not in report["blockers"]
    assert len(pd.read_csv(f["output"] / "nse_calendar.csv")) == 4


def test_preparation_rejects_undocumented_exclusion_and_preserves_output(source_fixture):
    f = source_fixture
    with pytest.raises(ValueError, match="source/reason"):
        f["prepare"](exclusions={"2025-01-07": "  "})
    assert not f["output"].exists()
    report = f["prepare"](exclusions={"2025-01-07": "official holiday"})
    assert report["excluded_dates"] == {"2025-01-07": "official holiday"}
    marker = f["output"] / "existing.txt"
    marker.write_text("do not overwrite")
    with pytest.raises(FileExistsError, match="empty output directory"):
        f["prepare"]()
    assert marker.read_text() == "do not overwrite"


def test_preparation_flags_split_and_fingerprints_supplements(source_fixture):
    f = source_fixture
    f["bars"]["NIFTYBEES.NS"]["Stock Splits"] = 0.0
    f["bars"]["NIFTYBEES.NS"].loc[DATES[2], "Stock Splits"] = 2.0
    patch = f["root"] / "patch.csv"
    patch.write_text(
        "Symbol,Date,Open,High,Low,Close,Volume\n"
        "NIFTYBEES.NS,2025-01-06,100,101,99,100,1000\n"
    )
    report = f["prepare"](patch=patch, nse_files=[f["sources"]["nse.csv"]])
    assert report["unverified_splits"] == [
        {"symbol": "NIFTYBEES.NS", "date": "2025-01-06",
         "split_ratio": 2.0}
    ]
    assert "Split-normalised Yahoo prices require raw execution-price reconciliation" in report["blockers"]
    provenance = json.loads((f["output"] / "provenance.json").read_text())
    assert provenance["inputs"]["patch"]["name"] == "patch.csv"
    assert provenance["inputs"]["nse_0"]["name"] == "nse.csv"
