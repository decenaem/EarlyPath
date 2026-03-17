"""
04_build_app_data.py
────────────────────
Package scored patients for the frontend.

This keeps the compact full-cohort payload used by the original UI and also
derives a smaller operational worklist plus workflow/task blueprints for the
action-oriented UI used in step 5.

Input:  data/features_scored.pkl  +  models/meta.json
Output: frontend/app_data.json
"""

import json
import math
import os
from collections import Counter

import numpy as np
import pandas as pd

# ─── paths ────────────────────────────────────────────────────────────────────
DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")
MODEL_DIR = os.path.join(os.path.dirname(__file__), "..", "models")
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
os.makedirs(FRONTEND_DIR, exist_ok=True)

INPUT_PKL = os.path.join(DATA_DIR, "features_scored.pkl")
META_JSON = os.path.join(MODEL_DIR, "meta.json")
OUTPUT_JSON = os.path.join(FRONTEND_DIR, "app_data.json")

WORKLIST_SIZE = 24
COORDINATORS = ["M. Chen", "J. Wong", "S. Martin", "A. Singh"]
ATTENDINGS = ["Dr. Patel", "Dr. Chen", "Dr. Ahmed", "Dr. Lee"]

ADMIT_DX_LABELS = [
    "CHF Exacerbation",
    "COPD Exacerbation",
    "Pneumonia",
    "Hip Fracture",
    "Stroke / TIA",
    "Sepsis",
    "Renal Failure",
    "Diabetes Complication",
    "GI Bleed",
    "Delirium / Dementia",
    "Post-Surgical Complication",
    "Urinary Tract Infection",
    "Pulmonary Embolism",
    "Liver Disease",
    "Cancer / Oncology Follow-up",
]

FEATURE_LABELS = {
    "age": "Age",
    "dx_count": "Diagnosis Count",
    "dx_category_encoded": "Diagnosis Category",
    "lab_abnormal_count": "Abnormal Labs",
    "lab_unique_tests": "Unique Lab Tests",
    "creatinine_max": "Peak Creatinine",
    "hemoglobin_min": "Min Hemoglobin",
    "inr_max": "Peak INR",
    "sodium_min": "Min Sodium",
    "bun_max": "Peak BUN",
    "abnormal_rate": "Abnormal Rate",
    "comorbidity_count": "Comorbidity Count",
    "gender_enc": "Gender",
}


# ─── helpers ──────────────────────────────────────────────────────────────────

def tier(alc_risk: float) -> str:
    if alc_risk >= 70:
        return "HIGH"
    if alc_risk >= 40:
        return "MEDIUM"
    return "LOW"


def action_risk_tier(alc_risk: float) -> str:
    if alc_risk >= 85:
        return "VERY HIGH"
    if alc_risk >= 65:
        return "HIGH"
    if alc_risk >= 35:
        return "MEDIUM"
    return "LOW"


def dpq_class(dpq_score: float) -> str:
    if dpq_score >= 65:
        return "H"
    if dpq_score >= 40:
        return "M"
    return "L"


def safe(v):
    """Convert numpy types / NaN to JSON-safe Python scalars."""
    if isinstance(v, float) and math.isnan(v):
        return None
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (np.floating,)):
        return round(float(v), 3)
    return v


def value_or(row: pd.Series, key: str, default):
    value = row.get(key, default)
    if value is None:
        return default
    try:
        if pd.isna(value):
            return default
    except Exception:
        pass
    return value


def round_num(value, digits: int = 1) -> float:
    return round(float(value), digits)


def case_id(case_num: int) -> str:
    return f"CASE_{case_num:05d}"


def color_for_score(score: float) -> str:
    if score >= 18:
        return "#16a34a"
    if score >= 12:
        return "#d97706"
    return "#dc2626"


def summarize_feature_name(raw_name: str) -> str:
    return FEATURE_LABELS.get(raw_name, raw_name.replace("_", " ").title())


def format_feature_value(value) -> str:
    value = safe(value)
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:.2f}".rstrip("0").rstrip(".")
    return str(value)


