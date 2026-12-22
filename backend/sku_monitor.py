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
    """
    Runs evaluate_psr on an SKU's BoM inputs, calculates headroom below MaxNOM cap,
    and generates a substitution alert if status degraded or entered borderline territory.
    """
    bom_objects = [
        BomInput(
            hs_code=str(item.get("hs_code", "")).strip(),
            origin=str(item.get("origin", "IN")).strip().upper(),
            cost_inr=float(item.get("cost_inr", 0.0)),
            description=str(item.get("line_sku") or item.get("description") or "")
        )
        for item in inputs
    ]

    req = PsrEvaluationRequest(
        final_hs_code=final_hs_code,
        ex_works_price_inr=float(ex_works_price_inr),
        annual_shipment_val_inr=float(annual_shipment_val_inr),
        inputs=bom_objects,
        direction=direction
    )

    rule_type = psr_rule.get("rule_type", "CTH")
    max_cap = float(psr_rule.get("max_non_originating_pct") or 100.0)
    exceptions = psr_rule.get("exception_hs_codes") or []

    raw_result = evaluate_psr(
        psr_req=req,
        rule_type=rule_type,
        max_non_originating_pct=max_cap,
        exception_hs_codes=exceptions
    )

    result = raw_result if isinstance(raw_result, dict) else raw_result.dict()
    status = str(result.get("status") or result.get("eligibility_status") or "FAIL").upper()
    non_orig_pct = float(result.get("non_originating_pct") or result.get("non_orig_pct") or 0.0)
    headroom_pct = round(max_cap - non_orig_pct, 2)

    duty_spread = max(0.0, (float(mfn_duty_rate or 0.0) - float(fta_duty_rate or 0.0)) / 100.0)
    duty_at_risk = round(float(annual_shipment_val_inr) * duty_spread, 2)

    effective_status = status
    if status == "PASS" and max_cap < 100.0 and 0 <= headroom_pct <= BORDERLINE_BUFFER_PCT:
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
                    f"{max_cap:.1f}% cap. Rs {duty_at_risk:,.0f} annual duty savings at risk."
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
                    f"below {max_cap:.1f}% cap after '{change_reason}'."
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
        "psr_result": result,
        "status": effective_status,
        "non_orig_pct": non_orig_pct,
        "max_cap": max_cap,
        "headroom_pct": headroom_pct,
        "duty_at_risk_inr": duty_at_risk if effective_status == "FAIL" else 0.0,
        "alert": alert
    }
