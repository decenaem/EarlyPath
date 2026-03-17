"""
02_build_features.py
────────────────────
Extract LOS from discharge summary text, compute the 4-dimension DPQ Score,
and build the proxy ALC label.

Input:  data/features_raw.pkl
Output: data/features_full.pkl
"""

from __future__ import annotations

import os
import re
import pickle
import numpy as np
import pandas as pd
from datetime import datetime
from sklearn.linear_model import LinearRegression

# ─── paths ────────────────────────────────────────────────────────────────────
DATA_DIR    = os.path.join(os.path.dirname(__file__), "..", "data")
INPUT_PKL   = os.path.join(DATA_DIR, "features_raw.pkl")
OUTPUT_PKL  = os.path.join(DATA_DIR, "features_full.pkl")

# ALC proxy: label = 1 if proxy_alc >= this percentile of the cohort
ALC_PERCENTILE = 70


# ─── LOS extraction ───────────────────────────────────────────────────────────

# MIMIC de-identified date pattern: [**YYYY-M-D**]
DATE_RE = re.compile(r"\[\*\*(\d{4}-\d{1,2}-\d{1,2})\*\*\]")


def extract_los_from_text(text: str) -> float | None:
    """
    Find all de-identified dates in the discharge summary and return
    the span in days between the first and last date as actual LOS.
    Returns None if fewer than 2 dates found.
    """
    if not isinstance(text, str):
        return None
    dates = []
    for m in DATE_RE.finditer(text):
        try:
            dates.append(datetime.strptime(m.group(1), "%Y-%m-%d"))
        except ValueError:
            pass
    if len(dates) < 2:
        return None
    return (max(dates) - min(dates)).days


def predict_expected_los(df: pd.DataFrame,
                          feature_cols: list[str]) -> np.ndarray:
    """
    Fit a simple LinearRegression to estimate expected LOS from medical
    acuity features (no DPQ — those come after).  Used only to create
    the proxy ALC label.
    """
    X    = df[feature_cols].fillna(df[feature_cols].median())
    y    = df["actual_los"].fillna(df["actual_los"].median())
    mask = y.notna() & X.notna().all(axis=1)
    model = LinearRegression()
    model.fit(X[mask], y[mask])
    return np.maximum(0, model.predict(X))


# ─── DPQ scorer ───────────────────────────────────────────────────────────────

# Clinical keywords for Dimension 1
CLINICAL_KEYWORDS = [
    "diagnosis", "assessment", "impression", "presenting", "chief complaint",
    "history of present illness", "hpi", "past medical history", "pmh",
    "comorbidity", "complication", "acute", "chronic", "exacerbation",
]

DOSE_RE      = re.compile(r"\d+\s*(mg|mcg|units?|iu|meq)\b", re.I)
TIMEFRAME_RE = re.compile(r"\b(\d+\s*(day|week|month)s?|in\s+\d+\s*(day|week)s?)\b", re.I)
DOCTOR_RE    = re.compile(r"\bdr\.?\s+[A-Z][a-z]+\b")
CLINIC_RE    = re.compile(r"\b(clinic|office|appointment|outpatient|follow.?up\s+with)\b", re.I)
DEST_RE      = re.compile(r"\b(home|rehab|snf|skilled nursing|ltc|long.term care|hospice|assisted living)\b", re.I)
HOMECARE_RE  = re.compile(r"\b(home care|home health|vna|visiting nurse|community care)\b", re.I)