def format_shap_entries(shap_values, feature_names: list[str]) -> list[dict]:
    entries = []
    for packed in shap_values or []:
        if not isinstance(packed, (list, tuple)) or len(packed) != 3:
            continue
        feat_idx, feat_value, contribution = packed
        try:
            feat_idx = int(feat_idx)
            contribution = float(contribution)
        except Exception:
            continue
        raw_name = feature_names[feat_idx] if 0 <= feat_idx < len(feature_names) else f"feature_{feat_idx}"
        entries.append(
            {
                "f": f"{summarize_feature_name(raw_name)} ({format_feature_value(feat_value)})",
                "v": round(contribution, 3),
                "dir": 1 if contribution >= 0 else -1,
            }
        )
    entries.sort(key=lambda item: abs(item["v"]), reverse=True)
    return entries[:6]


def infer_comorbidities(row: pd.Series) -> int:
    raw = value_or(row, "comorbidities", None)
    if raw is not None:
        return int(raw)
    dx_count = int(value_or(row, "dx_count", 0))
    return max(0, dx_count - 1)


def infer_destination(alc_risk: float, age: int, dx_cat: str, creatinine: float, dpq: float) -> str:
    dx_cat = (dx_cat or "Other").lower()
    if alc_risk >= 85:
        return "LTC / Rehab" if age >= 75 or creatinine >= 1.8 else "Rehab Facility"
    if alc_risk >= 65:
        if "resp" in dx_cat or "card" in dx_cat or creatinine >= 1.5:
            return "Home with VNA"
        return "Rehab Facility"
    if alc_risk >= 35:
        if dpq < 55 or "neuro" in dx_cat:
            return "Home with Services"
        return "Home with Follow-up"
    return "Home"


def estimate_current_day(
    risk_tier: str,
    predicted_dest: str,
    dpq: float,
    comorbidity_count: int,
    abnormal_labs: int,
    creatinine: float,
    inr: float,
) -> int:
    """Estimate a plausible current hospital day for the operational UI."""
    day = {
        "VERY HIGH": 5,
        "HIGH": 4,
        "MEDIUM": 3,
        "LOW": 2,
    }.get(risk_tier, 3)

    if any(token in predicted_dest for token in ("LTC", "Rehab", "Psychiatry")):
        day += 2
    elif any(token in predicted_dest for token in ("VNA", "Services", "OH@H")):
        day += 1

    if dpq < 50:
        day += 1
    if comorbidity_count >= 8:
        day += 1
    if abnormal_labs >= 2:
        day += 1
    if creatinine >= 1.7 or inr >= 1.3:
        day += 1

    return max(2, min(day, 12))


def estimate_edd_days_remaining(patient: dict, workflow: dict) -> tuple[int, str]:
    """Estimate how many days remain until an operationally realistic EDD."""
    predicted_dest = patient["predicted_dest"]
    risk_tier = patient["risk_tier"]
    readiness = workflow.get("readiness", "PARTIAL")
    tasks = workflow.get("tasks", [])
    open_tasks = [task for task in tasks if task["status"] != "done"]
    overdue_tasks = [
        task for task in open_tasks if task.get("alert") == "Overdue" or task.get("escalated")
    ]
    unassigned_tasks = [task for task in open_tasks if task.get("owner") == "Unassigned"]

    if any(token in predicted_dest for token in ("LTC", "Rehab", "Psychiatry")):
        days_remaining = 4
        rationale = "post-acute placement / transfer pathway"
    elif any(token in predicted_dest for token in ("VNA", "Services", "OH@H")):
        days_remaining = 2
        rationale = "community services coordination"
    elif "Home" in predicted_dest:
        days_remaining = 1
        rationale = "home discharge path"
    else:
        days_remaining = 2
        rationale = "general discharge planning"

    if risk_tier == "VERY HIGH":
        days_remaining += 2
    elif risk_tier == "HIGH":
        days_remaining += 1
    elif risk_tier == "MEDIUM" and patient["dpq"] < 55:
        days_remaining += 1

    if readiness == "LOW":
        days_remaining += 2
    elif readiness == "PARTIAL":
        days_remaining += 1

    days_remaining += min(2, len(overdue_tasks))
    if len(unassigned_tasks) >= 2:
        days_remaining += 1
    if len(open_tasks) <= 1 and readiness == "READY":
        days_remaining -= 1

    days_remaining = max(1, min(days_remaining, 10))
    return days_remaining, rationale


