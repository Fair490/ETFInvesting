"""Tests for the audit fields exported with each closed trade."""

from backend.backtest import Trade, _calculate_risk_to_reward


def test_trade_audit_fields_and_risk_to_reward_uses_initial_stop_as_one_r():
    assert Trade.__annotations__["initial_stop"] is float
    assert Trade.__annotations__["risk_to_reward"] is float
    assert _calculate_risk_to_reward(entry_price=100.0, exit_price=125.0, initial_stop=90.0) == 2.5
    assert _calculate_risk_to_reward(entry_price=100.0, exit_price=95.0, initial_stop=90.0) == -0.5
    assert _calculate_risk_to_reward(entry_price=100.0, exit_price=100.0, initial_stop=100.0) == 0.0
