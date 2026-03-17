"""
01_load_data.py  (FIXED)
────────────────────────
Fixes vs original:
  [F1] lab_dict uses 'lab_name' not 'label'
  [F2] labs uses 'value' not 'valuenum' → coerce to numeric
  [F3] clinical_cases file is clinical_cases_csv.gz, discharge col is 'discharge_summary'
  [F4] lab_dict file is lab_dictionary_csv.gz
  [F5] itemid-based lookup instead of label string matching

Output: data/features_raw.pkl
"""

import os, re, pickle
import numpy as np
import pandas as pd

# ── paths ──────────────────────────────────────────────────────────────────────
BASE_DIR   = os.path.dirname(__file__)
DATA_DIR   = os.path.join(BASE_DIR, "data")
PROJECT_DIR = os.path.abspath(os.path.join(BASE_DIR, ".."))
SRC_DIR    = os.path.join(PROJECT_DIR, "data")
OUTPUT_PKL = os.path.join(DATA_DIR, "features_raw.pkl")
os.makedirs(DATA_DIR, exist_ok=True)

# [F5] itemid → our column name  (no label string matching needed)
LAB_ITEMIDS = {
    50912: "creatinine",    # Creatinine (serum, blood)
    50983: "sodium",        # Sodium
    50811: "hemoglobin",    # Hemoglobin
    51301: "wbc",           # White Blood Cells
    51237: "inr",           # INR(PT)
}

LAB_RANGES = {
    "creatinine": (0.5,  1.2),
    "inr":        (0.8,  1.2),
    "sodium":     (135,  145),
    "hemoglobin": (12.0, 17.5),
    "wbc":        (4.5,  11.0),
}


def load_csv(*filenames: str) -> pd.DataFrame:
    path = None
    chosen = None
    for filename in filenames:
        candidate = os.path.join(SRC_DIR, filename)
        if os.path.exists(candidate):
            path = candidate
            chosen = filename
            break
    if path is None:
        raise FileNotFoundError(f"None of these files were found in {SRC_DIR}: {filenames}")

    print(f"  Loading {chosen} ...", end=" ")
    df = pd.read_csv(path, low_memory=False)
    df.columns = df.columns.str.lower().str.strip()
    print(f"{len(df):,} rows  |  cols: {list(df.columns)}")
    return df


def latest_lab_values(labs: pd.DataFrame, hadm_ids) -> pd.DataFrame:
    """Extract most-recent value per target lab per admission."""
    # [F2] 'value' column, coerce to numeric
    labs = labs[labs["itemid"].isin(LAB_ITEMIDS)].copy()
    labs["valuenum"] = pd.to_numeric(labs["value"], errors="coerce")
    labs = labs.dropna(subset=["valuenum", "charttime"])
    labs["charttime"] = pd.to_datetime(labs["charttime"], errors="coerce")
    labs["lab_col"] = labs["itemid"].map(LAB_ITEMIDS)

    latest = (
        labs.sort_values("charttime")
            .groupby(["hadm_id", "lab_col"])["valuenum"]
            .last()
            .unstack("lab_col")
    )
    return latest.reindex(hadm_ids)


def count_abnormal(row: pd.Series) -> int:
    n = 0
    for col, (lo, hi) in LAB_RANGES.items():
        v = row.get(col)
        if pd.notna(v) and (v < lo or v > hi):
            n += 1
    return n


def icd9_category(code: str) -> str:
    code = str(code).strip()
    if not code or code[0].upper() in ("E", "V"):
        return "External / Supplementary"
    try:
        n = int(re.sub(r"\D.*", "", code))
    except ValueError:
        return "Other"
    if   n < 140:  return "Infectious Disease"
    elif n < 240:  return "Neoplasm"
    elif n < 280:  return "Endocrine / Metabolic"
    elif n < 290:  return "Blood"
    elif n < 320:  return "Mental / Neurological"
    elif n < 390:  return "Nervous System"
    elif n < 460:  return "Circulatory"
    elif n < 520:  return "Respiratory"
    elif n < 580:  return "Digestive"
    elif n < 630:  return "Genitourinary"
    elif n < 680:  return "Musculoskeletal"
    elif n < 740:  return "Skin"
    elif n < 760:  return "Congenital"
    elif n < 800:  return "Perinatal"
    elif n < 1000: return "Injury / Poisoning"
    return "Other"


def compute_dx_features(diagnoses: pd.DataFrame) -> pd.DataFrame:
    dx_count = diagnoses.groupby("hadm_id")["icd9_code"].nunique().rename("dx_count")
    primary  = diagnoses[diagnoses["seq_num"] == 1].set_index("hadm_id")["icd9_code"]
    dx_cat   = primary.map(lambda c: icd9_category(str(c))).rename("dx_category")
    return pd.concat([dx_count, dx_cat], axis=1)


def main():
    print("=" * 60)
    print("Step 1 — Load Data & Compute Lab / DX Features")
    print("=" * 60)

    print("\n[1/5] Loading raw CSVs ...")
    # [F3] correct filenames
    cases     = load_csv("clinical_cases_csv.gz", "clinical_cases.csv.gz", "clinical_cases.csv")
    diagnoses = load_csv("diagnoses_subset_csv.gz")
    labs      = load_csv("labs_subset_csv.gz")
    # [F4] correct lab dictionary filename, [F1] uses 'lab_name'
    lab_dict  = load_csv("lab_dictionary_csv.gz", "lab_dictionary.csv.gz", "lab_dictionary.csv")
    print(f"  lab_dict columns confirmed: {list(lab_dict.columns)}")

    print("\n[2/5] Aligning admissions ...")
    hadm_ids  = cases["hadm_id"].dropna().astype(int)
    cases     = cases[cases["hadm_id"].isin(hadm_ids)].copy()
    diagnoses = diagnoses[diagnoses["hadm_id"].isin(hadm_ids)].copy()
    labs      = labs[labs["hadm_id"].isin(hadm_ids)].copy()
    print(f"  Cohort size: {len(hadm_ids):,} admissions")

    print("\n[3/5] Extracting latest lab values ...")
    lab_features = latest_lab_values(labs, hadm_ids)
    print(f"  Lab coverage: {lab_features.notna().mean().round(2).to_dict()}")
    lab_features = lab_features.fillna(lab_features.median())

    print("\n[4/5] Counting abnormal labs ...")
    lab_features["abnormal_labs"] = lab_features.apply(count_abnormal, axis=1)

    print("\n[5/5] Computing diagnosis features ...")
    dx_features = compute_dx_features(diagnoses)

    print("\n  Merging all features ...")
    merged = (
        cases.set_index("hadm_id")
             .join(lab_features,  how="left")
             .join(dx_features,   how="left")
             .reset_index()
    )
    merged["dx_count"]    = merged["dx_count"].fillna(0).astype(int)
    merged["dx_category"] = merged["dx_category"].fillna("Other")

    # [F3] confirm discharge col
    discharge_col = "discharge_summary" if "discharge_summary" in merged.columns else None
    print(f"  Discharge text column: '{discharge_col}'")

    merged.to_pickle(OUTPUT_PKL)
    print(f"\n✓  Saved {len(merged):,} rows → {OUTPUT_PKL}")
    print(f"   Columns ({len(merged.columns)}): {list(merged.columns)}")


if __name__ == "__main__":
    main()
