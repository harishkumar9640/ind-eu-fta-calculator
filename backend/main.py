import os
import re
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
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

DEFAULT_DB = "postgresql://fta_admin:fta_secret_password@localhost:5432/ind_eu_fta"

BLOCKED_DOMAINS = {
    "example.com", "test.com", "abc.com", "xyz.com",
    "mailinator.com", "tempmail.com", "yopmail.com", "guerrillamail.com"
}

def get_db():
    return psycopg2.connect(os.getenv("DATABASE_URL", DEFAULT_DB), cursor_factory=RealDictCursor)

def validate_b2b_lead(email: str, company: str, phone: str):
    e = email.strip().lower()
    if "@" not in e:
        raise HTTPException(status_code=400, detail="Please enter a valid email address.")
    dom = e.split("@")[-1]
    if dom in BLOCKED_DOMAINS:
        raise HTTPException(status_code=400, detail=f"Please enter a genuine email address (@{dom} is not accepted).")
    if len(company.strip()) < 4 or company.strip().lower() in {"abc", "xyz", "test", "demo", "company"}:
        raise HTTPException(status_code=400, detail="Please enter your registered Company / Firm Name (minimum 4 characters).")
    if len(re.sub(r"\D", "", phone or "")) < 10:
        raise HTTPException(status_code=400, detail="Please enter a valid 10-digit Mobile / WhatsApp number.")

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

