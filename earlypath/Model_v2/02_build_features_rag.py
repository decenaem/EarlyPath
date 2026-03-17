"""
02_build_features.py  [RAG-enhanced version]
─────────────────────────────────────────────
Extract LOS from discharge summary text, compute the 4-dimension DPQ Score,
and build the proxy ALC label.

Input:  data/features_raw.pkl
Output: data/features_full.pkl

══════════════════════════════════════════════════════════════════════════
修改清单（对比原始 02_build_features.py）：

  [FIX-1]  第153-160行: 列名修复
           原始: 检查 "discharge_text" → 实际列名是 "discharge_summary"
           修复: 优先检查 "discharge_summary"，其余逻辑不变

  [RAG-1]  第9行: 新增import
           新增: from 02b_rag_dpq_scorer import compute_dpq_hybrid

  [RAG-2]  第173-182行: compute_dpq() 调用替换为 compute_dpq_hybrid()
           原始调用:
               compute_dpq(row[text_col], row[icd_col])
           新调用:
               compute_dpq_hybrid(
                   text=row[text_col],
                   icd9_count=row["dx_count"],
                   admission_dx=str(row.get("admission_diagnosis", "")),
                   age=int(row.get("age", 0)),
                   rag_weight=0.7,
               )
           新增参数说明：
               admission_dx — 给LLM提供疾病上下文，使评分更准确
               age          — 评估安置计划是否与年龄复杂度匹配
               rag_weight   — 0.7: 70%RAG语义分 + 30%正则结构分

  [RAG-3]  其余所有代码：完全不变
           LOS提取逻辑   — 不变
           ALC label构建 — 不变
           文件IO         — 不变
           FEATURE_NAMES  — 不变（03_train_models.py无需修改）

  新增输出列（兼容，不破坏现有pipeline）：
           dpq_method      — "hybrid" / "rag" / "regex_fallback"
           dpq_regex_score — 原始正则总分（用于对比分析）
           dpq_rag_score   — RAG原始总分（用于对比分析）

为什么这样修改（数据依据）：
  天花板效应（原始数据分析结果）：
    dpq_followup: 59.4%患者满分(15分), 与ALC相关性 r=0.004 (p=0.886) → 无区分力
    dpq_dest:     14.9%患者满分(10分), 与ALC相关性 r=0.017 (p=0.459) → 无区分力
  验证：同样dpq_followup=15的1187名患者，ALC风险从2%到99%均匀分布
  根因：正则只检测关键词存在(结构)，无法评估内容质量
  RAG解决：用Claude对比高质量参考摘要，按0-25全量程评分
══════════════════════════════════════════════════════════════════════════
"""

from __future__ import annotations

import os
import re
import pickle
import numpy as np
import pandas as pd
from datetime import datetime
from sklearn.linear_model import LinearRegression

# [RAG-1] 新增：导入RAG DPQ评分模块
from rag_dpq_scorer import compute_dpq_hybrid

# ─── paths ────────────────────────────────────────────────────────────────────
BASE_DIR    = os.path.dirname(__file__)
DATA_DIR    = os.path.join(BASE_DIR, "data")
INPUT_PKL   = os.path.join(DATA_DIR, "features_raw.pkl")
OUTPUT_PKL  = os.path.join(DATA_DIR, "features_full.pkl")

ALC_PERCENTILE = 70


# ─── LOS extraction ── 原始代码，完全不变 ─────────────────────────────────────
DATE_RE = re.compile(r"\[\*\*(\d{4}-\d{1,2}-\d{1,2})\*\*\]")


def extract_los_from_text(text: str) -> float | None:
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
    X    = df[feature_cols].fillna(df[feature_cols].median())
    y    = df["actual_los"].fillna(df["actual_los"].median())
    mask = y.notna() & X.notna().all(axis=1)
    model = LinearRegression()
    model.fit(X[mask], y[mask])
    return np.maximum(0, model.predict(X))


# ─── main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("Step 2 — Build Features  (LOS · DPQ[RAG] · Proxy ALC)")
    print("=" * 60)

    print("\n[1/4] Loading features_raw ...")
    df = pd.read_pickle(INPUT_PKL)
    print(f"  {len(df):,} admissions loaded")

    # ── LOS ──────────────────────────────────────────────────────────────────
    print("\n[2/4] Extracting actual LOS from discharge text ...")

    # [FIX-1] 列名修复：原始检查 "discharge_text"，实际列名是 "discharge_summary"
    if "discharge_summary" in df.columns:
        text_col = "discharge_summary"
    elif "discharge_text" in df.columns:
        text_col = "discharge_text"
    else:
        text_col = None

    if text_col:
        df["actual_los"] = df[text_col].apply(extract_los_from_text)
    elif "los" in df.columns:
        df["actual_los"] = pd.to_numeric(df["los"], errors="coerce")
    else:
        raise KeyError("Need 'discharge_summary', 'discharge_text', or 'los' column")

    n_missing_los = df["actual_los"].isna().sum()
    print(f"  LOS extracted for {len(df) - n_missing_los:,} admissions "
          f"({n_missing_los:,} missing → median imputed)")
    df["actual_los"] = df["actual_los"].fillna(df["actual_los"].median())

    # ── DPQ ── [RAG-2] 替换 compute_dpq() → compute_dpq_hybrid() ─────────────
    print("\n[3/4] Computing RAG-enhanced DPQ scores ...")
    print("  Mode: hybrid (70% RAG semantic + 30% regex structural)")

    if text_col:
        dpq_rows = [
            # ── 原始调用（已注释） ──────────────────────────────────────────
            # compute_dpq(row[text_col], row["dx_count"])
            #
            # ── [RAG-2] 新调用 ──────────────────────────────────────────────
            # 新增 admission_dx 和 age 参数，让LLM有疾病上下文
            # rag_weight=0.7: 70%RAG语义分 + 30%正则结构分
            compute_dpq_hybrid(
                text         = row[text_col],
                icd9_count   = row["dx_count"],
                admission_dx = str(row.get("admission_diagnosis", "")),
                age          = int(row.get("age", 0)),
                rag_weight   = 0.7,
            )
            for _, row in df.iterrows()
        ]
    else:
        print("  WARNING: no discharge text column — DPQ set to 0")
        dpq_rows = [
            {
                "dpq_dx": 0, "dpq_med": 0, "dpq_followup": 0, "dpq_dest": 0,
                "dpq_score": 0, "dpq_method": "no_text",
            }
        ] * len(df)

    dpq_df = pd.DataFrame(dpq_rows, index=df.index)
    df = pd.concat([df, dpq_df], axis=1)

    print(f"  DPQ mean ± std : {df['dpq_score'].mean():.1f} ± {df['dpq_score'].std():.1f}")
    
    # 对比正则 vs RAG（如果混合模式下两列都存在）
    if "dpq_regex_score" in df.columns and "dpq_rag_score" in df.columns:
        print(f"  Regex DPQ mean : {df['dpq_regex_score'].mean():.1f}")
        print(f"  RAG DPQ mean   : {df['dpq_rag_score'].mean():.1f}")
        print(f"  Method distribution:\n{df['dpq_method'].value_counts().to_string()}")

    # ── Proxy ALC ── 原始代码，完全不变 ──────────────────────────────────────
    print("\n[4/4] Building proxy ALC label ...")
    acuity_features = ["age", "dx_count", "abnormal_labs", "creatinine", "inr",
                        "sodium", "hemoglobin", "wbc"]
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