def build_dpq_dims(row: pd.Series, dpq_score: float) -> list[dict]:
    dims = [
        ("Diagnosis Completeness", value_or(row, "dpq_dx", round(dpq_score * 0.28, 1))),
        ("Medication Delta Documented", value_or(row, "dpq_med", round(dpq_score * 0.24, 1))),
        ("Follow-up Specificity", value_or(row, "dpq_followup", round(dpq_score * 0.26, 1))),
        ("Discharge Destination Logic", value_or(row, "dpq_dest", round(dpq_score * 0.22, 1))),
    ]
    return [
        {"name": name, "score": round_num(score, 1), "max": 25, "color": color_for_score(float(score))}
        for name, score in dims
    ]


def build_barriers(predicted_dest: str, dpq_dims: list[dict], abnormal_labs: int, creatinine: float, inr: float) -> list[str]:
    barriers = []
    weakest_dims = sorted(dpq_dims, key=lambda dim: dim["score"])[:2]
    barriers.extend(f"{dim['name']} gap" for dim in weakest_dims if dim["score"] < 18)
    if "LTC" in predicted_dest or "Rehab" in predicted_dest:
        barriers.append("Post-acute placement coordination")
    if "Home" in predicted_dest and ("VNA" in predicted_dest or "Services" in predicted_dest):
        barriers.append("Home services confirmation")
    if creatinine >= 1.7:
        barriers.append("Renal monitoring plan")
    if inr >= 1.3:
        barriers.append("Anticoagulation / INR follow-up")
    if abnormal_labs >= 12:
        barriers.append("Unresolved abnormal lab burden")
    if not barriers:
        barriers.append("Final discharge readiness check")
    return list(dict.fromkeys(barriers))[:3]


def build_flags(predicted_dest: str, dpq_dims: list[dict], abnormal_labs: int, creatinine: float, inr: float) -> list[str]:
    flags = []
    lowest_dim = min(dpq_dims, key=lambda dim: dim["score"])
    if lowest_dim["score"] < 14:
        flags.append(
            f"{lowest_dim['name']} remains weak ({lowest_dim['score']}/25); verify the discharge note covers this explicitly."
        )
    if abnormal_labs >= 10:
        flags.append(
            f"{abnormal_labs} abnormal labs are still carried in the chart context; confirm which results need outpatient follow-up."
        )
    if creatinine >= 1.7:
        flags.append(
            f"Creatinine is {creatinine:.2f}; discharge instructions should include repeat renal labs and escalation guidance."
        )
    if inr >= 1.3:
        flags.append(
            f"INR is {inr:.2f}; ensure anticoagulation timing and first follow-up draw are documented."
        )
    if "Home" in predicted_dest and "Services" not in predicted_dest and "VNA" not in predicted_dest:
        flags.append("Home disposition appears likely; verify that no community support referral is missing.")
    return flags[:3]


def build_followup_text(predicted_dest: str, creatinine: float, inr: float, abnormal_labs: int) -> str:
    items = ["PCP follow-up within 1-2 weeks"]
    if "Home" in predicted_dest and ("VNA" in predicted_dest or "Services" in predicted_dest):
        items.append("Community services handoff before discharge")
    if "Rehab" in predicted_dest or "LTC" in predicted_dest:
        items.append("Placement / receiving-site confirmation")
    if creatinine >= 1.7:
        items.append("Repeat renal panel after discharge")
    if inr >= 1.3:
        items.append("INR monitoring plan")
    if abnormal_labs >= 12:
        items.append("Outstanding lab review")
    return " · ".join(items[:4])


