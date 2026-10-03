"""
Integration tests for scanner.py
"""


from backend.scanner import run_scanner


def test_run_scanner(tmp_path):
    res = run_scanner(
        config_path="config/strategy_v1.yaml",
        holdings_path=None,
        output_dir=str(tmp_path)
    )

    assert "ranked_df" in res
    assert "buy_candidates" in res
    assert "sell_orders" in res
    assert "regime_ok" in res

    ranked_df = res["ranked_df"]
    assert len(ranked_df) == 35  # 33 existing ETFs plus the two new international ETFs.
    assert {"MASPTOP50.NS", "MAFANG.NS"}.issubset(set(ranked_df["ticker"]))
    assert {"regime_symbol", "regime_ok", "regime_status"}.issubset(ranked_df.columns)
    gold_row = ranked_df.loc[ranked_df["ticker"] == "GOLDBEES.NS"].iloc[0]
    assert gold_row["regime_status"] == "EXEMPT"
    assert bool(gold_row["regime_ok"]) is True

    # Check generated files
    csvs = list(tmp_path.glob("scan_*.csv"))
    mds = list(tmp_path.glob("scan_*.md"))
    assert len(csvs) == 1
    assert len(mds) == 1
