"""
03_train_models.py  (FIXED)
────────────────────────────
Changes vs original:
  [F1] Output paths use BASE_DIR (no assumption about parent dir structure)
  [F2] dpq_med added to FEATURE_NAMES (was excluded despite p<0.001 significance)
  [F3] use_label_encoder param removed (deprecated in newer xgboost)
  [F4] Saves alc_classifier.pkl / alc_regressor.pkl (match original spec)

Input:  data/features_full.pkl
Output: models/alc_classifier.pkl
        models/alc_regressor.pkl
        models/shap_explainer.pkl
        models/label_encoder.pkl
        models/meta.json
        data/features_scored.pkl
"""

import os, json, pickle, warnings
import numpy as np
import pandas as pd
from sklearn.model_selection import StratifiedKFold, KFold, cross_val_score
from sklearn.preprocessing import LabelEncoder
from sklearn.metrics import roc_auc_score
import xgboost as xgb
import shap
from scipy import stats

warnings.filterwarnings("ignore")

BASE_DIR   = os.path.dirname(__file__)
DATA_DIR   = os.path.join(BASE_DIR, "data")
MODEL_DIR  = os.path.join(BASE_DIR, "models")
INPUT_PKL  = os.path.join(DATA_DIR, "features_full.pkl")
os.makedirs(MODEL_DIR, exist_ok=True)

# [F2] dpq_med added — statistically significant (p<0.001), previously excluded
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
    "dpq_med",        # [F2] NEW — was p<0.001 but excluded from original
    "dpq_followup",
    "dpq_dest",
]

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
)


def prepare_X(df: pd.DataFrame, le: LabelEncoder) -> pd.DataFrame:
    df = df.copy()
    if "dx_category" in df.columns:
        df["dx_category_encoded"] = le.transform(df["dx_category"].fillna("Other"))
    X = df[FEATURE_NAMES].fillna(df[FEATURE_NAMES].median())
    return X


def cv_auc(model, X, y, n_splits=5):
    cv = StratifiedKFold(n_splits=n_splits, shuffle=True, random_state=42)
    scores = cross_val_score(model, X, y, cv=cv, scoring="roc_auc", n_jobs=-1)
    return float(scores.mean()), float(scores.std())


def cv_r2(model, X, y, n_splits=5):
    cv = KFold(n_splits=n_splits, shuffle=True, random_state=42)
    scores = cross_val_score(model, X, y, cv=cv, scoring="r2", n_jobs=-1)
    return float(scores.mean()), float(scores.std())