def build_red_flags(creatinine: float, inr: float, abnormal_labs: int) -> str:
    flags = []
    if creatinine >= 1.7:
        flags.append("worsening renal function or poor oral intake")
    if inr >= 1.3:
        flags.append("bleeding, bruising, or missed anticoagulation follow-up")
    if abnormal_labs >= 12:
        flags.append("new symptoms tied to unresolved lab abnormalities")
    if not flags:
        flags.append("unexpected worsening after discharge")
    return "Suggested escalation triggers: " + " · ".join(flags[:3])


def build_brief(patient: dict, abnormal_labs: int, creatinine: float, inr: float) -> dict:
    return {
        "primary_dx": patient["admission_dx"],
        "secondary_dx": f"{patient['dx_category']} profile with {patient['comorbidity_count']} documented comorbidities.",
        "meds_new": "Suggested medication reconciliation before final sign-off.",
        "meds_stop": "Suggested review of home medications that may conflict with current renal / bleeding risk.",
        "meds_changed": f"Suggested monitoring intensity based on current risk profile (ALC {patient['alc_risk']}%, DPQ {patient['dpq']}/100).",
        "followup": build_followup_text(patient["predicted_dest"], creatinine, inr, abnormal_labs),
        "red_flags": build_red_flags(creatinine, inr, abnormal_labs),
        "destination": patient["predicted_dest"],
        "confidence": int(max(55, min(96, round(58 + patient["dpq"] * 0.25 + (100 - patient["alc_risk"]) * 0.12)))),
    }


def task_cta(role: str) -> str:
    return {
        "Social Work": "Suggested SW review",
        "OH@H / Discharge Planner": "Suggested atHome referral",
        "Physician / Specialist": "Suggested review",
        "Allied Health": "Suggested consult",
        "Bedside Nurse": "Suggested RN follow-up",
        "Discharge Planner": "Suggested review",
    }.get(role, "View suggestion")


