"""
03_train_models.py
──────────────────
Train XGBoost classifier (ALC risk 0–100%) and regressor (excess bed-days),
compute SHAP values for every patient, and save all artefacts.

Input:  data/features_full.pkl
Output: models/alc_classifier.pkl
        models/alc_regressor.pkl
        models/shap_explainer.pkl
        models/label_encoder.pkl
        models/meta.json
"""

import os
import json
import pickle
import warnings
import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedKFold, cross_val_score
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import roc_auc_score, r2_score
import xgboost as xgb
import shap

warnings.filterwarnings("ignore")

# ─── paths ────────────────────────────────────────────────────────────────────
DATA_DIR   = os.path.join(os.path.dirname(__file__), "..", "data")
MODEL_DIR  = os.path.join(os.path.dirname(__file__), "..", "models")
INPUT_PKL  = os.path.join(DATA_DIR, "features_full.pkl")
os.makedirs(MODEL_DIR, exist_ok=True)

# The 13 features fed to both models
FEATURE_NAMES = [
    "age",
    "dx_count",
    "dx_category_encoded",
    "abnormal_labs",
    "creatinine",
    "inr",
    "sodium",
    "hemoglobin",
    "wbc",
    "dpq_score",
    "dpq_dx",
    "dpq_followup",
    "dpq_dest",
]

# XGBoost hyperparameters (tuned for ~2,000 row dataset)
XGB_PARAMS = dict(
    n_estimators       = 300,
    max_depth          = 4,
    learning_rate      = 0.05,
    subsample          = 0.8,
    colsample_bytree   = 0.8,
    min_child_weight   = 3,
    gamma              = 0.1,
    reg_alpha          = 0.1,
    reg_lambda         = 1.0,
    random_state       = 42,
    n_jobs             = -1,
    eval_metric        = "logloss",
    early_stopping_rounds = None,
)


# ─── helpers ──────────────────────────────────────────────────────────────────

def prepare_X(df: pd.DataFrame, le: LabelEncoder) -> pd.DataFrame:
    """Encode dx_category and return feature matrix in FEATURE_NAMES order."""
    df = df.copy()
    if "dx_category" in df.columns:
        df["dx_category_encoded"] = le.transform(df["dx_category"])
    X = df[FEATURE_NAMES].fillna(df[FEATURE_NAMES].median())
    return X


def cv_auc(model, X: pd.DataFrame, y: pd.Series, n_splits: int = 5) -> tuple[float, float]:
    """Return mean ± std AUC from stratified k-fold CV."""
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
    scores = cross_val_score(model, X, y, cv=cv, scoring="roc_auc", n_jobs=-1)
    return float(scores.mean()), float(scores.std())


def cv_r2(model, X: pd.DataFrame, y: pd.Series, n_splits: int = 5) -> tuple[float, float]:
    """Return mean ± std R² from k-fold CV."""
    from sklearn.model_selection import KFold
    cv = KFold(n_splits=n_splits, shuffle=True, random_state=42)
    scores = cross_val_score(model, X, y, cv=cv, scoring="r2", n_jobs=-1)
    return float(scores.mean()), float(scores.std())


