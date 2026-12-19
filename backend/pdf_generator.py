import io
from datetime import datetime
from reportlab.lib.pagesizes import A4
from reportlab.lib import colors
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle

def build_audit_pdf(lead: dict) -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40)
    styles = getSampleStyleSheet()

    title_style = ParagraphStyle("TitleCustom", parent=styles["Heading1"], fontSize=18, textColor=colors.HexColor("#0f172a"), spaceAfter=4)
    sub_style = ParagraphStyle("SubCustom", parent=styles["Normal"], fontSize=10, textColor=colors.HexColor("#475569"), spaceAfter=16)
    h2_style = ParagraphStyle("H2Custom", parent=styles["Heading2"], fontSize=12, textColor=colors.HexColor("#1e3a8a"), spaceBefore=12, spaceAfter=6)
    body_style = ParagraphStyle("BodyCustom", parent=styles["Normal"], fontSize=10, leading=14, textColor=colors.HexColor("#1e293b"))

    bom = lead.get("bom_payload") or {}
    if isinstance(bom, str):
        import json
        bom = json.loads(bom)
    exw = bom.get("ex_works_price") or bom.get("exWorksPrice") or 0
    inputs = bom.get("inputs") or bom.get("materials") or bom.get("non_originating_inputs") or []
    ship_val = lead.get("annual_export_val_inr") or lead.get("annual_shipment_value") or bom.get("annual_shipment_value") or 0
    if not ship_val and float(lead.get("estimated_duty_saved_inr", 0)) > 0:
        ship_val = float(lead.get("estimated_duty_saved_inr", 0)) / 0.12
    status = lead.get("eligibility_status", "PENDING")
    badge_color = "#15803d" if status == "PASS" else ("#b45309" if status == "BORDERLINE" else "#b91c1c")

    story = [
        Paragraph("IND-EU FTA Origin & Tariff Readiness Report", title_style),
        Paragraph(f"Audit Reference: #{str(lead['id'])[:8].upper()}  |  Generated: {datetime.now().strftime('%d %b %Y')}", sub_style),
        Paragraph("1. Client & Shipment Summary", h2_style),
    ]

    summary_data = [
        ["Company Name", str(lead.get("company_name", "N/A")), "Trade Direction", str(lead.get("direction", "IN_TO_EU")).replace("_", " ")],
        ["Contact Email", str(lead.get("work_email", "N/A")), "Target HS Code", str(lead.get("queried_hs_code", "N/A"))],
        ["Annual Shipment", f"INR {float(ship_val):,.2f}", "Est. Annual Duty Saved", f"INR {float(lead.get('estimated_duty_saved_inr', 0)):,.2f}"],
        ["Ex-Works Unit Price", f"INR {float(exw):,.2f}", "PSR Eligibility Status", status],
    ]
    t1 = Table(summary_data, colWidths=[115, 140, 125, 135])
    t1.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#f1f5f9")),
        ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
        ("FONTNAME", (2, 0), (2, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (3, 3), (3, 3), colors.HexColor(badge_color)),
        ("FONTNAME", (3, 3), (3, 3), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([t1, Spacer(1, 10), Paragraph("2. Bill of Materials (BoM) Inputs Evaluated", h2_style)])

    bom_rows = [["Material Name", "HS Code", "Origin Country", "Unit Cost (INR)"]]
    for item in inputs:
        bom_rows.append([
            str(item.get("name") or item.get("description") or "Imported Material"),
            str(item.get("hs_code", "-")),
            str(item.get("origin_country") or item.get("country") or "-"),
            f"{float(item.get('cost', 0)):,.2f}",
        ])
    if len(bom_rows) == 1:
        bom_rows.append(["No non-originating inputs declared (100% local)", "-", "IN", "0.00"])

    t2 = Table(bom_rows, colWidths=[215, 95, 100, 105])
    t2.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f172a")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, -1), 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 6),
    ]))
    story.extend([t2, Spacer(1, 14), Paragraph("3. Recommended Next Steps & Compliance Action", h2_style)])

    if status == "PASS":
        advice = (
            "Your product meets the Product-Specific Rule (PSR) threshold under the India-EU Free Trade Agreement. "
            "To claim 0% preferential customs duty without risking retrospective EU customs penalties, you must maintain "
            "an audit-ready Bill of Materials file, signed supplier declarations, and upload a valid Statement on Origin."
        )
    else:
        advice = (
            "Your current Bill of Materials exceeds the allowed non-originating threshold or fails the tariff-shift rule. "
            "You can still unlock preferential duty savings by substituting 1-2 high-cost imported components with Indian "
            "or EU-origin inputs (leveraging IND-EU Bilateral Cumulation)."
        )
    story.extend([Paragraph(advice, body_style), Spacer(1, 16)])

    cta_table = Table([[
        Paragraph(
            "<b>Book Your IND-EU Statement on Origin &amp; Customs Readiness Audit</b><br/>"
            "Prepared by: <b>Harish &mdash; IND-EU FTA &amp; Origin Compliance Specialist</b><br/>"
            "Need help setting up your self-certified Statement on Origin, supplier declarations, or BoM restructuring? "
            "Email <b>sourav1972h@yahoo.com</b> or message on Telegram <b>@Hkc 21 (https://t.me)</b> to schedule a 15-minute audit review.",
            ParagraphStyle("CTA", parent=body_style, textColor=colors.HexColor("#0f172a"), fontSize=9.5)
        )
    ]], colWidths=[515])
    cta_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#eff6ff")),
        ("BOX", (0, 0), (-1, -1), 1, colors.HexColor("#2563eb")),
        ("PADDING", (0, 0), (-1, -1), 12),
    ]))
    story.append(cta_table)

    doc.build(story)
    return buf.getvalue()
