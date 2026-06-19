"""
compliance_engine.py
Separate module for Project Compliance checking using:
  - PyMuPDF  : PDF text extraction
  - FAISS    : vector similarity search
  - scikit-learn TF-IDF : embeddings (no external embedding API needed)
  - Anthropic Claude API : grounded AI analysis
"""

import os
import json
import re
import pickle
import numpy as np
import fitz  # PyMuPDF
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.metrics.pairwise import cosine_similarity
from dotenv import load_dotenv
from bedrock_class import Bedrock_API

load_dotenv()

# Initialize Bedrock API
api = Bedrock_API(region_name='ap-south-1')

# ─────────────────────────────────────────────────────────────────────────────
# Paths
# ─────────────────────────────────────────────────────────────────────────────
BASE_DIR   = os.path.dirname(os.path.abspath(__file__))
DOCS_DIR   = os.path.join(BASE_DIR, "jda documents")
INDEX_FILE = os.path.join(BASE_DIR, "compliance_index.pkl")

# ─────────────────────────────────────────────────────────────────────────────
# PDF documents to index
# ─────────────────────────────────────────────────────────────────────────────
PDF_SOURCES = {
    "TNCDRBR-2019.pdf"                              : "TNCDRBR 2019",
    "RERA-Rules-2017.pdf"                           : "RERA Rules 2017",
    "18052021-CGST-Rules-2017-Part-A-Rules.pdf"     : "GST Rules 2017",
    "Income_Tax_Act_2025_as_amended_by_FA_Act_2026.pdf": "Income Tax Act 2025",
}

CHUNK_SIZE    = 800   # characters per chunk
CHUNK_OVERLAP = 150   # overlap between chunks
TOP_K         = 12    # number of chunks to retrieve


# ─────────────────────────────────────────────────────────────────────────────
# 1. Extract text from PDFs with page-level metadata
# ─────────────────────────────────────────────────────────────────────────────
def extract_chunks_from_pdf(pdf_path: str, source_label: str) -> list[dict]:
    """Extract text chunks from a PDF, preserving page numbers."""
    chunks = []
    try:
        doc = fitz.open(pdf_path)
        for page_num, page in enumerate(doc, start=1):
            text = page.get_text("text")
            text = re.sub(r"\s+", " ", text).strip()
            if not text:
                continue
            # Sliding window chunking
            start = 0
            while start < len(text):
                end   = min(start + CHUNK_SIZE, len(text))
                chunk = text[start:end].strip()
                if len(chunk) > 80:          # skip very short fragments
                    chunks.append({
                        "text"   : chunk,
                        "source" : source_label,
                        "page"   : page_num,
                        "file"   : os.path.basename(pdf_path),
                    })
                start += CHUNK_SIZE - CHUNK_OVERLAP
    except Exception as exc:
        print(f"[compliance_engine] Error reading {pdf_path}: {exc}")
    return chunks


# ─────────────────────────────────────────────────────────────────────────────
# 2. Build / load TF-IDF index
# ─────────────────────────────────────────────────────────────────────────────
def build_index() -> dict:
    """Build TF-IDF index over all PDFs and save to disk."""
    all_chunks: list[dict] = []
    for filename, label in PDF_SOURCES.items():
        path = os.path.join(DOCS_DIR, filename)
        if os.path.exists(path):
            extracted = extract_chunks_from_pdf(path, label)
            all_chunks.extend(extracted)
            print(f"[compliance_engine] Indexed {len(extracted)} chunks from {filename}")
        else:
            print(f"[compliance_engine] WARNING: {path} not found, skipping.")

    if not all_chunks:
        raise FileNotFoundError("No PDF documents found to index.")

    texts      = [c["text"] for c in all_chunks]
    vectorizer = TfidfVectorizer(max_features=15000, ngram_range=(1, 2),
                                 sublinear_tf=True, stop_words="english")
    matrix     = vectorizer.fit_transform(texts)

    index = {
        "chunks"    : all_chunks,
        "vectorizer": vectorizer,
        "matrix"    : matrix,
    }
    with open(INDEX_FILE, "wb") as f:
        pickle.dump(index, f)
    print(f"[compliance_engine] Index built: {len(all_chunks)} total chunks.")
    return index


def load_or_build_index() -> dict:
    """Load existing index or build fresh one."""
    if os.path.exists(INDEX_FILE):
        with open(INDEX_FILE, "rb") as f:
            index = pickle.load(f)
        # Validate index has expected structure
        if all(k in index for k in ("chunks", "vectorizer", "matrix")):
            print(f"[compliance_engine] Loaded index: {len(index['chunks'])} chunks.")
            return index
    return build_index()


# Singleton – loaded once per process
_INDEX: dict | None = None

def get_index() -> dict:
    global _INDEX
    if _INDEX is None:
        _INDEX = load_or_build_index()
    return _INDEX


