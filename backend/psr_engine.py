from typing import List, Optional
from pydantic import BaseModel, Field


class BomInput(BaseModel):
    name: str
    hs_code: str = Field(..., min_length=4, max_length=10)
    origin_country: str  # e.g., "IN", "EU", "CN", "VN"
    cost_inr: float = Field(..., gt=0)


class PsrEvaluationRequest(BaseModel):
    direction: str  # "IN_TO_EU" or "EU_TO_IN"
    final_hs_code: str = Field(..., min_length=6, max_length=10)
    ex_works_price_inr: float = Field(..., gt=0)
    annual_shipment_val_inr: float = Field(..., gt=0)
    bom_inputs: List[BomInput] = []


class PsrEvaluationResult(BaseModel):
    status: str  # "PASS", "FAIL", "BORDERLINE"
    non_originating_pct: float
    max_allowed_non_originating_pct: Optional[float]
    tariff_shift_passed: bool
    cumulation_applied_inr: float
    failed_inputs: List[str]
    summary_reasons: List[str]
    recommendation_pitch: str


def evaluate_psr(
    req: PsrEvaluationRequest,
    rule_type: str,
    max_non_originating_pct: Optional[float],
    exception_hs_codes: List[str],
    de_minimis_pct: float = 10.0,
) -> PsrEvaluationResult:
    final_hs6 = req.final_hs_code[:6]
    final_hs4 = req.final_hs_code[:4]

    non_originating_cost = 0.0
    cumulation_saved = 0.0
    tariff_shift_failures: List[str] = []
    reasons: List[str] = []

    for item in req.bom_inputs:
        country = item.origin_country.strip().upper()
        # Bilateral cumulation: EU inputs count as originating for India, and vice versa
        if country in ("IN", "INDIA", "EU"):
            if (req.direction == "IN_TO_EU" and country == "EU") or (
                req.direction == "EU_TO_IN" and country in ("IN", "INDIA")
            ):
                cumulation_saved += item.cost_inr
            continue

        non_originating_cost += item.cost_inr
        item_hs4 = item.hs_code[:4]
        item_hs6 = item.hs_code[:6]

        # Check explicit exceptions
        for exc in exception_hs_codes:
            if item.hs_code.startswith(exc):
                tariff_shift_failures.append(
                    f"{item.name} (HS {item.hs_code}, origin {country}) is barred under exception prefix {exc}."
                )

        # Check CTH (Change in Tariff Heading - 4 digits)
        if rule_type in ("CTH", "COMPOUND_OR", "COMPOUND_AND") and item_hs4 == final_hs4:
            tariff_shift_failures.append(
                f"{item.name} (HS {item.hs_code}) shares 4-digit heading {final_hs4} with final product."
            )

        # Check CTSH (Change in Tariff Subheading - 6 digits)
        if rule_type == "CTSH" and item_hs6 == final_hs6:
            tariff_shift_failures.append(
                f"{item.name} (HS {item.hs_code}) shares 6-digit subheading {final_hs6} with final product."
            )

    nom_pct = round((non_originating_cost / req.ex_works_price_inr) * 100, 2)
    tariff_shift_passed = len(tariff_shift_failures) == 0

    # Apply general de minimis tolerance (10% of Ex-Works price) if tariff shift failed
    if not tariff_shift_passed and nom_pct <= de_minimis_pct:
        tariff_shift_passed = True
        reasons.append(
            f"De minimis tolerance applied: non-originating inputs ({nom_pct}%) are within the {de_minimis_pct}% threshold."
        )

    value_rule_passed = True
    if max_non_originating_pct is not None:
        value_rule_passed = nom_pct <= float(max_non_originating_pct)

    # Evaluate combined rule logic
    if rule_type == "WHOLLY_OBTAINED":
        passed = non_originating_cost == 0
        if not passed:
            reasons.append("Rule requires 100% wholly obtained materials in India/EU.")
    elif rule_type in ("CTH", "CTSH"):
        passed = tariff_shift_passed
    elif rule_type == "MAX_NOM":
        passed = value_rule_passed
    elif rule_type == "COMPOUND_OR":
        passed = tariff_shift_passed or value_rule_passed
    elif rule_type == "COMPOUND_AND":
        passed = tariff_shift_passed and value_rule_passed
    else:
        passed = value_rule_passed

    if cumulation_saved > 0:
        reasons.append(
            f"Bilateral cumulation credited INR {cumulation_saved:,.2f} of partner-origin inputs as local."
        )

    if passed:
        status = "PASS"
        reasons.append(
            f"Eligible for Statement on Origin self-certification (Non-originating content: {nom_pct}%)."
        )
        pitch = (
            "Your product qualifies for 0% preferential duty! Book a Statement on Origin & EU Customs Audit "
            "to lock in your audit trail before EU customs verification."
        )
    else:
        gap = (
            round(nom_pct - float(max_non_originating_pct), 2)
            if max_non_originating_pct is not None
            else 0.0
        )
        status = "BORDERLINE" if (0 < gap <= 7.5) else "FAIL"
        reasons.extend(tariff_shift_failures)
        if max_non_originating_pct is not None and not value_rule_passed:
            reasons.append(
                f"Non-originating value ({nom_pct}%) exceeds maximum allowed limit ({max_non_originating_pct}%)."
            )
        pitch = (
            f"You are missing zero-duty eligibility by {gap}% non-originating value. "
            "Schedule a 15-minute Bill-of-Materials restructuring call to switch key inputs to Indian or EU suppliers."
        )

    return PsrEvaluationResult(
        status=status,
        non_originating_pct=nom_pct,
        max_allowed_non_originating_pct=float(max_non_originating_pct)
        if max_non_originating_pct is not None
        else None,
        tariff_shift_passed=tariff_shift_passed,
        cumulation_applied_inr=round(cumulation_saved, 2),
        failed_inputs=tariff_shift_failures,
        summary_reasons=reasons,
        recommendation_pitch=pitch,
    )
