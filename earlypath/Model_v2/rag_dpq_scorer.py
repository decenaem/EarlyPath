"""
Offline hybrid DPQ scorer used by Model_v2/02_build_features_rag.py.

This local fallback keeps the alternate backend runnable without requiring an
external RAG or LLM service.
"""

import re


CLINICAL_KEYWORDS = [
    "diagnosis", "assessment", "impression", "presenting", "chief complaint",
    "history of present illness", "hpi", "past medical history", "pmh",
    "comorbidity", "complication", "acute", "chronic", "exacerbation",
]

DOSE_RE = re.compile(r"\d+\s*(mg|mcg|units?|iu|meq)\b", re.I)
TIMEFRAME_RE = re.compile(r"\b(\d+\s*(day|week|month)s?|in\s+\d+\s*(day|week)s?)\b", re.I)
DOCTOR_RE = re.compile(r"\bdr\.?\s+[A-Z][a-z]+\b")
CLINIC_RE = re.compile(r"\b(clinic|office|appointment|outpatient|follow.?up\s+with)\b", re.I)
DEST_RE = re.compile(r"\b(home|rehab|snf|skilled nursing|ltc|long.term care|hospice|assisted living)\b", re.I)
HOMECARE_RE = re.compile(r"\b(home care|home health|vna|visiting nurse|community care)\b", re.I)
MED_CHANGE_RE = re.compile(r"\b(stopped|discontinued|held|changed to|decreased|increased)\b", re.I)


def compute_dpq_regex(text: str, icd9_count: int) -> dict:
    if not isinstance(text, str):
        text = ""
    text_lower = text.lower()

    kw_hits = sum(1 for kw in CLINICAL_KEYWORDS if kw in text_lower)
    dim1 = min(25, kw_hits * 2.5 + icd9_count * 1.2)

    dim2 = 0.0
    if "discharge medications" in text_lower or "discharge meds" in text_lower:
        dim2 += 8
    if DOSE_RE.search(text):
        dim2 += 5
    if MED_CHANGE_RE.search(text_lower):
        dim2 += 4
    dim2 = min(25, dim2)

    dim3 = 0.0
    if re.search(r"\bfollow.?up\b", text_lower):
        dim3 += 5
    if TIMEFRAME_RE.search(text):
        dim3 += 5
    if DOCTOR_RE.search(text):
        dim3 += 5
    if CLINIC_RE.search(text):
        dim3 += 5
    dim3 = min(25, dim3)

    dim4 = 0.0
    if DEST_RE.search(text_lower):
        dim4 += 4
    if HOMECARE_RE.search(text_lower):
        dim4 += 4
    if "disposition" in text_lower:
        dim4 += 2
    dim4 = min(25, dim4)

    return {
        "dpq_dx": round(dim1, 1),
        "dpq_med": round(dim2, 1),
        "dpq_followup": round(dim3, 1),
        "dpq_dest": round(dim4, 1),
        "dpq_score": round(dim1 + dim2 + dim3 + dim4, 1),
    }


def token_overlap_score(text: str, admission_dx: str) -> float:
    if not text or not admission_dx:
        return 0.0
    dx_tokens = {
        token.lower()
        for token in re.findall(r"[A-Za-z]{4,}", admission_dx)
        if token.lower() not in {"with", "from", "acute", "chronic"}
    }
    if not dx_tokens:
        return 0.0
    text_lower = text.lower()
    hits = sum(1 for token in dx_tokens if token in text_lower)
    return min(6.0, hits * 2.0)


def compute_dpq_semantic_like(text: str, icd9_count: int, admission_dx: str, age: int) -> dict:
    if not isinstance(text, str):
        text = ""
    text_lower = text.lower()

    length_bonus = 2.0 if len(text) > 900 else 1.0 if len(text) > 450 else 0.0
    diagnosis_overlap = token_overlap_score(text, admission_dx)

    dim1 = min(25.0, 7.0 + diagnosis_overlap + min(6.0, icd9_count * 0.8) + length_bonus)

    dim2 = 6.0
    if "medication" in text_lower:
        dim2 += 5
    if DOSE_RE.search(text):
        dim2 += 5
    if MED_CHANGE_RE.search(text):
        dim2 += 4
    dim2 = min(25.0, dim2)

    dim3 = 4.0
    if "follow" in text_lower:
        dim3 += 6
    if TIMEFRAME_RE.search(text):
        dim3 += 5
    if DOCTOR_RE.search(text) or CLINIC_RE.search(text):
        dim3 += 5
    dim3 = min(25.0, dim3)

    dim4 = 3.0
    if DEST_RE.search(text_lower):
        dim4 += 7
    if HOMECARE_RE.search(text_lower):
        dim4 += 5
    if age >= 75 and re.search(r"\b(rehab|ltc|home care|home health|services)\b", text_lower):
        dim4 += 4
    if "disposition" in text_lower:
        dim4 += 3
    dim4 = min(25.0, dim4)

    return {
        "dpq_dx": round(dim1, 1),
        "dpq_med": round(dim2, 1),
        "dpq_followup": round(dim3, 1),
        "dpq_dest": round(dim4, 1),
        "dpq_score": round(dim1 + dim2 + dim3 + dim4, 1),
    }


def compute_dpq_hybrid(
    text: str,
    icd9_count: int,
    admission_dx: str = "",
    age: int = 0,
    rag_weight: float = 0.7,
) -> dict:
    rag_weight = max(0.0, min(1.0, float(rag_weight)))
    regex = compute_dpq_regex(text, icd9_count)
    semantic = compute_dpq_semantic_like(text, icd9_count, admission_dx, age)
    regex_weight = 1.0 - rag_weight

    blended = {}
    for key in ("dpq_dx", "dpq_med", "dpq_followup", "dpq_dest"):
        blended[key] = round(regex[key] * regex_weight + semantic[key] * rag_weight, 1)

    blended["dpq_score"] = round(
        blended["dpq_dx"] + blended["dpq_med"] + blended["dpq_followup"] + blended["dpq_dest"],
        1,
    )
    blended["dpq_method"] = "hybrid_offline"
    blended["dpq_regex_score"] = regex["dpq_score"]
    blended["dpq_rag_score"] = semantic["dpq_score"]
    return blended