# ─────────────────────────────────────────────────────────────────────────────
# 3. Retrieve top-K relevant chunks
# ─────────────────────────────────────────────────────────────────────────────
def retrieve_chunks(query: str, k: int = TOP_K) -> list[dict]:
    """Retrieve the most relevant legal chunks for a given query."""
    index  = get_index()
    q_vec  = index["vectorizer"].transform([query])
    scores = cosine_similarity(q_vec, index["matrix"]).flatten()
    top_idx = np.argsort(scores)[::-1][:k]
    results = []
    for i in top_idx:
        if scores[i] > 0.01:          # ignore near-zero matches
            chunk = dict(index["chunks"][i])
            chunk["score"] = float(scores[i])
            results.append(chunk)
    return results


def retrieve_chunks_by_source(query: str, source_keyword: str, k: int = 8) -> list[dict]:
    """Retrieve chunks filtered to a specific source document."""
    index  = get_index()
    q_vec  = index["vectorizer"].transform([query])
    scores = cosine_similarity(q_vec, index["matrix"]).flatten()
    top_idx = np.argsort(scores)[::-1]
    results = []
    for i in top_idx:
        if scores[i] > 0.01:
            chunk = dict(index["chunks"][i])
            if source_keyword.lower() in chunk["source"].lower():
                chunk["score"] = float(scores[i])
                results.append(chunk)
                if len(results) >= k:
                    break
    return results


# ─────────────────────────────────────────────────────────────────────────────
# 4. Build compliance query string from user inputs
# ─────────────────────────────────────────────────────────────────────────────
def build_query(data: dict) -> str:
    building_type  = data.get("buildingType",  "Apartment")
    road_width     = data.get("roadWidth",     30)
    plot_size      = data.get("plotSize",      200)
    floors         = data.get("floors",        4)
    height         = data.get("buildingHeight",  "")
    total_units    = data.get("totalUnits",    10)
    parking        = data.get("parking",       True)
    zone           = data.get("zone",          "Chennai")
    corner_plot    = data.get("cornerPlot",    False)

    parts = [
        f"{building_type} building compliance Chennai CMDA TNCDRBR",
        f"road width {road_width} feet setback regulations",
        f"plot area {plot_size} sqm FSI floor space index",
        f"number of floors {floors} height restrictions multi storeyed",
        f"total units {total_units} RERA registration requirements",
        f"parking requirements {'with parking' if parking else 'without parking'}",
        f"fire safety NOC lift requirements rainwater harvesting",
        f"building approval CMDA zoning {zone}",
        f"open space reservation setback regulations corner plot {'corner plot' if corner_plot else ''}",
    ]
    if height:
        parts.append(f"building height {height} metres fire NOC lift")

    return " ".join(parts)


# ─────────────────────────────────────────────────────────────────────────────
# 5. Format retrieved chunks for prompt context
# ─────────────────────────────────────────────────────────────────────────────
def format_context(chunks: list[dict]) -> str:
    lines = []
    for i, c in enumerate(chunks, 1):
        lines.append(
            f"[CHUNK {i}] Source: {c['source']} | File: {c['file']} | Page: {c['page']}\n"
            f"{c['text']}\n"
        )
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────────────────────────
# 6. Anthropic Claude API call
# ─────────────────────────────────────────────────────────────────────────────
SYSTEM_PROMPT = """You are a senior building compliance expert for Tamil Nadu, India. 
You specialize in TNCDRBR 2019, CMDA regulations, RERA rules, GST on construction, 
fire safety norms, and Chennai building approval processes.

STRICT RULES:
- ONLY use information from the provided legal document chunks.
- If a rule is unclear or not present in the chunks, say: "Specific rule not found in retrieved documents – verify with authorities."
- NEVER invent or hallucinate law clauses, section numbers, or page numbers.
- Always cite the source and page number from the chunk metadata.
- Use simple, builder-friendly language.
- Be specific about numbers (road widths, FSI values, setback distances, heights).

You MUST respond with ONLY valid JSON (no markdown, no extra text) in this exact schema:
{
  "status": "Compliant | Partially Compliant | Non-Compliant",
  "score": <integer 0-100>,
  "summary": "<2-3 sentence plain-language project summary>",
  "rules": [
    {
      "category": "<category name>",
      "rule": "<rule description>",
      "applicable_value": "<value from law>",
      "project_value": "<value submitted>",
      "status": "Compliant | Warning | Violation"
    }
  ],
  "violations": ["<violation text>"],
  "approvals": [
    {
      "name": "<approval name>",
      "required": true,
      "reason": "<why required>"
    }
  ],
  "recommendations": ["<recommendation text>"],
  "references": [
    {
      "rule_number": "<rule/section number>",
      "section_name": "<section title>",
      "source": "<document name>",
      "page": <page number>,
      "excerpt": "<relevant quote from document>"
    }
  ],
  "disclaimer": "This AI-generated compliance check is for guidance purposes only and should be verified with licensed professionals and government authorities."
}"""