def compute_dpq(text: str, icd9_count: int) -> dict:
    """
    Score a discharge summary text on 4 dimensions (0–25 each, total 0–100).

    Returns dict with keys: dpq_dx, dpq_med, dpq_followup, dpq_dest, dpq_total
    """
    if not isinstance(text, str):
        text = ""
    text_lower = text.lower()

    # Dimension 1 — Diagnosis Completeness
    kw_hits = sum(1 for kw in CLINICAL_KEYWORDS if kw in text_lower)
    dim1 = min(25, kw_hits * 2.5 + icd9_count * 1.2)

    # Dimension 2 — Medication Documentation
    dim2 = 0.0
    if "discharge medications" in text_lower or "discharge meds" in text_lower:
        dim2 += 8
    if DOSE_RE.search(text):
        dim2 += 5
    if re.search(r"\b(stopped|discontinued|held|changed to)\b", text_lower):
        dim2 += 4
    dim2 = min(25, dim2)

    # Dimension 3 — Follow-up Specificity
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

    # Dimension 4 — Discharge Destination
    dim4 = 0.0
    if DEST_RE.search(text_lower):
        dim4 += 4
    if HOMECARE_RE.search(text_lower):
        dim4 += 4
    if "disposition" in text_lower:
        dim4 += 2
    dim4 = min(25, dim4)

    total = dim1 + dim2 + dim3 + dim4
    return {
        "dpq_dx":       round(dim1, 1),
        "dpq_med":      round(dim2, 1),
        "dpq_followup": round(dim3, 1),
        "dpq_dest":     round(dim4, 1),
        "dpq_score":    round(total, 1),
    }


# ─── main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("Step 2 — Build Features  (LOS · DPQ · Proxy ALC)")
    print("=" * 60)

    print("\n[1/4] Loading features_raw ...")
    df = pd.read_pickle(INPUT_PKL)
    print(f"  {len(df):,} admissions loaded")

    # ── LOS ──────────────────────────────────────────────────────────────────
    print("\n[2/4] Extracting actual LOS from discharge text ...")
    if "discharge_text" in df.columns:
        df["actual_los"] = df["discharge_text"].apply(extract_los_from_text)
    elif "los" in df.columns:
        # Fallback: dataset already has a numeric LOS column
        df["actual_los"] = pd.to_numeric(df["los"], errors="coerce")
    else:
        raise KeyError("Need 'discharge_text' or 'los' column in features_raw")

    n_missing_los = df["actual_los"].isna().sum()
    print(f"  LOS extracted for {len(df) - n_missing_los:,} admissions "
          f"({n_missing_los:,} missing → median imputed)")
    median_los = df["actual_los"].median()
    df["actual_los"] = df["actual_los"].fillna(median_los)

    # ── DPQ ──────────────────────────────────────────────────────────────────
    print("\n[3/4] Computing DPQ scores ...")
    text_col = "discharge_text" if "discharge_text" in df.columns else None
    icd_col  = "dx_count"

    if text_col:
        dpq_rows = [
            compute_dpq(row[text_col], row[icd_col])
            for _, row in df.iterrows()
        ]
    else:
        print("  WARNING: no discharge_text column — DPQ set to 0")
        dpq_rows = [
            {"dpq_dx": 0, "dpq_med": 0, "dpq_followup": 0, "dpq_dest": 0, "dpq_score": 0}
        ] * len(df)

    dpq_df = pd.DataFrame(dpq_rows, index=df.index)
    df = pd.concat([df, dpq_df], axis=1)

    print(f"  DPQ mean ± std : {df['dpq_score'].mean():.1f} ± {df['dpq_score'].std():.1f}")

    # ── Proxy ALC ─────────────────────────────────────────────────────────────
    print("\n[4/4] Building proxy ALC label ...")
    acuity_features = ["age", "dx_count", "abnormal_labs", "creatinine", "inr",
                        "sodium", "hemoglobin", "wbc"]
    # Only use columns that actually exist
    acuity_features = [c for c in acuity_features if c in df.columns]

    df["pred_los"]   = predict_expected_los(df, acuity_features)
    df["proxy_alc"]  = (df["actual_los"] - df["pred_los"]).clip(lower=0)

    threshold        = df["proxy_alc"].quantile(ALC_PERCENTILE / 100)
    df["alc_label"]  = (df["proxy_alc"] >= threshold).astype(int)

    print(f"  proxy_alc  p{ALC_PERCENTILE} threshold : {threshold:.2f} days")
    print(f"  ALC=1 prevalence : {df['alc_label'].mean():.1%}  "
          f"({df['alc_label'].sum():,} / {len(df):,})")

    df.to_pickle(OUTPUT_PKL)
    print(f"\n✓  Saved {len(df):,} rows → {OUTPUT_PKL}")


if __name__ == "__main__":
    main()
