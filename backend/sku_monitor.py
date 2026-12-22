from typing import List, Dict, Any
from psr_engine import evaluate_psr, PsrEvaluationRequest, BomInput

BORDERLINE_BUFFER_PCT = 5.0

def evaluate_sku_snapshot(
    final_hs_code: str,
    direction: str,
    annual_shipment_val_inr: float,
    ex_works_price_inr: float,
    inputs: List[Dict[str, Any]],
    psr_rule: Dict[str, Any],
    mfn_duty_rate: float,
    fta_duty_rate: float,
    previous_status: str = None,
    sku_code: str = "",
    change_reason: str = "Initial Baseline"
) -> Dict[str, Any]:
    bom_objects = [
        BomInput(
            name=str(item.get("line_sku") or item.get("name") or item.get("description") or "Input Material"),
            hs_code=str(item.get("hs_code", "0000")).strip().ljust(4, "0"),
            origin_country=str(item.get("origin") or item.get("origin_country") or "IN").strip().upper(),
            cost_inr=float(item.get("cost_inr", 0.0)),
        )
        for item in inputs
        if float(item.get("cost_inr", 0.0)) > 0
    ]

    clean_final_hs = final_hs_code.strip().ljust(6, "0")
    req = PsrEvaluationRequest(
        direction=direction,
        final_hs_code=clean_final_hs,
        ex_works_price_inr=float(ex_works_price_inr),
        annual_shipment_val_inr=float(annual_shipment_val_inr),
        bom_inputs=bom_objects,
    )

    rule_type = psr_rule.get("rule_type", "CTH")
    raw_cap = psr_rule.get("max_non_originating_pct")
    max_cap_opt = float(raw_cap) if raw_cap is not None else None
    max_cap_display = max_cap_opt if max_cap_opt is not None else 100.0
    exceptions = psr_rule.get("exception_hs_codes") or []

    res = evaluate_psr(
        req=req,
        rule_type=rule_type,
        max_non_originating_pct=max_cap_opt,
        exception_hs_codes=exceptions,
    )

    status = res.status.upper()
    non_orig_pct = float(res.non_originating_pct)
    headroom_pct = round(max_cap_display - non_orig_pct, 2)

    duty_spread = max(0.0, (float(mfn_duty_rate or 0.0) - float(fta_duty_rate or 0.0)) / 100.0)
    duty_at_risk = round(float(annual_shipment_val_inr) * duty_spread, 2)

    effective_status = status
    if status == "PASS" and max_cap_opt is not None and 0 <= headroom_pct <= BORDERLINE_BUFFER_PCT:
        effective_status = "BORDERLINE"

    alert = None
    if previous_status:
        if previous_status in ("PASS", "BORDERLINE") and effective_status == "FAIL":
            alert = {
                "severity": "CRITICAL",
                "previous_status": previous_status,
                "new_status": "FAIL",
                "duty_at_risk_inr": duty_at_risk,
                "alert_summary": (
                    f"ORIGIN BREACH on {sku_code}: Status dropped {previous_status} -> FAIL "
                    f"after '{change_reason}'. Non-originating share is {non_orig_pct:.1f}% vs "
                    f"{max_cap_display:.1f}% cap. Rs {duty_at_risk:,.0f} annual duty savings at risk."
                )
            }
        elif previous_status == "PASS" and effective_status == "BORDERLINE":
            alert = {
                "severity": "WARNING",
                "previous_status": previous_status,
                "new_status": "BORDERLINE",
                "duty_at_risk_inr": duty_at_risk,
                "alert_summary": (
                    f"MARGIN EROSION on {sku_code}: Headroom narrowed to {headroom_pct:.1f}% "
                    f"below {max_cap_display:.1f}% cap after '{change_reason}'."
                )
            }
        elif previous_status == "FAIL" and effective_status in ("PASS", "BORDERLINE"):
            alert = {
                "severity": "INFO",
                "previous_status": previous_status,
                "new_status": effective_status,
                "duty_at_risk_inr": 0.0,
                "alert_summary": (
                    f"ORIGIN RESTORED on {sku_code}: Status improved FAIL -> {effective_status} "
                    f"after '{change_reason}'. Eligible for 0% FTA Statement on Origin."
                )
            }

    return {
        "psr_result": res.model_dump() if hasattr(res, "model_dump") else res.dict(),
        "status": effective_status,
        "non_orig_pct": non_orig_pct,
        "max_cap": max_cap_display,
        "headroom_pct": headroom_pct,
        "duty_at_risk_inr": duty_at_risk if effective_status == "FAIL" else 0.0,
        "alert": alert
    }