async def _call_bedrock(system: str, user: str) -> str:
    """Call Amazon Bedrock API and return raw text response."""
    messages = [{"role": "user", "content": [{"text": user}]}]
    
    response = await api.call_llm(
        model_id='qwen.qwen3-coder-30b-a3b-v1:0',
        user_messages=messages,
        user_temperature=0.3,
        user_top_p=0.9,
        user_max_tokens=4096,
        system_prompt=system
    )
    
    if "Error_In_BedrockAPI" in response:
        raise Exception(f"Bedrock API Error: {response['Error_In_BedrockAPI']}")
        
    return response.get("Answer", "").strip()


async def run_compliance_check(data: dict) -> dict:
    """Main entry point: run RAG + Bedrock compliance analysis."""
    # 1. Build search query
    query = build_query(data)

    # 2. Retrieve relevant chunks
    chunks = retrieve_chunks(query, k=TOP_K)
    context = format_context(chunks)

    # 3. Build user prompt
    building_type  = data.get("buildingType",  "Apartment")
    road_width     = data.get("roadWidth",     30)
    plot_size      = data.get("plotSize",      200)
    floors         = data.get("floors",        4)
    height         = data.get("buildingHeight", "Not specified")
    total_units    = data.get("totalUnits",    10)
    parking        = "Yes" if data.get("parking", True) else "No"
    zone           = data.get("zone",          "Chennai")
    corner_plot    = "Yes" if data.get("cornerPlot", False) else "No"

    user_prompt = f"""
PROJECT DETAILS SUBMITTED BY USER:
- Building Type      : {building_type}
- Road Width         : {road_width} ft
- Plot Size          : {plot_size} sqm
- Number of Floors   : {floors}
- Building Height    : {height} m
- Total Units        : {total_units}
- Parking Available  : {parking}
- Zone / Location    : {zone}, Tamil Nadu
- Corner Plot        : {corner_plot}

RETRIEVED LEGAL DOCUMENT CHUNKS:
{context}

Based ONLY on the legal chunks above, perform a full compliance analysis for the project details provided.
Check: road width rules, FSI/FAR, setbacks, height restrictions, parking norms, fire NOC, lift requirements, RERA registration, CMDA approval, open space, rainwater harvesting, and any other applicable regulations found in the chunks.
Return your response as valid JSON only.
"""

    # 4. Call Claude
    try:
        # 4. Call Bedrock
        raw = await _call_bedrock(SYSTEM_PROMPT, user_prompt)

        # Strip markdown fences if present
        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

        result = json.loads(raw)

        # Ensure disclaimer is always present
        result.setdefault(
            "disclaimer",
            "This AI-generated compliance check is for guidance purposes only "
            "and should be verified with licensed professionals and government authorities."
        )

        # Attach chunk metadata for transparency
        result["retrieved_chunk_count"] = len(chunks)
        return result

    except json.JSONDecodeError as e:
        return {
            "status"      : "Error",
            "score"       : 0,
            "summary"     : "Failed to parse AI response. Please try again.",
            "rules"       : [],
            "violations"  : [f"JSON parse error: {str(e)}"],
            "approvals"   : [],
            "recommendations": [],
            "references"  : [],
            "disclaimer"  : "This AI-generated compliance check is for guidance purposes only.",
            "error"       : raw[:500] if "raw" in dir() else str(e),
        }
    except Exception as e:
        return {
            "status"      : "Error",
            "score"       : 0,
            "summary"     : f"Service error: {str(e)}",
            "rules"       : [],
            "violations"  : [],
            "approvals"   : [],
            "recommendations": [],
            "references"  : [],
            "disclaimer"  : "This AI-generated compliance check is for guidance purposes only.",
            "error"       : str(e),
        }


# ─────────────────────────────────────────────────────────────────────────────
# 7. Legal document summary generator (per-act, input-driven)
# ─────────────────────────────────────────────────────────────────────────────

LEGAL_DOC_SYSTEM = """You are a senior legal compliance expert for Tamil Nadu, India specializing in construction law.
Your task is to generate a structured legal document summary for a specific act/regulation based on the user's project details and retrieved legal chunks.

STRICT RULES:
- ONLY use information from the provided legal document chunks.
- NEVER hallucinate section numbers, clauses, or page numbers.
- Always cite the exact source and page from the chunk metadata.
- Be specific with numbers, thresholds, and deadlines.
- Use plain builder-friendly language.

Respond with ONLY valid JSON (no markdown) in this exact schema:
{
  "act_name": "<full name of the act>",
  "applicability": "<one sentence: does this act apply to the project and why>",
  "applies": true,
  "key_provisions": [
    {
      "section": "<section/rule number>",
      "title": "<provision title>",
      "requirement": "<what is required>",
      "project_impact": "<how this specifically affects the user's project>",
      "page": <page number from chunk>,
      "source": "<document name>"
    }
  ],
  "obligations": ["<specific obligation for this project>"],
  "deadlines": ["<deadline or timeline requirement>"],
  "penalties": ["<penalty for non-compliance>"],
  "checklist": [
    {"item": "<action item>", "status": "Required | Optional | Not Applicable"}
  ]
}"""