def main():
    print("=" * 60)
    print("Step 3 — Train Models  (XGBoost Classifier + Regressor + SHAP)")
    print("=" * 60)

    print("\n[1/6] Loading features_full ...")
    df = pd.read_pickle(INPUT_PKL)
    print(f"  {len(df):,} admissions  |  {len(df.columns)} columns")

    # Verify dpq_med is present
    for col in FEATURE_NAMES:
        if col not in df.columns and col != "dx_category_encoded":
            print(f"  WARNING: '{col}' not in dataframe — will be NaN-imputed")

    print("\n[2/6] Encoding dx_category ...")
    le = LabelEncoder()
    le.fit(df["dx_category"].fillna("Other"))
    df["dx_category_encoded"] = le.transform(df["dx_category"].fillna("Other"))
    print(f"  {len(le.classes_)} categories")

    X     = prepare_X(df, le)
    y_clf = df["alc_label"].astype(int)
    y_reg = df["proxy_alc"].clip(lower=0)
    print(f"  Feature matrix: {X.shape}  |  ALC=1: {y_clf.mean():.1%}")

    print("\n  DPQ feature ranges (should be wider than regex-only):")
    for col in ["dpq_score","dpq_followup","dpq_dest","dpq_med","dpq_dx"]:
        if col in df.columns:
            print(f"    {col:20s}: [{df[col].min():.1f}, {df[col].max():.1f}]  mean={df[col].mean():.1f}")

    print("\n[3/6] Training ALC risk classifier (5-fold CV) ...")
    clf = xgb.XGBClassifier(**XGB_PARAMS)   # [F3] no use_label_encoder
    auc_mean, auc_std = cv_auc(clf, X, y_clf)
    print(f"  CV AUC : {auc_mean:.3f} ± {auc_std:.3f}")
    clf.fit(X, y_clf)
    df["alc_risk"] = (clf.predict_proba(X)[:, 1] * 100).round(1)

    print("\n[4/6] Training ALC days regressor (5-fold CV) ...")
    reg_params = {**XGB_PARAMS, "objective": "reg:squarederror"}
    reg_params.pop("eval_metric", None)
    reg = xgb.XGBRegressor(**reg_params)
    r2_mean, r2_std = cv_r2(reg, X, y_reg)
    print(f"  CV R²  : {r2_mean:.3f} ± {r2_std:.3f}")
    reg.fit(X, y_reg)
    df["pred_alc"] = reg.predict(X).clip(min=0).round(2)

    print("\n[5/6] Computing SHAP values ...")
    explainer   = shap.TreeExplainer(clf)
    shap_values = explainer.shap_values(X)
    if isinstance(shap_values, list):
        shap_values = shap_values[1]

    shap_packed = []
    X_arr = X.values
    for i in range(len(df)):
        row = []
        for j in range(len(FEATURE_NAMES)):
            row.append([j, round(float(X_arr[i, j]), 3),
                           round(float(shap_values[i, j]), 4)])
        shap_packed.append(row)
    df["shap"] = shap_packed

    shap_importance = pd.Series(
        np.abs(shap_values).mean(axis=0), index=FEATURE_NAMES
    ).sort_values(ascending=False)
    print("  Top 5 features by |SHAP|:")
    for feat, val in shap_importance.head(5).items():
        print(f"    {feat:30s}  {val:.4f}")

    # Feature importances (gain)
    gain_imp = clf.get_booster().get_score(importance_type="gain")
    print("\n  Feature importances (gain):")
    for k, v in sorted(gain_imp.items(), key=lambda x: -x[1]):
        print(f"    {k:30s}  {v:.4f}")

    r_val, p_val = stats.pearsonr(df["dpq_score"], df["proxy_alc"])
    print(f"\n  DPQ–ALC Pearson r = {r_val:.3f}  (p = {p_val:.4f})")

    print("\n[6/6] Saving models and metadata ...")
    with open(os.path.join(MODEL_DIR, "alc_classifier.pkl"),  "wb") as f: pickle.dump(clf, f)
    with open(os.path.join(MODEL_DIR, "alc_regressor.pkl"),   "wb") as f: pickle.dump(reg, f)
    with open(os.path.join(MODEL_DIR, "shap_explainer.pkl"),  "wb") as f: pickle.dump(explainer, f)
    with open(os.path.join(MODEL_DIR, "label_encoder.pkl"),   "wb") as f: pickle.dump(le, f)

    risk_bins = pd.cut(df["alc_risk"], bins=[0,40,70,100], labels=["Low","Medium","High"])
    meta = {
        "cv_auc":           round(auc_mean, 4),
        "cv_auc_std":       round(auc_std,  4),
        "cv_r2":            round(r2_mean,  4),
        "cv_r2_std":        round(r2_std,   4),
        "dpq_alc_r":        round(r_val,    4),
        "dpq_alc_p":        round(p_val,    6),
        "alc_threshold_percentile": 70,
        "feature_names":    FEATURE_NAMES,
        "n_patients":       len(df),
        "n_features":       len(FEATURE_NAMES),
        "shap_importance":  shap_importance.round(5).to_dict(),
        "risk_distribution": risk_bins.value_counts().to_dict(),
        "dpq_ranges": {
            col: {"min": float(df[col].min()), "max": float(df[col].max()), "mean": float(df[col].mean())}
            for col in ["dpq_score","dpq_followup","dpq_dest","dpq_med","dpq_dx"] if col in df.columns
        }
    }
    with open(os.path.join(MODEL_DIR, "meta.json"), "w") as f:
        json.dump(meta, f, indent=2)

    df.to_pickle(os.path.join(DATA_DIR, "features_scored.pkl"))
    print(f"\n✓  Models saved  → {MODEL_DIR}")
    print(f"✓  Scored data   → data/features_scored.pkl")
    print(f"\n{'='*60}")
    print(f"FINAL RESULTS")
    print(f"{'='*60}")
    print(f"  CV AUC  : {auc_mean:.3f} ± {auc_std:.3f}")
    print(f"  CV R²   : {r2_mean:.3f} ± {r2_std:.3f}")
    print(f"  DPQ–ALC : r={r_val:.3f}  p={p_val:.4f}")
    print(f"  Patients: {len(df):,}  |  Features: {len(FEATURE_NAMES)}")


if __name__ == "__main__":
    main()
