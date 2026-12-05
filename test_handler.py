import pytest
from handler import execute_action, handle_webhook

@pytest.fixture
def base_payload():
    return {
        "sku_id": "BR-KIT-9982-X",
        "cogs_brl": 45.5,
        "sale_price": 100.0,
        "min_margin_threshold_pct": 0.12,
        "fss_enabled": True,
        "fixed_tax_per_item": 3.0,
        "current_ad_spend_allocation": 12.4
    }

def test_sync_realtime_ad_spend_logic(base_payload):
    """Test sync action with and without tenant context."""
    ctx_with_token = {"access_token": "shopee_test_token_123"}
    ctx_empty = {}
    
    res_auth = execute_action("sync_realtime_ad_spend", base_payload, ctx_with_token)
    res_no_auth = execute_action("sync_realtime_ad_spend", base_payload, ctx_empty)
    
    assert res_auth["status"] == "synced"
    assert res_no_auth["status"] == "offline_mode"
    assert "timestamp" in res_auth

def test_margin_calculation_and_pause_logic(base_payload):
    """Test margin calculation accuracy and auto-pause decisioning."""
    # Calculation: 100 - 45.5 (cogs) - 14 (comm) - 6 (fss) - 3 (tax) - 12.4 (ads) = 19.1
    # Margin: 19.1 / 100 = 0.191
    res = execute_action("calculate_net_margin_per_sku", base_payload, {})
    assert res["net_profit"] == 19.10
    assert res["margin_pct"] == 0.1910
    assert res["is_profitable"] is True
    
    # Test auto-pause for unprofitable
    unprofitable_payload = base_payload.copy()
    unprofitable_payload["current_ad_spend_allocation"] = 50.0
    res_pause = execute_action("auto_pause_unprofitable_campaigns", unprofitable_payload, {})
    
    assert res_pause["action"] == "PAUSE"
    assert res_pause["metrics"]["is_profitable"] is False

def test_handle_webhook_integration(base_payload):
    """Test webhook event classification and processing."""
    ctx = {"access_token": "valid"}
    
    # Valid event
    res = handle_webhook("order.paid", base_payload, ctx)
    assert res["handled"] is True
    assert res["event_type"] == "order.paid"
    assert "processed_at" in res
    assert "result" in res
    
    # Invalid event
    res_invalid = handle_webhook("order.cancelled", base_payload, ctx)
    assert res_invalid["handled"] is False
    assert "error" in res_invalid

def test_boundary_and_zero_resilience():
    """Test edge cases: zero price, zero cogs, and negative inputs."""
    payload = {
        "cogs_brl": 0.0,
        "sale_price": 0.0,
        "current_ad_spend_allocation": 0.0,
        "fss_enabled": False,
        "fixed_tax_per_item": 0.0
    }
    
    # Should handle zero division gracefully
    res = execute_action("calculate_net_margin_per_sku", payload, {})
    assert res["margin_pct"] == 0.0
    assert res["is_profitable"] is False
    
    # Test unknown action
    res_unknown = execute_action("invalid_action", {}, {})
    assert "error" in res_unknown
    assert res_unknown["action"] == "invalid_action"

def test_precision_rounding():
    """Verify financial rounding compliance (Banker's rounding)."""
    payload = {
        "cogs_brl": 10.125,
        "sale_price": 20.555,
        "current_ad_spend_allocation": 0.0,
        "fss_enabled": True,
        "fixed_tax_per_item": 3.0
    }
    res = execute_action("calculate_net_margin_per_sku", payload, {})
    # Commission: 20.56 * 0.14 = 2.8784 -> 2.88
    # FSS: 20.56 * 0.06 = 1.2336 -> 1.23
    assert res["breakdown"]["commission"] == 2.88
    assert res["breakdown"]["fss"] == 1.23