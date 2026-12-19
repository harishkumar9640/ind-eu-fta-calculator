with open("pdf_generator.py", "r", encoding="utf-8") as f:
    code = f.read()

old_block = """    bom = lead.get("bom_payload") or {}
    exw = bom.get("ex_works_price", 0)
    inputs = bom.get("inputs", [])"""

new_block = """    bom = lead.get("bom_payload") or {}
    if isinstance(bom, str):
        import json
        bom = json.loads(bom)
    exw = bom.get("ex_works_price") or bom.get("exWorksPrice") or 0
    inputs = bom.get("inputs") or bom.get("materials") or bom.get("non_originating_inputs") or []
    ship_val = lead.get("annual_export_val_inr") or lead.get("annual_shipment_value") or bom.get("annual_shipment_value") or 0
    if not ship_val and float(lead.get("estimated_duty_saved_inr", 0)) > 0:
        ship_val = float(lead.get("estimated_duty_saved_inr", 0)) / 0.12"""

code = code.replace(old_block, new_block)
code = code.replace("lead.get('annual_export_val_inr', 0)", "ship_val")
code = code.replace('item.get("name", "-")', 'item.get("name") or item.get("description") or "Imported Material"')
code = code.replace('item.get("origin_country", "-")', 'item.get("origin_country") or item.get("country") or "-"')

with open("pdf_generator.py", "w", encoding="utf-8") as f:
    f.write(code)

print("Updated pdf_generator.py to map BoM & Shipment fields accurately.")
