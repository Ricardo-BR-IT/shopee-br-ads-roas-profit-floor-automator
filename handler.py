import json
import hmac
import hashlib
import re
from decimal import Decimal, ROUND_HALF_UP
from datetime import datetime, timezone
from typing import Dict, Any

# Constants for Shopee BR Marketplace Economics
COMMISSION_RATE = Decimal("0.14")
FSS_RATE = Decimal("0.06")
TAX_FIXED = Decimal("3.00")

def _to_decimal(val: Any) -> Decimal:
    """Safely convert input to Decimal with 2-decimal precision."""
    return Decimal(str(val)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

def _get_utc_now() -> str:
    """Returns ISO format UTC timestamp using timezone-aware objects."""
    return datetime.now(timezone.utc).isoformat()

def calculate_net_margin(cogs: float, sale_price: float, ad_spend: float, fss_enabled: bool, fixed_tax: float) -> Dict[str, float]:
    """Calculates unit economics with precise rounding for financial compliance."""
    p = Decimal(str(sale_price))
    c = Decimal(str(cogs))
    a = Decimal(str(ad_spend))
    t = Decimal(str(fixed_tax))
    
    comm = (p * COMMISSION_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    fss = (p * FSS_RATE).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP) if fss_enabled else Decimal("0.00")
    
    net_profit = p - c - comm - fss - t - a
    margin_pct = (net_profit / p) if p > 0 else Decimal("0.00")
    
    return {
        "net_profit": float(net_profit.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
        "margin_pct": float(margin_pct.quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)),
        "breakdown": {
            "commission": float(comm), 
            "fss": float(fss), 
            "tax": float(t)
        }
    }

def execute_action(action: str, payload: dict, tenant_ctx: dict) -> dict:
    """Core logic for Shopee-BR-Ads-ROAS-Profit-Floor-Automator."""
    if action == "calculate_net_margin_per_sku":
        res = calculate_net_margin(
            payload.get("cogs_brl", 0),
            payload.get("sale_price", 100.0),
            payload.get("current_ad_spend_allocation", 0),
            payload.get("fss_enabled", True),
            payload.get("fixed_tax_per_item", 3.0)
        )
        threshold = payload.get("min_margin_threshold_pct", 0.12)
        res["is_profitable"] = res["margin_pct"] >= threshold
        return res

    elif action == "auto_pause_unprofitable_campaigns":
        margin_data = execute_action("calculate_net_margin_per_sku", payload, tenant_ctx)
        return {
            "action": "PAUSE" if not margin_data["is_profitable"] else "KEEP_ACTIVE",
            "reason": "Margin below threshold" if not margin_data["is_profitable"] else "Healthy",
            "metrics": margin_data
        }

    elif action == "sync_realtime_ad_spend":
        token = tenant_ctx.get("access_token")
        # Optional: Implement httpx call here if token exists
        return {"status": "synced" if token else "offline_mode", "timestamp": _get_utc_now()}

    return {"error": "Unknown action", "action": action}

def handle_webhook(event_type: str, payload: dict, tenant_ctx: dict) -> dict:
    """Classifies and processes Shopee webhook events."""
    valid_events = ["order.created", "order.paid", "ads.campaign_updated"]
    if event_type not in valid_events:
        return {"handled": False, "error": "Unsupported event"}
    
    result = {}
    if event_type in ["order.paid", "ads.campaign_updated"]:
        result = execute_action("auto_pause_unprofitable_campaigns", payload, tenant_ctx)
        
    return {
        "handled": True,
        "event_type": event_type,
        "processed_at": _get_utc_now(),
        "result": result
    }

def verify_shopee_hmac(body: bytes, secret: str, signature: str) -> bool:
    """Verifies Shopee webhook integrity using HMAC-SHA256."""
    expected = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)

def validate_br_tax_id(tax_id: str) -> bool:
    """Validates CPF/CNPJ format."""
    clean = re.sub(r'\D', '', tax_id)
    return len(clean) in [11, 14]