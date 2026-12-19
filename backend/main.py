import re
import os
import json
from typing import List, Optional
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response
from pydantic import BaseModel
import psycopg2
from psycopg2.extras import RealDictCursor
from dotenv import load_dotenv

from psr_engine import evaluate_psr, BomInput, PsrEvaluationRequest
from ai_tools import get_embedding
from pdf_generator import build_audit_pdf

load_dotenv()

app = FastAPI(title="IND-EU FTA HS-Code & PSR Calculator API", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

DEFAULT_DB = "postgresql://fta_admin:fta_secret_password@localhost:5432/ind_eu_fta"

def get_db():
    return psycopg2.connect(os.getenv("DATABASE_URL", DEFAULT_DB), cursor_factory=RealDictCursor)

class BomItemRequest(BaseModel):
    name: str
    hs_code: str
    origin_country: str
    cost: float

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "IND-EU FTA Compliance Engine"}

@app.get("/api/hs-search")
@app.get("/api/search-tariff")
def search_tariff(q: str, direction: str = "IN_TO_EU", annual_value: float = 1000000.0):
    conn = get_db()
    cur = conn.cursor()
    clean_q = q.strip()
    cur.execute(
        """
        SELECT h.hs_code, h.description, t.direction, t.mfn_rate, t.fta_base_rate,
               t.staging_category, t.trq_quota_tonnes
        FROM hs_nomenclature h
        JOIN tariff_schedules t ON h.hs_code = t.hs_code
        WHERE t.direction = %s
          AND (h.hs_code ILIKE %s OR REPLACE(h.description, '-', '') ILIKE REPLACE(%s, '-', ''))
        LIMIT 5;
        """,
        (direction, f"{clean_q}%", f"%{clean_q}%"),
    )
    rows = cur.fetchall()
    if not rows and os.getenv("OPENAI_API_KEY"):
        try:
            emb = get_embedding(clean_q)
            cur.execute(
                """
                SELECT h.hs_code, h.description, t.direction, t.mfn_rate, t.fta_base_rate,
                       t.staging_category, t.trq_quota_tonnes
                FROM hs_nomenclature h
                JOIN tariff_schedules t ON h.hs_code = t.hs_code
                WHERE t.direction = %s AND h.embedding IS NOT NULL
                ORDER BY h.embedding <=> %s::vector
                LIMIT 3;
                """,
                (direction, str(emb)),
            )
            rows = cur.fetchall()
        except Exception:
            pass
    cur.close()
    conn.close()
    if not rows:
        raise HTTPException(status_code=404, detail="No matching HS codes found in current FTA dataset.")
    results = []
    for r in rows:
        mfn = float(r["mfn_rate"])
        fta = float(r["fta_base_rate"])
        duty_saved = round(annual_value * max(0.0, (mfn - fta) / 100.0), 2)
        results.append({
            **dict(r),
            "mfn_rate": mfn,
            "fta_base_rate": fta,
            "estimated_annual_duty_saved": duty_saved,
        })
    return {"matches": results, "results": results}

@app.post("/api/psr-evaluate")

BLOCKED_DOMAINS = {
    "gmail.com", "yahoo.com", "yahoo.co.in", "hotmail.com", "outlook.com",
    "rediffmail.com", "icloud.com", "aol.com", "protonmail.com", "zoho.com",
    "example.com", "test.com", "mailinator.com", "tempmail.com", "yopmail.com"
}

def validate_b2b_lead(email: str, company: str, phone: Optional[str]):
    email_clean = email.strip().lower()
    if "@" not in email_clean:
        raise HTTPException(status_code=400, detail="Please enter a valid corporate work email address.")
    domain = email_clean.split("@")[-1]
    if domain in BLOCKED_DOMAINS:
        raise HTTPException(
            status_code=400,
            detail=f"Please use your official company email address (personal @{domain} emails are not accepted for B2B audit reports)."
        )
    comp_clean = company.strip()
    if len(comp_clean) < 4 or comp_clean.lower() in {"abc", "xyz", "test", "demo", "company", "na", "n/a"}:
        raise HTTPException(status_code=400, detail="Please enter your registered Company / Firm Name (minimum 4 characters).")
    digits = re.sub(r"\D", "", phone or "")
    if len(digits) < 10:
        raise HTTPException(status_code=400, detail="Please enter a valid 10-digit WhatsApp / Mobile number for audit delivery.")

