"""
01_load_data.py
───────────────
Load all raw MIMIC-III CSV files and compute per-admission features
from lab results and diagnosis codes.

Output: data/features_raw.pkl
"""

import os
import re
import pickle
import numpy as np
import pandas as pd

# ─── paths ────────────────────────────────────────────────────────────────────
DATA_DIR   = os.path.join(os.path.dirname(__file__), "..", "data")
OUTPUT_PKL = os.path.join(DATA_DIR, "features_raw.pkl")

# Lab test names we want to extract (MIMIC label → our column name)
LAB_TARGETS = {
    "Creatinine":        "creatinine",
    "INR(PT)":           "inr",
    "Sodium":            "sodium",
    "Hemoglobin":        "hemoglobin",
    "White Blood Cells": "wbc",
}

# Normal reference ranges used to flag abnormal results
LAB_RANGES = {
    "creatinine": (0.5,  1.2),
    "inr":        (0.8,  1.2),
    "sodium":     (135,  145),
    "hemoglobin": (12.0, 17.5),
    "wbc":        (4.5,  11.0),
}


# ─── helpers ──────────────────────────────────────────────────────────────────

def load_csv(filename: str) -> pd.DataFrame:
    """Load a CSV or gzipped CSV from the data directory."""
    path = os.path.join(DATA_DIR, filename)
    if not os.path.exists(path):
        path_gz = path if path.endswith(".gz") else path + ".gz"
        if os.path.exists(path_gz):
            path = path_gz
        else:
            raise FileNotFoundError(f"Cannot find {filename} in {DATA_DIR}")
    print(f"  Loading {os.path.basename(path)} ...", end=" ")
    df = pd.read_csv(path, low_memory=False)
    print(f"{len(df):,} rows")
    return df


def latest_lab_values(labs: pd.DataFrame, lab_dict: pd.DataFrame,
                       hadm_ids: pd.Series) -> pd.DataFrame:
    """
    For each admission extract the *most recent* value for each target lab.
    Returns a DataFrame indexed by hadm_id.
    """
    label_map = lab_dict.set_index("itemid")["label"].to_dict()
    labs = labs.copy()
    labs["label"] = labs["itemid"].map(label_map)

    labs = labs[labs["label"].isin(LAB_TARGETS.keys())].copy()
    labs["valuenum"] = pd.to_numeric(labs["valuenum"], errors="coerce")
    labs = labs.dropna(subset=["valuenum", "charttime"])
    labs["charttime"] = pd.to_datetime(labs["charttime"], errors="coerce")

    latest = (
        labs.sort_values("charttime")
            .groupby(["hadm_id", "label"])["valuenum"]
            .last()
            .unstack("label")
            .rename(columns=LAB_TARGETS)
    )
    return latest.reindex(hadm_ids)


def count_abnormal(row: pd.Series) -> int:
    """Count labs outside the normal reference range for one patient row."""
    n = 0
    for col, (lo, hi) in LAB_RANGES.items():
        v = row.get(col)
        if pd.notna(v) and (v < lo or v > hi):
            n += 1
    return n


def icd9_category(code: str) -> str:
    """Map an ICD-9 code string to a broad clinical category."""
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


def compute_dx_features(diagnoses: pd.DataFrame,
                         dx_dict: pd.DataFrame) -> pd.DataFrame:
    """
    Per admission:
      dx_count    — number of unique ICD-9 codes
      dx_category — broad clinical category of the primary diagnosis
    """
    code_map  = dx_dict.set_index("icd9_code")["short_title"].to_dict()
    dx_count  = diagnoses.groupby("hadm_id")["icd9_code"].nunique().rename("dx_count")
    primary   = diagnoses[diagnoses["seq_num"] == 1].set_index("hadm_id")["icd9_code"]
    dx_cat    = primary.map(lambda c: icd9_category(str(c))).rename("dx_category")
    return pd.concat([dx_count, dx_cat], axis=1)


# ─── main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("Step 1 — Load Data & Compute Lab / DX Features")
    print("=" * 60)

    print("\n[1/5] Loading raw CSVs ...")
    cases     = load_csv("clinical_cases.csv")
    diagnoses = load_csv("diagnoses_subset_csv.gz")
    dx_dict   = load_csv("diagnosis_dictionary_csv.gz")
    labs      = load_csv("labs_subset_csv.gz")
    lab_dict  = load_csv("lab_dictionary.csv")

    for df in [cases, diagnoses, dx_dict, labs, lab_dict]:
        df.columns = df.columns.str.lower().str.strip()

    print("\n[2/5] Aligning admissions ...")
    hadm_ids  = cases["hadm_id"].dropna().astype(int)
    cases     = cases[cases["hadm_id"].isin(hadm_ids)].copy()
    diagnoses = diagnoses[diagnoses["hadm_id"].isin(hadm_ids)].copy()
    labs      = labs[labs["hadm_id"].isin(hadm_ids)].copy()
    print(f"  Cohort size: {len(hadm_ids):,} admissions")

    print("\n[3/5] Extracting latest lab values ...")
    lab_features = latest_lab_values(labs, lab_dict, hadm_ids)
    lab_features = lab_features.fillna(lab_features.median())  # median imputation

    print("\n[4/5] Counting abnormal labs ...")
    lab_features["abnormal_labs"] = lab_features.apply(count_abnormal, axis=1)

    print("\n[5/5] Computing diagnosis features ...")
    dx_features = compute_dx_features(diagnoses, dx_dict)

    print("\n  Merging all features ...")
    merged = (
        cases.set_index("hadm_id")
             .join(lab_features,  how="left")
             .join(dx_features,   how="left")
             .reset_index()
    )
    merged["dx_count"]    = merged["dx_count"].fillna(0).astype(int)
    merged["dx_category"] = merged["dx_category"].fillna("Other")

    merged.to_pickle(OUTPUT_PKL)
    print(f"\n✓  Saved {len(merged):,} rows → {OUTPUT_PKL}")
    print(f"   Columns ({len(merged.columns)}): {list(merged.columns)}")


if __name__ == "__main__":
    main()