@app.post("/api/evaluate-psr")
async def evaluate_and_capture_lead(request: Request):
    raw = await request.json()
    work_email = str(raw.get("work_email") or raw.get("email") or "").strip()
    company_name = str(raw.get("company_name") or raw.get("companyName") or "").strip()
    phone = str(raw.get("gstin_or_iec") or raw.get("phone") or "").strip()
    validate_b2b_lead(work_email, company_name, phone)

    direction = str(raw.get("direction") or "IN_TO_EU")
    hs_code = str(raw.get("hs_code") or raw.get("hsCode") or "").strip()
    annual_shipment_value = float(raw.get("annual_shipment_value") or raw.get("annual_export_val_inr") or 0)
    ex_works_price = float(raw.get("ex_works_price") or raw.get("exWorksPrice") or 0)
    raw_inputs = raw.get("inputs") or raw.get("non_originating_inputs") or []

    bom_objects = [
        BomInput(
            name=str(i.get("name") or "Imported Material"),
            hs_code=str(i.get("hs_code") or ""),
            origin_country=str(i.get("origin_country") or "CN").upper(),
            cost_inr=float(i.get("cost") or 0),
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
        rule = {"rule_type": "CTH", "max_non_originating_pct": 50.0, "exception_hs_codes": []}

    psr_req = PsrEvaluationRequest(
        final_hs_code=hs_code,
        ex_works_price_inr=ex_works_price,
        annual_shipment_val_inr=annual_shipment_value,
        inputs=bom_objects,
        direction=direction,
    )
    eval_res = evaluate_psr(
        psr_req,
        rule["rule_type"],
        float(rule["max_non_originating_pct"] or 50.0),
        rule.get("exception_hs_codes") or [],
    ).model_dump()

    bom_payload = json.dumps({
        "ex_works_price": ex_works_price,
        "inputs": [{"name": b.name, "hs_code": b.hs_code, "origin_country": b.origin_country, "cost": b.cost_inr} for b in bom_objects],
    })

    cur.execute(
        """
        INSERT INTO leads (
            work_email, company_name, gstin_or_iec, direction,
            queried_hs_code, annual_export_val_inr, annual_shipment_val_inr,
            eligibility_status, estimated_duty_saved_inr, bom_payload
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
        RETURNING id;
        """,
        (
            work_email,
            company_name,
            phone,
            direction,
            hs_code,
            annual_shipment_value,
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
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- SKU-Level BoM Snapshots & Mid-Year Substitution Alerts ---
import os as _os
import json as _json
from typing import List as _List, Optional as _Optional
from fastapi import HTTPException as _HTTPException
from pydantic import BaseModel as _BaseModel
from sku_monitor import evaluate_sku_snapshot

try:
    import psycopg as _psycopg
    from psycopg.rows import dict_row as _dict_row
    def _get_sku_pg_conn():
        return _psycopg.connect(_os.environ["DATABASE_URL"], row_factory=_dict_row)
except ImportError:
    import psycopg2 as _psycopg2
    from psycopg2.extras import RealDictCursor as _RealDictCursor
    def _get_sku_pg_conn():
        return _psycopg2.connect(_os.environ["DATABASE_URL"], cursor_factory=_RealDictCursor)


class SkuBomLine(_BaseModel):
    line_sku: _Optional[str] = ""
    hs_code: str
    origin: str
    cost_inr: float
    supplier_ref: _Optional[str] = ""


class SkuSnapshotRequest(_BaseModel):
    work_email: str
    lead_id: _Optional[str] = None
    sku_code: str
    sku_description: _Optional[str] = ""
    final_hs_code: str
    direction: str = "IN_TO_EU"
    annual_shipment_val_inr: float
    ex_works_price_inr: float
    change_reason: str = "Initial Baseline"
    inputs: _List[SkuBomLine]


@app.post("/api/sku/snapshot")
def upsert_sku_snapshot(payload: SkuSnapshotRequest):
    clean_hs = payload.final_hs_code.replace("-", "").replace(".", "").strip()
    email = payload.work_email.strip().lower()
    sku_code = payload.sku_code.strip().upper()
    inputs_dicts = [item.dict() for item in payload.inputs]

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT p.rule_type, p.max_non_originating_pct, p.exception_hs_codes,
                       t.mfn_rate, t.fta_base_rate AS fta_rate
                FROM public.psr_rules p
                LEFT JOIN public.tariff_schedules t
                  ON LEFT(REPLACE(REPLACE(t.hs_code, '-', ''), '.', ''), 6) = p.hs_6_prefix
                 AND t.direction = %s
                WHERE p.hs_6_prefix = %s
                LIMIT 1
                """,
                (payload.direction, clean_hs[:6])
            )
            rule_row = cur.fetchone() or {
                "rule_type": "CTH",
                "max_non_originating_pct": 50.0,
                "exception_hs_codes": [],
                "mfn_rate": 6.5,
                "fta_rate": 0.0
            }

            cur.execute(
                "SELECT * FROM public.sku_profiles WHERE work_email = %s AND sku_code = %s",
                (email, sku_code)
            )
            existing_sku = cur.fetchone()
            prev_status = existing_sku["current_status"] if existing_sku else None

            eval_out = evaluate_sku_snapshot(
                final_hs_code=clean_hs,
                direction=payload.direction,
                annual_shipment_val_inr=payload.annual_shipment_val_inr,
                ex_works_price_inr=payload.ex_works_price_inr,
                inputs=inputs_dicts,
                psr_rule=dict(rule_row),
                mfn_duty_rate=float(rule_row.get("mfn_rate") or 0.0),
                fta_duty_rate=float(rule_row.get("fta_rate") or 0.0),
                previous_status=prev_status,
                sku_code=sku_code,
                change_reason=payload.change_reason
            )

            if existing_sku:
                sku_id = existing_sku["id"]
                cur.execute(
                    """
                    UPDATE public.sku_profiles
                    SET current_ex_works_inr = %s,
                        annual_shipment_val_inr = %s,
                        current_status = %s,
                        current_non_orig_pct = %s,
                        max_non_orig_pct = %s,
                        updated_at = NOW()
                    WHERE id = %s
                    """,
                    (
                        payload.ex_works_price_inr,
                        payload.annual_shipment_val_inr,
                        eval_out["status"],
                        eval_out["non_orig_pct"],
                        eval_out["max_cap"],
                        sku_id
                    )
                )
                cur.execute(
                    "SELECT COALESCE(MAX(version_no), 0) + 1 AS next_ver FROM public.sku_bom_snapshots WHERE sku_id = %s",
                    (sku_id,)
                )
                next_ver = cur.fetchone()["next_ver"]
            else:
                cur.execute(
                    """
                    INSERT INTO public.sku_profiles (
                        lead_id, work_email, sku_code, sku_description, final_hs_code,
                        direction, annual_shipment_val_inr, current_ex_works_inr,
                        current_status, current_non_orig_pct, max_non_orig_pct
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        payload.lead_id, email, sku_code, payload.sku_description, clean_hs,
                        payload.direction, payload.annual_shipment_val_inr, payload.ex_works_price_inr,
                        eval_out["status"], eval_out["non_orig_pct"], eval_out["max_cap"]
                    )
                )
                sku_id = cur.fetchone()["id"]
                next_ver = 1

            cur.execute(
                """
                INSERT INTO public.sku_bom_snapshots (
                    sku_id, version_no, change_reason, ex_works_price_inr,
                    bom_inputs, eligibility_status, non_orig_pct, headroom_pct
                )
                VALUES (%s, %s, %s, %s, %s::jsonb, %s, %s, %s)
                RETURNING id
                """,
                (
                    sku_id, next_ver, payload.change_reason, payload.ex_works_price_inr,
                    _json.dumps(inputs_dicts), eval_out["status"],
                    eval_out["non_orig_pct"], eval_out["headroom_pct"]
                )
            )
            snapshot_id = cur.fetchone()["id"]

            if eval_out["alert"]:
                al = eval_out["alert"]
                cur.execute(
                    """
                    INSERT INTO public.substitution_alerts (
                        sku_id, snapshot_id, severity, previous_status,
                        new_status, duty_at_risk_inr, alert_summary
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        sku_id, snapshot_id, al["severity"], al["previous_status"],
                        al["new_status"], al["duty_at_risk_inr"], al["alert_summary"]
                    )
                )

        conn.commit()
        return {
            "sku_id": str(sku_id),
            "version_no": next_ver,
            "status": eval_out["status"],
            "non_orig_pct": eval_out["non_orig_pct"],
            "max_cap": eval_out["max_cap"],
            "headroom_pct": eval_out["headroom_pct"],
            "duty_at_risk_inr": eval_out["duty_at_risk_inr"],
            "alert": eval_out["alert"]
        }
    except Exception as exc:
        conn.rollback()
        import traceback
        raise _HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc} | {traceback.format_exc().splitlines()[-5:]}")
    finally:
        conn.close()


@app.get("/api/sku/alerts")
def get_sku_alerts(work_email: str):
    email = work_email.strip().lower()
    if not email:
        raise _HTTPException(status_code=400, detail="work_email is required")

    conn = get_db()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT sp.id::text, sp.sku_code, sp.sku_description, sp.final_hs_code,
                       sp.direction, sp.annual_shipment_val_inr::float, sp.current_ex_works_inr::float,
                       sp.current_status, sp.current_non_orig_pct::float, sp.max_non_orig_pct::float,
                       sp.updated_at::text
                FROM public.sku_profiles sp
                WHERE sp.work_email = %s
                ORDER BY sp.updated_at DESC
                """,
                (email,)
            )
            skus = [dict(r) for r in cur.fetchall()]

            cur.execute(
                """
                SELECT sa.id::text, sp.sku_code, sa.severity, sa.previous_status,
                       sa.new_status, sa.duty_at_risk_inr::float, sa.alert_summary, sa.created_at::text
                FROM public.substitution_alerts sa
                JOIN public.sku_profiles sp ON sp.id = sa.sku_id
                WHERE sp.work_email = %s AND sa.is_resolved = FALSE
                ORDER BY sa.created_at DESC
                """,
                (email,)
            )
            alerts = [dict(r) for r in cur.fetchall()]
        return {"skus": skus, "alerts": alerts}
    except Exception as exc:
        raise _HTTPException(status_code=500, detail=f"{type(exc).__name__}: {exc}")
    finally:
        conn.close()
