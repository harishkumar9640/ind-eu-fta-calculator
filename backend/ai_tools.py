import os
import json
from typing import List, Optional
import pdfplumber
from openai import OpenAI
from pydantic import BaseModel


class ExtractedPsrRule(BaseModel):
    hs_6_prefix: str
    rule_type: str
    max_non_originating_pct: Optional[float] = None
    exception_hs_codes: List[str] = []
    legal_text: str


def _get_client() -> OpenAI:
    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise ValueError("OPENAI_API_KEY is not set.")
    return OpenAI(api_key=api_key)


def get_embedding(text: str) -> List[float]:
    client = _get_client()
    resp = client.embeddings.create(
        model="text-embedding-3-small",
        input=text.strip(),
    )
    return resp.data[0].embedding


def parse_psr_pdf_page(pdf_path: str, page_number: int = 0) -> List[dict]:
    client = _get_client()
    with pdfplumber.open(pdf_path) as pdf:
        raw_text = pdf.pages[page_number].extract_text() or ""

    system_prompt = (
        "You are a customs trade compliance parser. Extract Product-Specific Rules (PSRs) "
        "from the IND-EU FTA Rules of Origin annex text into strict JSON. "
        "Map rule_type strictly to one of: WHOLLY_OBTAINED, CTH, CTSH, MAX_NOM, SPECIFIC_PROCESS, COMPOUND_OR, COMPOUND_AND. "
        "Return a JSON object with key 'rules' containing a list of objects with fields: "
        "hs_6_prefix, rule_type, max_non_originating_pct, exception_hs_codes, legal_text."
    )

    completion = client.chat.completions.create(
        model="gpt-4o-mini",
        response_format={"type": "json_object"},
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": raw_text},
        ],
        temperature=0.0,
    )
    parsed = json.loads(completion.choices[0].message.content)
    return parsed.get("rules", [])