def make_task(
    title: str,
    sub: str,
    role: str,
    risk_tier: str,
    task_index: int,
    owner: str,
) -> dict:
    if risk_tier == "VERY HIGH":
        default_hours = [4, 12, 24, 48]
    elif risk_tier == "HIGH":
        default_hours = [4, 24, 48, 72]
    elif risk_tier == "MEDIUM":
        default_hours = [24, 48, 72, 96]
    else:
        default_hours = [48, 72, 96, 120]
    sla_hours = default_hours[min(task_index, len(default_hours) - 1)]

    if risk_tier == "LOW":
        status = "doing" if task_index == 0 else "done"
    elif risk_tier == "MEDIUM":
        status = "doing" if task_index == 0 else "todo"
    elif risk_tier == "HIGH":
        status = "todo" if task_index < 2 else "doing"
    else:
        status = "todo" if task_index < 3 else "doing"

    if status != "done" and not owner:
        owner = "Role queue"

    if status == "done":
        owner = "Completed"
        alert = "On track"
    elif status == "doing":
        alert = "Acknowledged"
    else:
        # Keep ownership and SLA as separate concepts for the demo UI:
        # some tasks are unassigned but not yet late, some are late but assigned.
        if risk_tier == "VERY HIGH":
            if task_index == 0:
                owner = "Unassigned"
                alert = "Due soon"
            elif task_index == 1:
                alert = "Overdue"
            elif task_index == 2:
                owner = "Unassigned"
                alert = "Overdue"
            else:
                alert = "Due soon"
        elif risk_tier == "HIGH":
            if task_index == 0:
                alert = "Overdue"
            elif task_index == 1:
                owner = "Unassigned"
                alert = "Due soon"
            else:
                alert = "Due soon"
        elif risk_tier == "MEDIUM":
            if task_index == 1:
                owner = "Unassigned"
            alert = "Due soon"
        else:
            alert = "Due soon"

    return {
        "title": title,
        "sub": sub,
        "status": status,
        "role": role,
        "owner": owner,
        "tags": [risk_tier.lower().replace(" ", "-"), role.lower().replace(" ", "-")],
        "cta": task_cta(role),
        "sla": f"Within {sla_hours}h" if sla_hours < 24 else f"Within {sla_hours // 24}d",
        "sla_hours": sla_hours,
        "alert": alert,
        "escalated": alert == "Overdue",
        "remindAfter": min(4, max(0, sla_hours // 12)),
        "assignedBy": "Discharge Planner",
        "note": "",
    }


def build_workflow_blueprint(patient: dict, abnormal_labs: int, creatinine: float, inr: float, rng) -> dict:
    risk_tier = patient["risk_tier"]
    predicted_dest = patient["predicted_dest"]
    lowest_dim = min(patient["dpq_dims"], key=lambda dim: dim["score"])
    coordinator = COORDINATORS[int(rng.integers(0, len(COORDINATORS)))]
    attending = ATTENDINGS[int(rng.integers(0, len(ATTENDINGS)))]

    candidate_tasks = []
    if "LTC" in predicted_dest or "Rehab" in predicted_dest:
        candidate_tasks.append(
            (
                "Initiate placement pathway",
                f"{predicted_dest} is most likely; consider social work screening and receiving-bed outreach.",
                "Social Work",
                coordinator,
            )
        )
    if "Home" in predicted_dest and ("VNA" in predicted_dest or "Services" in predicted_dest):
        candidate_tasks.append(
            (
                "Confirm community services referral",
                "Home support may be helpful before discharge-ready status is set.",
                "OH@H / Discharge Planner",
                coordinator,
            )
        )
    if creatinine >= 1.7:
        candidate_tasks.append(
            (
                "Document renal monitoring plan",
                f"Creatinine is {creatinine:.2f}; consider repeat labs and escalation instructions.",
                "Physician / Specialist",
                attending,
            )
        )
    if inr >= 1.3:
        candidate_tasks.append(
            (
                "Complete anticoagulation / INR plan",
                f"INR is {inr:.2f}; consider making the first post-discharge monitoring step explicit.",
                "Physician / Specialist",
                attending,
            )
        )
    if abnormal_labs >= 10:
        candidate_tasks.append(
            (
                "Close abnormal-lab follow-up loop",
                f"{abnormal_labs} abnormal labs remain in the current chart summary and may warrant follow-up review.",
                "Bedside Nurse",
                "Assigned RN",
            )
        )
    if lowest_dim["score"] < 18:
        candidate_tasks.append(
            (
                f"Close documentation gap: {lowest_dim['name']}",
                f"Current score is {lowest_dim['score']}/25; consider making this explicit before discharge.",
                "Discharge Planner",
                coordinator,
            )
        )
    if not candidate_tasks:
        candidate_tasks.append(
            (
                "Final discharge readiness review",
                "Low-risk case remains on track; consider the final workflow checkpoint.",
                "Discharge Planner",
                coordinator,
            )
        )

    tasks = [
        make_task(title, sub, role, risk_tier, idx, owner)
        for idx, (title, sub, role, owner) in enumerate(candidate_tasks[:4])
    ]
    open_tasks = [task for task in tasks if task["status"] != "done"]
    overdue_tasks = [task for task in open_tasks if task["alert"] == "Overdue" or task["escalated"]]
    placement_ready = not ("LTC" in predicted_dest or "Rehab" in predicted_dest) or any(
        task["role"] == "Social Work" and task["status"] != "todo" for task in tasks
    )
    services_ready = not ("Home" in predicted_dest and ("VNA" in predicted_dest or "Services" in predicted_dest)) or any(
        task["role"] == "OH@H / Discharge Planner" and task["status"] != "todo" for task in tasks
    )
    monitoring_ready = all(
        not cond for cond in (creatinine >= 1.7, inr >= 1.3)
    ) or any(task["role"] == "Physician / Specialist" and task["status"] != "todo" for task in tasks)
    documentation_ready = lowest_dim["score"] >= 18 or any(
        "documentation gap" in task["title"].lower() and task["status"] != "todo" for task in tasks
    )

    readiness_items = [
        {"label": f"Likely pathway confirmed: {predicted_dest}", "done": placement_ready},
        {"label": "Monitoring / medication follow-up documented", "done": monitoring_ready},
        {"label": "Community / receiving-site handoff acknowledged", "done": services_ready},
        {"label": "Documentation gap reviewed for discharge", "done": documentation_ready},
    ]

    if all(item["done"] for item in readiness_items):
        readiness = "READY"
        readiness_summary = "Operational prerequisites are in place and only final sign-off remains."
    elif overdue_tasks or risk_tier == "VERY HIGH":
        readiness = "LOW"
        readiness_summary = "Critical coordination items remain open; discharge timing is at risk without immediate action."
    else:
        readiness = "PARTIAL"
        readiness_summary = "Progress is visible, but at least one coordination item still needs owner confirmation."

    timeline = [
        {
            "title": "Admission-triggered risk score posted",
            "sub": f"ALC risk {patient['alc_risk']}% and DPQ {patient['dpq']}/100 are available to the team.",
            "status": "done",
        },
        {
            "title": "Likely pathway reviewed",
            "sub": predicted_dest,
            "status": "done" if placement_ready else "active",
        },
        {
            "title": "Role worklists updated",
            "sub": f"{len(tasks)} task(s) mapped from current chart signals.",
            "status": "active" if open_tasks else "done",
        },
        {
            "title": "Discharge-ready checkpoint",
            "sub": readiness_summary,
            "status": "todo" if open_tasks else "active",
        },
    ]

    return {
        "pathway_confidence": "High confidence" if patient["dpq"] >= 70 else "Moderate confidence",
        "readiness": readiness,
        "readiness_summary": readiness_summary,
        "readiness_items": readiness_items,
        "timeline": timeline,
        "tasks": tasks,
        "coordinator": coordinator,
        "attending": attending,
    }


def build_patient_record(row: pd.Series) -> dict:
    """Convert one DataFrame row into the original compact patient dict."""
    rng = np.random.default_rng(seed=int(value_or(row, "hadm_id", value_or(row, "_case_num", 1))))
    case_num = int(value_or(row, "_case_num", 1))

    age = safe(value_or(row, "age", int(rng.integers(55, 90))))
    gender = value_or(row, "gender", str(rng.choice(["M", "F"])))
    admit_dx = value_or(row, "admit_dx", str(rng.choice(ADMIT_DX_LABELS)))
    dx_cat = value_or(row, "dx_category", "Other")
    alc_risk = float(value_or(row, "alc_risk", 50.0))
    dpq = float(value_or(row, "dpq_score", 50.0))
    comorbidities = infer_comorbidities(row)

    return {
        "id": case_id(case_num),
        "a": safe(age),
        "g": str(gender)[0].upper() if gender else "M",
        "adx": str(admit_dx),
        "dc": str(dx_cat),
        "r": round(alc_risk, 1),
        "t": tier(alc_risk),
        "dq": round(dpq, 1),
        "dqc": dpq_class(dpq),
        "dd": safe(value_or(row, "dpq_dx", round(dpq * 0.28, 1))),
        "dm": safe(value_or(row, "dpq_med", round(dpq * 0.24, 1))),
        "df": safe(value_or(row, "dpq_followup", round(dpq * 0.26, 1))),
        "ds": safe(value_or(row, "dpq_dest", round(dpq * 0.22, 1))),
        "pa": round(float(value_or(row, "proxy_alc", 0)), 2),
        "pr": round(float(value_or(row, "pred_alc", 0)), 2),
        "los": round(float(value_or(row, "actual_los", 5)), 1),
        "co": int(comorbidities),
        "ab": int(value_or(row, "abnormal_labs", 0)),
        "cr": round(float(value_or(row, "creatinine", 1.0)), 2),
        "ir": round(float(value_or(row, "inr", 1.0)), 2),
        "sh": value_or(row, "shap", []),
    }


def build_ui_patient(row: pd.Series, feature_names: list[str]) -> tuple[dict, dict]:
    case_num = int(value_or(row, "_case_num", 1))
    seed = int(value_or(row, "hadm_id", case_num))
    rng = np.random.default_rng(seed=seed)

    age = int(value_or(row, "age", int(rng.integers(55, 90))))
    gender = str(value_or(row, "gender", str(rng.choice(["M", "F"])))).upper()[:1]
    admission_dx = str(value_or(row, "admit_dx", str(rng.choice(ADMIT_DX_LABELS))))
    dx_category = str(value_or(row, "dx_category", "Other"))
    alc_risk = round_num(value_or(row, "alc_risk", 50.0), 1)
    dpq = round_num(value_or(row, "dpq_score", 50.0), 1)
    comorbidity_count = infer_comorbidities(row)
    abnormal_labs = int(value_or(row, "abnormal_labs", 0))
    creatinine = round(float(value_or(row, "creatinine", 1.0)), 2)
    inr = round(float(value_or(row, "inr", 1.0)), 2)
    predicted_dest = infer_destination(alc_risk, age, dx_category, creatinine, dpq)
    risk_tier = action_risk_tier(alc_risk)
    current_day = estimate_current_day(
        risk_tier, predicted_dest, dpq, comorbidity_count, abnormal_labs, creatinine, inr
    )

    patient = {
        "id": case_id(case_num),
        "subject": int(value_or(row, "subject_id", case_num)),
        "hadm": int(value_or(row, "hadm_id", case_num)),
        "age": age,
        "gender": gender,
        "stay_days": current_day,
        "current_day": current_day,
        "admission_dx": admission_dx,
        "dx_category": dx_category,
        "alc_risk": alc_risk,
        "dpq": dpq,
        "risk_tier": risk_tier,
        "predicted_dest": predicted_dest,
        "proxy_alc": round(float(value_or(row, "proxy_alc", 0)), 2),
        "pred_alc": round(float(value_or(row, "pred_alc", 0)), 2),
        "comorbidity_count": comorbidity_count,
        "abnormal_labs": abnormal_labs,
        "creatinine": creatinine,
        "inr": inr,
        "shap": format_shap_entries(value_or(row, "shap", []), feature_names),
        "dpq_dims": build_dpq_dims(row, dpq),
    }
    patient["barriers"] = build_barriers(predicted_dest, patient["dpq_dims"], abnormal_labs, creatinine, inr)
    patient["flags"] = build_flags(predicted_dest, patient["dpq_dims"], abnormal_labs, creatinine, inr)
    patient["brief"] = build_brief(patient, abnormal_labs, creatinine, inr)

    workflow = build_workflow_blueprint(patient, abnormal_labs, creatinine, inr, rng)
    edd_days_remaining, edd_rationale = estimate_edd_days_remaining(patient, workflow)
    patient["edd_days_remaining"] = edd_days_remaining
    patient["edd_rationale"] = edd_rationale
    patient["suggested_edd_day"] = patient["current_day"] + edd_days_remaining
    patient["suggested_edd"] = f"Day {patient['suggested_edd_day']}"
    return patient, workflow


def select_worklist(df: pd.DataFrame) -> pd.DataFrame:
    """Return the full scored cohort for the sortable ward worklist."""
    ranked = df.sort_values("alc_risk", ascending=False)
    return ranked.copy()


def build_scatter(df: pd.DataFrame, n: int = 500) -> list[dict]:
    """Sample n patients for the DPQ vs ALC scatter plot."""
    sample = df.sample(min(n, len(df)), random_state=42)
    return [
        {
            "x": round(float(r["dpq_score"]), 1),
            "y": round(float(r["alc_risk"]), 1),
            "cat": str(value_or(r, "dx_category", "Other")),
        }
        for _, r in sample.iterrows()
    ]


def build_cat_stats(df: pd.DataFrame) -> list[dict]:
    """Average DPQ and ALC risk by diagnosis category."""
    stats_df = (
        df.groupby("dx_category")
        .agg(avg_dpq=("dpq_score", "mean"), avg_alc=("alc_risk", "mean"), n=("alc_risk", "count"))
        .reset_index()
        .sort_values("avg_alc", ascending=False)
        .head(10)
    )
    return [
        {
            "cat": r["dx_category"],
            "avg_dpq": round(r["avg_dpq"], 1),
            "avg_alc": round(r["avg_alc"], 1),
            "n": int(r["n"]),
        }
        for _, r in stats_df.iterrows()
    ]


def workflow_summary(ui_patients: list[dict], workflow_blueprints: dict) -> dict:
    role_counts = Counter()
    open_tasks = 0
    overdue_tasks = 0
    unassigned_tasks = 0
    edd_risk_count = 0

    for patient in ui_patients:
        workflow = workflow_blueprints[patient["id"]]
        tasks = workflow["tasks"]
        patient_open = [task for task in tasks if task["status"] != "done"]
        patient_overdue = [
            task for task in patient_open if task["alert"] == "Overdue" or task["escalated"]
        ]
        patient_unassigned = [task for task in patient_open if task["owner"] == "Unassigned"]

        open_tasks += len(patient_open)
        overdue_tasks += len(patient_overdue)
        unassigned_tasks += len(patient_unassigned)

        if patient_overdue or (patient["risk_tier"] == "VERY HIGH" and patient_open):
            edd_risk_count += 1

        for task in tasks:
            role_counts[task["role"]] += 1

    return {
        "open_tasks": open_tasks,
        "overdue_tasks": overdue_tasks,
        "unassigned_tasks": unassigned_tasks,
        "edd_risk_count": edd_risk_count,
        "role_mix": dict(role_counts),
    }


# ─── main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("Step 4 — Build App Data JSON")
    print("=" * 60)

    print("\n[1/4] Loading scored data ...")
    df = pd.read_pickle(INPUT_PKL).reset_index(drop=True)
    df["_case_num"] = np.arange(1, len(df) + 1)
    print(f"  {len(df):,} patients")

    with open(META_JSON, encoding="utf-8") as f:
        meta = json.load(f)

    # ── Full-cohort patient records ───────────────────────────────────────────
    print("\n[2/4] Building full-cohort patient records ...")
    patients = [build_patient_record(row) for _, row in df.iterrows()]
    high = sum(1 for p in patients if p["t"] == "HIGH")
    medium = sum(1 for p in patients if p["t"] == "MEDIUM")
    low = sum(1 for p in patients if p["t"] == "LOW")
    print(f"  HIGH={high}  MEDIUM={medium}  LOW={low}")

    # ── Operational worklist + analytics ──────────────────────────────────────
    print("\n[3/4] Building action-oriented worklist payload ...")
    feature_names = meta.get("feature_names", [])
    worklist_df = select_worklist(df)
    ui_patients = []
    workflow_blueprints = {}
    for _, row in worklist_df.iterrows():
        patient, workflow = build_ui_patient(row, feature_names)
        ui_patients.append(patient)
        workflow_blueprints[patient["id"]] = workflow
    scatter = build_scatter(df)
    cat_stats = build_cat_stats(df)
    ui_summary = workflow_summary(ui_patients, workflow_blueprints)
    print(
        "  "
        f"{len(ui_patients)} worklist patients, "
        f"{ui_summary['open_tasks']} open tasks, "
        f"{ui_summary['overdue_tasks']} overdue"
    )

    # ── Assemble payload ──────────────────────────────────────────────────────
    print("\n[4/4] Writing app_data.json ...")
    payload = {
        "meta": {
            "cv_auc": meta["cv_auc"],
            "cv_auc_std": meta["cv_auc_std"],
            "cv_r2": meta["cv_r2"],
            "cv_r2_std": meta.get("cv_r2_std"),
            "dpq_alc_r": meta["dpq_alc_r"],
            "dpq_alc_p": meta["dpq_alc_p"],
            "n_patients": len(patients),
            "n_worklist": len(ui_patients),
            "shap_importance": meta["shap_importance"],
        },
        "patients": patients,
        "ui_patients": ui_patients,
        "workflow_blueprints": workflow_blueprints,
        "workflow_summary": ui_summary,
        "scatter": scatter,
        "cat_stats": cat_stats,
        "features": feature_names,
    }

    with open(OUTPUT_JSON, "w", encoding="utf-8") as f:
        json.dump(payload, f, separators=(",", ":"))

    size_kb = os.path.getsize(OUTPUT_JSON) / 1024
    print(f"\n✓  {len(patients):,} patients written → {OUTPUT_JSON}  ({size_kb:.0f} KB)")


if __name__ == "__main__":
    main()