async def generate_legal_doc_summary(act_key: str, data: dict) -> dict:
    """
    Generate a legal document summary for a specific act based on project inputs.
    act_key: 'cmda', 'rera', 'income_tax', 'gst'
    """
    act_configs = {
        "cmda": {
            "source_keyword": "TNCDRBR",
            "query_extra": "CMDA TNCDRBR building approval setback FSI road width parking",
            "act_label": "CMDA / TNCDRBR 2019 (Tamil Nadu Combined Development and Building Rules)"
        },
        "rera": {
            "source_keyword": "RERA",
            "query_extra": "RERA registration escrow account promoter obligations homebuyer rights",
            "act_label": "RERA – Real Estate (Regulation and Development) Act 2016"
        },
        "income_tax": {
            "source_keyword": "Income Tax",
            "query_extra": "income tax section 45 capital gains JDA joint development agreement TDS",
            "act_label": "Income Tax Act 2025 (as amended by Finance Act 2026)"
        },
        "gst": {
            "source_keyword": "GST",
            "query_extra": "GST construction residential commercial tax rate ITC input tax credit",
            "act_label": "GST – Central Goods and Services Tax (CGST) Rules 2017"
        },
    }

    if act_key not in act_configs:
        return {"error": f"Unknown act key: {act_key}"}

    cfg = act_configs[act_key]
    base_query = build_query(data)
    full_query = base_query + " " + cfg["query_extra"]

    chunks = retrieve_chunks_by_source(full_query, cfg["source_keyword"], k=10)
    if not chunks:
        # Fallback: retrieve from any source
        chunks = retrieve_chunks(full_query, k=8)

    context = format_context(chunks)

    building_type  = data.get("buildingType",  "Apartment")
    road_width     = data.get("roadWidth",     30)
    plot_size      = data.get("plotSize",      200)
    floors         = data.get("floors",        4)
    height         = data.get("buildingHeight", "Not specified")
    total_units    = data.get("totalUnits",    10)
    parking        = "Yes" if data.get("parking", True) else "No"
    zone           = data.get("zone",          "Chennai")
    corner_plot    = "Yes" if data.get("cornerPlot", False) else "No"

    user_prompt = f"""
ACT TO ANALYSE: {cfg["act_label"]}

PROJECT DETAILS:
- Building Type      : {building_type}
- Road Width         : {road_width} ft
- Plot Size          : {plot_size} sqm
- Number of Floors   : {floors}
- Building Height    : {height} m
- Total Units        : {total_units}
- Parking Available  : {parking}
- Zone / Location    : {zone}, Tamil Nadu
- Corner Plot        : {corner_plot}

RETRIEVED LEGAL CHUNKS FROM {cfg["act_label"]}:
{context}

Based ONLY on the chunks above, generate a complete legal compliance summary for this specific act as it applies to this project.
Include all relevant sections, obligations, deadlines, penalties, and a checklist.
Return valid JSON only.
"""

    try:
        raw = await _call_bedrock(LEGAL_DOC_SYSTEM, user_prompt)

        if raw.startswith("```"):
            raw = raw.split("\n", 1)[-1].rsplit("```", 1)[0].strip()

        result = json.loads(raw)
        result["act_key"] = act_key
        return result

    except json.JSONDecodeError as e:
        return {
            "act_key"      : act_key,
            "act_name"     : cfg["act_label"],
            "applicability": "Unable to parse response.",
            "applies"      : False,
            "key_provisions": [],
            "obligations"  : [],
            "deadlines"    : [],
            "penalties"    : [],
            "checklist"    : [],
            "error"        : str(e),
        }
    except Exception as e:
        return {
            "act_key"      : act_key,
            "act_name"     : cfg["act_label"],
            "applicability": f"Service error: {str(e)}",
            "applies"      : False,
            "key_provisions": [],
            "obligations"  : [],
            "deadlines"    : [],
            "penalties"    : [],
            "checklist"    : [],
            "error"        : str(e),
        }


# ─────────────────────────────────────────────────────────────────────────────
# CLI: rebuild index
# ─────────────────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "build-index":
        if os.path.exists(INDEX_FILE):
            os.remove(INDEX_FILE)
        build_index()
        print("Done.")
