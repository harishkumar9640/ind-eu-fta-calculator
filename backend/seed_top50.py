import os, json, psycopg2
from dotenv import load_dotenv

load_dotenv()

DATA = [
    # --- INDIA -> EU EXPORTS (40 High-Volume MSME Lines) ---
    ("030617", "Frozen shrimps and prawns", "IN_TO_EU", 12.0, 0.0, "EIF_0", None, "WHOLLY_OBTAINED", None, "Wholly obtained in India"),
    ("030489", "Frozen fish fillets", "IN_TO_EU", 15.0, 0.0, "EIF_0", None, "WHOLLY_OBTAINED", None, "Wholly obtained in India"),
    ("090111", "Coffee, not roasted, not decaffeinated", "IN_TO_EU", 7.5, 0.0, "EIF_0", None, "WHOLLY_OBTAINED", None, "Wholly obtained in India"),
    ("090240", "Black tea, fermented", "IN_TO_EU", 3.2, 0.0, "EIF_0", None, "WHOLLY_OBTAINED", None, "Wholly obtained in India"),
    ("090411", "Pepper, neither crushed nor ground", "IN_TO_EU", 9.0, 0.0, "EIF_0", None, "WHOLLY_OBTAINED", None, "Wholly obtained in India"),
    ("091030", "Turmeric (curcuma)", "IN_TO_EU", 6.0, 0.0, "EIF_0", None, "WHOLLY_OBTAINED", None, "Wholly obtained in India"),
    ("080610", "Fresh table grapes", "IN_TO_EU", 14.4, 0.0, "TRQ", 50000, "WHOLLY_OBTAINED", None, "Wholly obtained within EU quota"),
    ("200110", "Cucumbers and gherkins, preserved by vinegar", "IN_TO_EU", 17.6, 0.0, "TRQ", 35000, "CTH", 40.0, "CTH or MaxNOM 40%"),
    ("293399", "Heterocyclic compounds with nitrogen", "IN_TO_EU", 6.5, 0.0, "EIF_0", None, "CTSH", 50.0, "CTSH or MaxNOM 50%"),
    ("294190", "Antibiotics, bulk active ingredients", "IN_TO_EU", 6.5, 0.0, "EIF_0", None, "CTSH", 50.0, "CTSH or MaxNOM 50%"),
    ("300490", "Medicaments in measured doses", "IN_TO_EU", 0.0, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("320417", "Synthetic organic pigments and dyes", "IN_TO_EU", 6.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("380891", "Insecticides and agrochemicals", "IN_TO_EU", 6.0, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("392010", "Polymers of ethylene plates, sheets, film", "IN_TO_EU", 6.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("392321", "Sacks and bags of polymers of ethylene", "IN_TO_EU", 6.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("401120", "New pneumatic rubber tyres for buses/lorries", "IN_TO_EU", 4.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("420221", "Handbags with outer surface of leather", "IN_TO_EU", 9.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("420231", "Wallets and pocket articles of leather", "IN_TO_EU", 9.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("420310", "Articles of apparel of leather", "IN_TO_EU", 4.0, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("520511", "Single cotton yarn, uncombed", "IN_TO_EU", 4.0, 0.0, "EIF_0", None, "CTH", 40.0, "Manufacture from raw cotton"),
    ("520812", "Plain weave unbleached cotton fabric", "IN_TO_EU", 8.0, 0.0, "EIF_0", None, "CTH", 40.0, "Weaving from yarn"),
    ("610910", "T-shirts, singlets, knitted, of cotton", "IN_TO_EU", 12.0, 0.0, "EIF_0", None, "COMPOUND_OR", 40.0, "CTH except 6109 OR MaxNOM 40%"),
    ("611020", "Jerseys, pullovers, knitted, of cotton", "IN_TO_EU", 12.0, 0.0, "EIF_0", None, "COMPOUND_OR", 40.0, "CTH except 6110 OR MaxNOM 40%"),
    ("620342", "Men's or boys' trousers of cotton", "IN_TO_EU", 12.0, 0.0, "EIF_0", None, "COMPOUND_OR", 40.0, "CTH except 6203 OR MaxNOM 40%"),
    ("620442", "Women's or girls' dresses of cotton", "IN_TO_EU", 12.0, 0.0, "EIF_0", None, "COMPOUND_OR", 40.0, "CTH except 6204 OR MaxNOM 40%"),
    ("630260", "Toilet and kitchen linen of terry towelling", "IN_TO_EU", 12.0, 0.0, "EIF_0", None, "CTH", 40.0, "Manufacture from yarn"),
    ("640399", "Footwear with outer soles of rubber/leather", "IN_TO_EU", 17.0, 0.0, "EIF_0", None, "CTH", 45.0, "CTH or MaxNOM 45%"),
    ("640411", "Sports footwear with textile uppers", "IN_TO_EU", 16.9, 0.0, "EIF_0", None, "CTH", 45.0, "CTH or MaxNOM 45%"),
    ("710239", "Cut and polished non-industrial diamonds", "IN_TO_EU", 0.0, 0.0, "EIF_0", None, "CTSH", 50.0, "Cutting and polishing of rough diamonds"),
    ("711319", "Articles of jewellery of gold or platinum", "IN_TO_EU", 2.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("731815", "Threaded steel screws and bolts", "IN_TO_EU", 3.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("841370", "Centrifugal industrial pumps", "IN_TO_EU", 1.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("848180", "Taps, cocks, and industrial valves", "IN_TO_EU", 2.2, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("850440", "Static converters and power inverters", "IN_TO_EU", 3.3, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("854449", "Insulated electric conductors and cables", "IN_TO_EU", 3.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("870899", "Motor vehicle parts and accessories", "IN_TO_EU", 4.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("901839", "Medical syringes, needles, catheters", "IN_TO_EU", 6.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("901890", "Surgical and medical instruments", "IN_TO_EU", 6.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("940360", "Wooden furniture for home and office", "IN_TO_EU", 5.6, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("950662", "Inflatable sports balls (football, cricket)", "IN_TO_EU", 4.7, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),

    # --- EU -> INDIA IMPORTS (10 High-Margin B2B Import Lines) ---
    ("150920", "Extra virgin olive oil", "EU_TO_IN", 45.0, 0.0, "EIF_0", None, "WHOLLY_OBTAINED", None, "Wholly obtained from EU olives"),
    ("180631", "Filled chocolate blocks and bars", "EU_TO_IN", 33.0, 0.0, "Y5", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("190219", "Uncooked European pasta", "EU_TO_IN", 33.0, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("220421", "European bottled wine (<= 2 litres)", "EU_TO_IN", 150.0, 30.0, "Y7", None, "WHOLLY_OBTAINED", None, "Produced from EU grapes"),
    ("220830", "European whisky and distilled spirits", "EU_TO_IN", 150.0, 40.0, "Y7", None, "CTH", 50.0, "Distillation in EU"),
    ("330499", "European beauty and skincare preparations", "EU_TO_IN", 22.0, 0.0, "Y5", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("390720", "Polyethers and specialty industrial resins", "EU_TO_IN", 10.0, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("842240", "Industrial packing and wrapping machinery", "EU_TO_IN", 7.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("847989", "Specialized industrial automation machines", "EU_TO_IN", 7.5, 0.0, "EIF_0", None, "CTH", 50.0, "CTH or MaxNOM 50%"),
    ("870323", "Passenger motor cars (1500cc to 3000cc)", "EU_TO_IN", 110.0, 10.0, "TRQ", 175000, "CTH", 45.0, "CTH and MaxNOM 45% under TRQ"),
]

conn = psycopg2.connect(os.getenv("DATABASE_URL"))
cur = conn.cursor()

for hs, desc, direction, mfn, fta, stage, trq, rtype, maxnom, legal in DATA:
    cur.execute(
        "INSERT INTO hs_nomenclature (hs_code, level, description) VALUES (%s, 6, %s) ON CONFLICT (hs_code) DO UPDATE SET description = EXCLUDED.description;",
        (hs, desc),
    )
    cur.execute("DELETE FROM tariff_schedules WHERE hs_code = %s AND direction = %s;", (hs, direction))
    cur.execute(
        "INSERT INTO tariff_schedules (hs_code, direction, mfn_rate, fta_base_rate, staging_category, trq_quota_tonnes) VALUES (%s, %s, %s, %s, %s, %s);",
        (hs, direction, mfn, fta, stage, trq),
    )
    cur.execute("DELETE FROM psr_rules WHERE hs_6_prefix = %s;", (hs,))
    cur.execute(
        "INSERT INTO psr_rules (hs_6_prefix, rule_type, max_non_originating_pct, exception_hs_codes, legal_text) VALUES (%s, %s, %s, %s, %s);",
        (hs, rtype, maxnom, json.dumps([]), legal),
    )

conn.commit()
cur.close()
conn.close()
print(f"Successfully loaded {len(DATA)} IND-EU FTA HS lines into PostgreSQL.")
