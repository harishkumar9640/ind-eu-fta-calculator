CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TYPE trade_direction AS ENUM ('IN_TO_EU', 'EU_TO_IN');
CREATE TYPE psr_rule_type AS ENUM (
    'WHOLLY_OBTAINED',
    'CTH',
    'CTSH',
    'MAX_NOM',
    'SPECIFIC_PROCESS',
    'COMPOUND_OR',
    'COMPOUND_AND'
);
CREATE TYPE eligibility_status AS ENUM ('PASS', 'FAIL', 'BORDERLINE');

CREATE TABLE hs_nomenclature (
    hs_code VARCHAR(10) PRIMARY KEY,
    level INT NOT NULL CHECK (level IN (2, 4, 6, 8, 10)),
    description TEXT NOT NULL,
    keywords TEXT,
    embedding VECTOR(1536)
);

CREATE INDEX idx_hs_nomenclature_embedding
    ON hs_nomenclature USING ivfflat (embedding vector_cosine_ops)
    WITH (lists = 100);

CREATE TABLE tariff_schedules (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    hs_code VARCHAR(10) NOT NULL REFERENCES hs_nomenclature(hs_code) ON DELETE CASCADE,
    direction trade_direction NOT NULL,
    mfn_rate NUMERIC(5,2) NOT NULL,
    fta_base_rate NUMERIC(5,2) NOT NULL,
    staging_category VARCHAR(20) NOT NULL,
    trq_quota_tonnes NUMERIC(12,2),
    notes TEXT,
    UNIQUE (hs_code, direction)
);

CREATE TABLE psr_rules (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    hs_6_prefix VARCHAR(6) NOT NULL,
    rule_type psr_rule_type NOT NULL,
    max_non_originating_pct NUMERIC(5,2),
    exception_hs_codes JSONB DEFAULT '[]'::jsonb,
    de_minimis_pct NUMERIC(5,2) DEFAULT 10.00,
    legal_text TEXT NOT NULL
);

CREATE INDEX idx_psr_hs6 ON psr_rules(hs_6_prefix);

CREATE TABLE leads (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    work_email VARCHAR(255) NOT NULL,
    company_name VARCHAR(255) NOT NULL,
    phone_whatsapp VARCHAR(50),
    gstin_or_iec VARCHAR(50),
    direction trade_direction NOT NULL,
    queried_hs_code VARCHAR(10) NOT NULL,
    annual_shipment_val_inr NUMERIC(15,2) NOT NULL,
    estimated_duty_saved_inr NUMERIC(15,2) NOT NULL,
    eligibility_status eligibility_status NOT NULL,
    non_originating_pct NUMERIC(5,2),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Seed Sample HS Codes
INSERT INTO hs_nomenclature (hs_code, level, description, keywords) VALUES
('610910', 6, 'T-shirts, singlets and other vests, knitted or crocheted, of cotton', 'cotton tshirt garment apparel clothing textile'),
('640399', 6, 'Footwear with outer soles of rubber, plastics, leather and uppers of leather', 'leather shoes boots footwear formal casual'),
('090411', 6, 'Pepper of the genus Piper, neither crushed nor ground (Black Pepper)', 'black pepper spices organic whole pepper'),
('150920', 6, 'Extra virgin olive oil and its fractions', 'olive oil edible oil gourmet mediterranean');

-- Seed Sample IND-EU FTA Tariff Schedules
INSERT INTO tariff_schedules (hs_code, direction, mfn_rate, fta_base_rate, staging_category, notes) VALUES
('610910', 'IN_TO_EU', 12.00, 0.00, 'EIF_0', 'Immediate zero duty upon Entry Into Force'),
('640399', 'IN_TO_EU', 17.00, 0.00, 'EIF_0', 'Immediate elimination of up to 17% EU footwear tariff'),
('090411', 'IN_TO_EU', 9.60, 0.00, 'EIF_0', 'Immediate zero duty for Indian spices'),
('150920', 'EU_TO_IN', 45.00, 0.00, 'Y5', 'Phased elimination from 45% to 0% over 5 years');

-- Seed Sample Product-Specific Rules (PSRs)
INSERT INTO psr_rules (hs_6_prefix, rule_type, max_non_originating_pct, exception_hs_codes, legal_text) VALUES
('610910', 'COMPOUND_OR', 40.00, '["6109"]', 'Manufacture from yarn (CTH except heading 6109), OR value of all non-originating materials does not exceed 40% of ex-works price.'),
('640399', 'COMPOUND_AND', 50.00, '["6406"]', 'Manufacture from materials of any heading, except uppers/parts of heading 6406, AND non-originating materials <= 50% of ex-works price.'),
('090411', 'WHOLLY_OBTAINED', 0.00, '[]', 'Wholly obtained in India or the European Union.'),
('150920', 'WHOLLY_OBTAINED', 0.00, '[]', 'Obtained entirely from olives harvested in the EU or India.');

-- SKU-Level BoM Snapshots & Mid-Year Substitution Alerts
CREATE TABLE IF NOT EXISTS public.sku_profiles (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    lead_id UUID REFERENCES public.leads(id) ON DELETE SET NULL,
    work_email TEXT NOT NULL,
    sku_code TEXT NOT NULL,
    sku_description TEXT DEFAULT '',
    final_hs_code TEXT NOT NULL,
    direction TEXT NOT NULL DEFAULT 'IN_TO_EU',
    annual_shipment_val_inr NUMERIC(15, 2) NOT NULL,
    current_ex_works_inr NUMERIC(15, 2) NOT NULL,
    current_status TEXT NOT NULL,
    current_non_orig_pct NUMERIC(6, 2) DEFAULT 0,
    max_non_orig_pct NUMERIC(6, 2) DEFAULT 100,
    is_monitored BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (work_email, sku_code)
);

CREATE TABLE IF NOT EXISTS public.sku_bom_snapshots (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sku_id UUID NOT NULL REFERENCES public.sku_profiles(id) ON DELETE CASCADE,
    version_no INT NOT NULL DEFAULT 1,
    change_reason TEXT DEFAULT 'Initial Baseline',
    ex_works_price_inr NUMERIC(15, 2) NOT NULL,
    bom_inputs JSONB NOT NULL,
    eligibility_status TEXT NOT NULL,
    non_orig_pct NUMERIC(6, 2) DEFAULT 0,
    headroom_pct NUMERIC(6, 2) DEFAULT 0,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS public.substitution_alerts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    sku_id UUID NOT NULL REFERENCES public.sku_profiles(id) ON DELETE CASCADE,
    snapshot_id UUID NOT NULL REFERENCES public.sku_bom_snapshots(id) ON DELETE CASCADE,
    severity TEXT NOT NULL,
    previous_status TEXT NOT NULL,
    new_status TEXT NOT NULL,
    duty_at_risk_inr NUMERIC(15, 2) DEFAULT 0,
    alert_summary TEXT NOT NULL,
    is_resolved BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT NOW()
);
