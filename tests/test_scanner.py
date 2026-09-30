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
    assert len(ranked_df) == 34  # All 34 ETFs from our universe!

    # Check generated files
    csvs = list(tmp_path.glob("scan_*.csv"))
    mds = list(tmp_path.glob("scan_*.md"))
    assert len(csvs) == 1
    assert len(mds) == 1