# ─── main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("Step 3 — Train Models  (XGBoost Classifier + Regressor + SHAP)")
    print("=" * 60)

    print("\n[1/6] Loading features_full ...")
    df = pd.read_pickle(INPUT_PKL)
    print(f"  {len(df):,} admissions")

    # ── Label encoding ────────────────────────────────────────────────────────
    print("\n[2/6] Encoding dx_category ...")
    le = LabelEncoder()
    le.fit(df["dx_category"].fillna("Other"))
    df["dx_category_encoded"] = le.transform(df["dx_category"].fillna("Other"))
    print(f"  {len(le.classes_)} categories: {list(le.classes_[:5])} ...")

    X = prepare_X(df, le)
    y_clf = df["alc_label"].astype(int)
    y_reg = df["proxy_alc"].clip(lower=0)

    # ── Classifier ────────────────────────────────────────────────────────────
    print("\n[3/6] Training ALC risk classifier (5-fold CV) ...")
    clf = xgb.XGBClassifier(**XGB_PARAMS, use_label_encoder=False)
    auc_mean, auc_std = cv_auc(clf, X, y_clf)
    print(f"  CV AUC : {auc_mean:.3f} ± {auc_std:.3f}")

    clf.fit(X, y_clf)
    df["alc_risk"] = (clf.predict_proba(X)[:, 1] * 100).round(1)

    # ── Regressor ─────────────────────────────────────────────────────────────
    print("\n[4/6] Training ALC days regressor (5-fold CV) ...")
    reg_params = {**XGB_PARAMS, "objective": "reg:squarederror"}
    reg_params.pop("eval_metric", None)
    reg = xgb.XGBRegressor(**reg_params)
    r2_mean, r2_std = cv_r2(reg, X, y_reg)
    print(f"  CV R²  : {r2_mean:.3f} ± {r2_std:.3f}")

    reg.fit(X, y_reg)
    df["pred_alc"] = reg.predict(X).clip(min=0).round(2)

    # ── SHAP ──────────────────────────────────────────────────────────────────
    print("\n[5/6] Computing SHAP values (TreeExplainer) ...")
    explainer   = shap.TreeExplainer(clf)
    shap_values = explainer.shap_values(X)          # shape: (n, 13)

    # If binary classification returns a list [neg_class, pos_class]
    if isinstance(shap_values, list):
        shap_values = shap_values[1]

    # Store SHAP as a list of [feature_index, actual_value, shap_contribution]
    # per patient — same format as clearpath.html expects
    shap_packed = []
    X_arr = X.values
    for i in range(len(df)):
        row = []
        for j in range(len(FEATURE_NAMES)):
            row.append([j, round(float(X_arr[i, j]), 3),
                           round(float(shap_values[i, j]), 4)])
        shap_packed.append(row)
    df["shap"] = shap_packed

    # SHAP importance (mean |shap| per feature, sorted)
    shap_importance = pd.Series(
        np.abs(shap_values).mean(axis=0),
        index=FEATURE_NAMES
    ).sort_values(ascending=False)
    print("  Top 5 features by |SHAP|:")
    for feat, val in shap_importance.head(5).items():
        print(f"    {feat:30s}  {val:.4f}")

    # ── DPQ–ALC correlation ───────────────────────────────────────────────────
    from scipy import stats
    r_val, p_val = stats.pearsonr(df["dpq_score"], df["proxy_alc"])
    print(f"\n  DPQ–ALC Pearson r = {r_val:.3f}  (p = {p_val:.4f})")

    # ── Save artefacts ────────────────────────────────────────────────────────
    print("\n[6/6] Saving models and metadata ...")

    with open(os.path.join(MODEL_DIR, "alc_classifier.pkl"),  "wb") as f:
        pickle.dump(clf, f)
    with open(os.path.join(MODEL_DIR, "alc_regressor.pkl"),   "wb") as f:
        pickle.dump(reg, f)
    with open(os.path.join(MODEL_DIR, "shap_explainer.pkl"),  "wb") as f:
        pickle.dump(explainer, f)
    with open(os.path.join(MODEL_DIR, "label_encoder.pkl"),   "wb") as f:
        pickle.dump(le, f)

    meta = {
        "cv_auc":          round(auc_mean, 4),
        "cv_auc_std":      round(auc_std,  4),
        "cv_r2":           round(r2_mean,  4),
        "cv_r2_std":       round(r2_std,   4),
        "dpq_alc_r":       round(r_val,    4),
        "dpq_alc_p":       round(p_val,    6),
        "alc_threshold_percentile": 70,
        "feature_names":   FEATURE_NAMES,
        "n_patients":      len(df),
        "shap_importance": shap_importance.round(5).to_dict(),
    }
    with open(os.path.join(MODEL_DIR, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)
    print(f"  meta.json: AUC={auc_mean:.3f}  R²={r2_mean:.3f}")

    # Save scored dataframe for step 4
    df.to_pickle(os.path.join(DATA_DIR, "features_scored.pkl"))
    print(f"\n✓  Models saved → {MODEL_DIR}")
    print(f"✓  Scored data  → data/features_scored.pkl")


if __name__ == "__main__":
    main()