@app.post("/api/evaluate-psr")
async def evaluate_and_capture_lead(request: Request):
    raw = await request.json()
    validate_b2b_lead(raw.get('work_email') or raw.get('email') or '', raw.get('company_name') or raw.get('companyName') or '', raw.get('gstin_or_iec') or raw.get('phone') or '')
    work_email = str(raw.get("work_email") or raw.get("email") or "").strip()
    company_name = str(raw.get("company_name") or raw.get("companyName") or raw.get("company") or "").strip()
    if not work_email or not company_name:
        raise HTTPException(status_code=400, detail="Work email and company name are required.")

    gstin_or_iec = raw.get("gstin_or_iec") or raw.get("gstin") or raw.get("phone")
    direction = str(raw.get("direction") or "IN_TO_EU")
    hs_code = str(raw.get("hs_code") or raw.get("hsCode") or "").strip()
    annual_shipment_value = float(raw.get("annual_shipment_value") or raw.get("annual_export_val_inr") or 0)
    ex_works_price = float(raw.get("ex_works_price") or raw.get("exWorksPrice") or 0)
    raw_inputs = raw.get("inputs") or raw.get("non_originating_inputs") or raw.get("materials") or []

    bom_objects = [
        BomInput(
            name=str(i.get("name") or i.get("description") or "Imported Input"),
            hs_code=str(i.get("hs_code") or i.get("hsCode") or ""),
            origin_country=str(i.get("origin_country") or i.get("originCountry") or i.get("country") or "CN").upper(),
            cost_inr=float(i.get("cost") or i.get("value") or 0),
        )
        for i in raw_inputs
    ]

    conn = get_db()
    cur = conn.cursor()
    hs_6 = hs_code[:6]
    cur.execute(
        "SELECT mfn_rate, fta_base_rate FROM tariff_schedules WHERE hs_code LIKE %s AND direction = %s LIMIT 1;",
        (f"{hs_6}%", direction),
    )
    tariff = cur.fetchone()
    duty_saved = 0.0
    if tariff:
        delta = max(0.0, float(tariff["mfn_rate"]) - float(tariff["fta_base_rate"]))
        duty_saved = round(annual_shipment_value * (delta / 100.0), 2)

    cur.execute("SELECT * FROM psr_rules WHERE hs_6_prefix = %s LIMIT 1;", (hs_6,))
    rule = cur.fetchone()
    if not rule:
        rule = {
            "rule_type": "CTH",
            "max_non_originating_pct": 50.0,
            "exception_hs_codes": [],
            "legal_text": "Default Chapter Rule: Change in Tariff Heading (CTH) or MaxNOM 50%",
        }

    psr_req = PsrEvaluationRequest(final_hs_code=hs_code, ex_works_price_inr=ex_works_price, annual_shipment_val_inr=annual_shipment_value, inputs=bom_objects, direction=direction)
    eval_res = evaluate_psr(psr_req, rule["rule_type"], float(rule["max_non_originating_pct"] or 50.0), rule.get("exception_hs_codes") or []).model_dump()

    bom_payload = json.dumps({
        "ex_works_price": ex_works_price,
        "inputs": [
            {"name": b.name, "hs_code": b.hs_code, "origin_country": b.origin_country, "cost": b.cost_inr}
            for b in bom_objects
        ],
    })

    cur.execute("ALTER TABLE leads ADD COLUMN IF NOT EXISTS bom_payload JSONB;")
    cur.execute(
        """
        INSERT INTO leads (
            work_email, company_name, gstin_or_iec, direction,
            queried_hs_code, annual_export_val_inr, eligibility_status,
            estimated_duty_saved_inr, bom_payload
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        RETURNING id;
        """,
        (
            work_email,
            company_name,
            gstin_or_iec,
            direction,
            hs_code,
            annual_shipment_value,
            eval_res["status"],
            duty_saved,
            bom_payload,
        ),
    )
    lead_id = str(cur.fetchone()["id"])
    conn.commit()
    cur.close()
    conn.close()

    return {
        "lead_id": lead_id,
        "company_name": company_name,
        "hs_code": hs_code,
        "estimated_annual_duty_saved": duty_saved,
        "psr_evaluation": eval_res,
        "evaluation": eval_res,
        "recommended_action": (
            "Your product qualifies for a self-certified Statement on Origin. Maintain supplier declarations and BoM records."
            if eval_res["status"] == "PASS"
            else "Your non-originating content exceeds the threshold. Consider sourcing 1-2 key inputs from India or the EU (bilateral cumulation) to unlock duty-free access."
        ),
    }

@app.get("/api/download-report/{lead_id}")
def download_report(lead_id: str):
    conn = get_db()
    cur = conn.cursor()
    cur.execute("SELECT * FROM leads WHERE id::text ILIKE %s LIMIT 1;", (f"{lead_id}%",))
    lead = cur.fetchone()
    cur.close()
    conn.close()
    if not lead:
        raise HTTPException(status_code=404, detail="Audit report not found.")
    pdf_bytes = build_audit_pdf(dict(lead))
    filename = f"IND-EU-FTA-Audit-{lead['queried_hs_code']}-{str(lead['id'])[:8]}.pdf"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'}
    )
