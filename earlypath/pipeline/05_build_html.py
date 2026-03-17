"""
05_build_html.py
────────────────
Build the final self-contained HTML app from app_data.json.

Supports two template styles:
1. The original EarlyPath template that expects embedded JSON blocks.
2. The action-oriented reference HTML, which is transformed at build time to
   read the model-backed payload from step 4.
"""

import json
import os
import re
import sys

# ─── paths ────────────────────────────────────────────────────────────────────
FRONTEND_DIR = os.path.join(os.path.dirname(__file__), "..", "frontend")
DATA_JSON = os.path.join(FRONTEND_DIR, "app_data.json")
REFERENCE_TEMPLATE = os.environ.get("EARLYPATH_REFERENCE_TEMPLATE", "")

TEMPLATE_CANDIDATES = [
    REFERENCE_TEMPLATE,
    os.path.join(FRONTEND_DIR, "earlypath_legacy_template.html"),
    os.path.join(FRONTEND_DIR, "clearpath_v6.html"),
    os.path.join(FRONTEND_DIR, "clearpath.html"),
]

OUTPUT_HTML = os.path.join(FRONTEND_DIR, "earlypath.html")

PATIENTS_BLOCK_RE = re.compile(r"const PATIENTS = \[.*?\n];\n", re.DOTALL)
TASK_BLUEPRINTS_RE = re.compile(r"const TASK_BLUEPRINTS = \{.*?\n};\n", re.DOTALL)

ADVISORY_TEXT_REPLACEMENTS = {
    "Assign SW": "Suggested SW review",
    "Refer atHome": "Suggested atHome referral",
    "Queue consult": "Suggested consult",
    "Route to RN": "Suggested RN follow-up",
    "Open": "View suggestion",
    "Medication reconciliation required before final sign-off.": "Suggested medication reconciliation before final sign-off.",
    "Review home medications that conflict with current renal / bleeding risk.": "Suggested review of home medications that may conflict with current renal / bleeding risk.",
    "Monitoring intensity should match current risk profile": "Suggested monitoring intensity based on current risk profile",
    "Escalate for ": "Suggested escalation triggers: ",
    "confirm social work screening and receiving-bed outreach.": "consider social work screening and receiving-bed outreach.",
    "Home support should be acknowledged before discharge-ready status is set.": "Home support may be helpful before discharge-ready status is set.",
    "specify repeat labs and escalation instructions.": "consider repeat labs and escalation instructions.",
    "first post-discharge monitoring step should be explicit.": "consider making the first post-discharge monitoring step explicit.",
    "this should be explicit before discharge.": "consider making this explicit before discharge.",
    "Low-risk case remains on track; complete the last workflow checkpoint.": "Low-risk case remains on track; consider the final workflow checkpoint.",
    "Critical coordination items remain open; discharge timing is at risk without immediate action.": "Critical coordination items remain open; discharge timing may be at risk without further review.",
}


# ─── helpers ──────────────────────────────────────────────────────────────────

def load_template(candidates: list[str]) -> tuple[str, str]:
    """Return (path, content) of the first existing template file."""
    for path in candidates:
        if not path:
            continue
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                return path, f.read()
    raise FileNotFoundError(
        "No HTML template found. Looked for:\n"
        + "\n".join(f"  {c}" for c in candidates)
        + "\n\nPlease place earlypath_legacy_template.html in the frontend/ directory."
    )


def inject_legacy_data_blocks(html: str, payload: dict) -> str:
    """Replace embedded JSON blocks in the original template."""
    block_map = {
        "d_m": payload["meta"],
        "d_p": payload["patients"],
        "d_s": payload["scatter"],
        "d_c": payload["cat_stats"],
        "d_f": payload["features"],
    }

    replaced = 0
    for block_id, data in block_map.items():
        pattern = re.compile(
            rf'(<script\s+type=["\']application/json["\']\s+id=["\']{re.escape(block_id)}["\']\s*>)(.*?)(</script>)',
            re.DOTALL,
        )
        new_content = json.dumps(data, separators=(",", ":"))
        html, n = pattern.subn(rf"\g<1>{new_content}\g<3>", html)
        if n:
            replaced += 1
            print(f"  Injected d={block_id}  ({len(new_content):,} chars)")
        else:
            print(f"  WARNING: block id='{block_id}' not found in template — skipped")

    if replaced == 0:
        print("  WARNING: No legacy JSON blocks were replaced.")
    return html


def normalize_branding(html: str) -> str:
    """Apply user-facing EarlyPath branding without renaming internal files."""
    return (
        html.replace("ClearPath &middot; Clinical Intelligence System", "EarlyPath &middot; Clinical Intelligence System")
        .replace("clearpath_audit_log.csv", "earlypath_audit_log.csv")
        .replace("clearpath_high_risk.csv", "earlypath_high_risk.csv")
    )


def update_patient_count(html: str, n: int) -> str:
    """Replace hard-coded patient count strings with the real count."""
    return re.sub(r"\b2[,.]?000\s+patients?\b", f"{n:,} patients", html, flags=re.I)


def is_action_reference_template(path: str, html: str) -> bool:
    return bool(REFERENCE_TEMPLATE and path == REFERENCE_TEMPLATE) or "const TASK_BLUEPRINTS = {" in html


def insert_reference_blocks(html: str, payload: dict) -> str:
    """Insert application/json blocks just before the final inline script."""
    blocks = [
        ("d_meta", payload["meta"]),
        ("d_ui", payload["ui_patients"]),
        ("d_wf", payload["workflow_blueprints"]),
        ("d_ws", payload["workflow_summary"]),
        ("d_s", payload["scatter"]),
        ("d_c", payload["cat_stats"]),
        ("d_f", payload["features"]),
    ]
    block_html = "\n".join(
        f'<script type="application/json" id="{block_id}">{json.dumps(data, separators=(",", ":"))}</script>'
        for block_id, data in blocks
    )
    script_idx = html.rfind("<script>")
    if script_idx == -1:
        raise ValueError("Reference template is missing its main inline <script> block.")
    return html[:script_idx] + block_html + "\n" + html[script_idx:]


def inject_runtime_patch(html: str) -> str:
    runtime_patch = """
<div class="toast" id="toast"></div>
<div class="demo-overlay" id="demo-overlay">
  <div class="demo-panel">
    <div class="demo-progress" id="demo-progress"></div>
    <div class="demo-title" id="demo-title">Live Demo</div>
    <div class="demo-body" id="demo-body"></div>
    <div class="demo-actions">
      <button class="demo-skip" id="demo-back" onclick="previousDemoStep()">← Back</button>
      <button class="demo-next" id="demo-next" onclick="nextDemoStep()">Next →</button>
      <button class="demo-skip" onclick="endDemo()">Skip</button>
      <div class="demo-indicator" id="demo-indicator"></div>
    </div>
  </div>
</div>
<style>
:root {
  --muted: #475569;
  --dim: #64748b;
  --numeric-sans: Arial, "Helvetica Neue", Helvetica, sans-serif;
}

.topbar-badge {
  color:#cbd5e1;
  border-color:#475569;
  background:rgba(148,163,184,0.08);
}

.topbar-user {
  color:#94a3b8;
}

.topbar-user strong {
  color:#e2e8f0;
}

.sidebar-label {
  color:#64748b;
  letter-spacing:.14em;
}

.nav-item {
  color:#475569;
}

.nav-item:hover {
  background:#f8fafc;
}

#sidebar-status {
  color:#475569 !important;
  line-height:1.8 !important;
}

#sidebar-status > div:first-child {
  color:#94a3b8 !important;
}

.queue-pill .count {
  font-family:var(--sans);
  font-size:11px;
  font-weight:700;
  letter-spacing:0;
  color:inherit;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

#patient-table-card .risk-tag,
#patient-table-card .task-alert {
  display:inline-flex;
  align-items:center;
  justify-content:center;
  white-space:nowrap;
  line-height:1.15;
}

#patient-table-card .risk-tag {
  min-width:74px;
  font-size:8px;
  letter-spacing:.04em;
}

#patient-table-card .task-alert {
  min-width:82px;
  font-size:9px;
}

#patient-table-card .pt-table {
  table-layout:fixed;
  width:100%;
}

#patient-table-card .table-scroll {
  overflow-x:auto;
  overflow-y:hidden;
  -webkit-overflow-scrolling:touch;
  scrollbar-gutter:stable;
}

#patient-table-card .pt-table th,
#patient-table-card .pt-table td {
  padding:10px 12px;
  vertical-align:middle;
}

#patient-table-card .pt-table th {
  font-family:var(--sans);
  font-size:10.5px;
  font-weight:700;
  letter-spacing:.04em;
  text-transform:uppercase;
  color:#334155;
  line-height:1.25;
}

#patient-table-card .pt-table td {
  line-height:1.3;
  word-break:break-word;
}

#patient-table-card .pt-table th:nth-child(1),
#patient-table-card .pt-table td:nth-child(1) {
  min-width:84px;
}

#patient-table-card .pt-table th:nth-child(2),
#patient-table-card .pt-table td:nth-child(2) {
  width:96px;
  padding-right:8px;
}

#patient-table-card .pt-table th:nth-child(3),
#patient-table-card .pt-table td:nth-child(3) {
  width:150px;
  padding-left:8px;
  padding-right:8px;
}

#patient-table-card .pt-table th:nth-child(4),
#patient-table-card .pt-table td:nth-child(4) {
  min-width:108px;
  padding-left:6px;
  padding-right:18px;
}

#patient-table-card .pt-table th:nth-child(5),
#patient-table-card .pt-table td:nth-child(5) {
  min-width:104px;
  padding-left:24px;
}

#patient-table-card .pt-table th:nth-child(6),
#patient-table-card .pt-table td:nth-child(6) {
  min-width:96px;
}

#patient-table-card .pt-table th:nth-child(7),
#patient-table-card .pt-table td:nth-child(7) {
  min-width:132px;
}

#patient-table-card .pt-table th:nth-child(8),
#patient-table-card .pt-table td:nth-child(8) {
  min-width:112px;
}

#patient-table-card .pt-table th:nth-child(9),
#patient-table-card .pt-table td:nth-child(9) {
  min-width:146px;
}

#patient-table-card .pt-table th:nth-child(10),
#patient-table-card .pt-table td:nth-child(10) {
  min-width:86px;
}

#patient-table-card .pt-table th:nth-child(11),
#patient-table-card .pt-table td:nth-child(11) {
  min-width:78px;
}

#patient-table-card .owner-chip {
  padding:3px 6px;
  font-size:9px;
}

#patient-table-card .action-btn {
  font-size:10px;
  padding:4px 8px;
}

#patient-table-card .table-stack {
  display:flex;
  flex-direction:column;
  gap:3px;
}

#patient-table-card .table-main {
  font-size:11.5px;
  font-weight:600;
  line-height:1.2;
  color:#334155;
}

#patient-table-card .table-sub {
  font-size:10px;
  line-height:1.2;
  color:var(--muted);
}

#patient-table-card .table-dx,
#patient-table-card .table-next {
  font-size:11.5px;
  line-height:1.25;
  color:#334155;
}

#patient-table-card .table-next strong {
  font-weight:600;
}

#patient-table-card .table-dest {
  font-size:11.5px;
  line-height:1.25;
  color:#475569;
}

#patient-table-card .case-id {
  font-family:var(--sans);
  font-size:11.5px;
  font-weight:700;
  letter-spacing:0;
  color:#475569;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

@media (max-width: 1350px) {
  #patient-table-card .table-scroll {
    padding-bottom:4px;
  }

  #patient-table-card .pt-table {
    width:1280px;
    min-width:1280px;
  }
}

@media (max-width: 1380px) {
  body {
    overflow-x:auto;
  }

  .app {
    min-width:1380px;
  }
}

.sla-time {
  font-family:var(--sans);
  font-size:12px;
  font-weight:700;
  letter-spacing:0;
  line-height:1.2;
  color:#334155;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.sla-meta {
  font-family:var(--sans);
  font-size:10.5px;
  font-weight:500;
  line-height:1.3;
  color:#475569;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.summary-card-clickable {
  cursor:pointer;
  transition:box-shadow .12s ease,border-color .12s ease,transform .12s ease;
}

.summary-card-clickable:hover {
  box-shadow:0 4px 12px rgba(15,23,42,.08);
  transform:translateY(-1px);
}

.summary-card-clickable.active-filter {
  box-shadow:0 0 0 2px rgba(29,78,216,.16);
}

.intel-grid-2 {
  display:grid;
  grid-template-columns:2fr 1fr;
  gap:14px;
  margin-bottom:14px;
}

.intel-grid-eq {
  display:grid;
  grid-template-columns:1fr 1fr;
  gap:14px;
  margin-bottom:14px;
}

.intel-stats {
  display:grid;
  grid-template-columns:repeat(4,1fr);
  gap:12px;
  margin-bottom:14px;
}

.intel-stat {
  background:var(--surface);
  border:1px solid var(--border);
  border-radius:8px;
  padding:14px 16px;
  border-top:3px solid var(--blue);
  box-shadow:0 1px 2px rgba(15,23,42,0.04);
}

.intel-stat.red { border-top-color:var(--red); }
.intel-stat.amber { border-top-color:var(--amber); }
.intel-stat.green { border-top-color:var(--green); }

.intel-num {
  font-family:var(--numeric-sans);
  font-size:19px;
  font-weight:700;
  line-height:1;
  margin-bottom:6px;
  letter-spacing:0;
  color:#0f172a;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.intel-label {
  font-size:11px;
  font-weight:600;
  color:#334155;
}

.intel-sub {
  font-size:10px;
  color:#64748b;
  margin-top:4px;
  line-height:1.3;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.resource-page-sub {
  font-size:10px;
  color:var(--dim);
  margin-top:2px;
}

.intel-dark {
  background:var(--ink);
  color:#fff;
  border-radius:10px;
  padding:18px 20px;
  margin-bottom:14px;
}

.intel-dark-grid {
  display:grid;
  grid-template-columns:repeat(3,1fr);
  gap:14px;
}

.intel-dark .k {
  font-family:var(--mono);
  font-size:8px;
  letter-spacing:.1em;
  text-transform:uppercase;
  color:#64748b;
  margin-bottom:4px;
}

.intel-dark .v {
  font-family:var(--mono);
  font-size:30px;
  font-weight:700;
}

.intel-dark .s {
  font-size:10px;
  color:#94a3b8;
  margin-top:4px;
}

.accuracy-hero {
  background:#08152f;
  color:#e5eefc;
  border:1px solid rgba(148,163,184,0.14);
  border-radius:10px;
  padding:12px 14px 10px;
  margin-bottom:14px;
  box-shadow:0 1px 2px rgba(2,6,23,0.22);
}

.accuracy-hero-top {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:12px;
  margin-bottom:10px;
}

.accuracy-hero-title {
  display:flex;
  align-items:center;
  gap:8px;
  font-size:11px;
  font-weight:700;
  color:#f8fafc;
}

.accuracy-dot {
  width:7px;
  height:7px;
  border-radius:999px;
  background:#f472b6;
  box-shadow:0 0 0 2px rgba(244,114,182,0.18);
}

.accuracy-badge {
  font-family:var(--mono);
  font-size:8px;
  letter-spacing:.1em;
  text-transform:uppercase;
  color:#cbd5e1;
  border:1px solid rgba(203,213,225,0.28);
  border-radius:999px;
  padding:4px 7px;
  white-space:nowrap;
}

.accuracy-kpi-row {
  display:grid;
  grid-template-columns:repeat(3,1fr);
  gap:0;
}

.accuracy-kpi {
  padding:8px 18px 10px 0;
}

.accuracy-kpi + .accuracy-kpi {
  border-left:1px solid rgba(148,163,184,0.16);
  padding-left:18px;
}

.accuracy-meta {
  font-family:var(--mono);
  font-size:8px;
  letter-spacing:.12em;
  text-transform:uppercase;
  color:#cbd5e1;
  margin-bottom:7px;
}

.accuracy-value {
  font-family:var(--numeric-sans);
  font-size:31px;
  font-weight:700;
  line-height:1.05;
  color:#e2e8f0;
  letter-spacing:0;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.accuracy-value.green { color:#86efac; }
.accuracy-value.amber { color:#fbbf24; }
.accuracy-value.slate { color:#cbd5e1; }

.accuracy-caption {
  font-size:10px;
  color:#cbd5e1;
  margin-top:6px;
}

.accuracy-note {
  margin-top:10px;
  padding-top:8px;
  border-top:1px solid rgba(148,163,184,0.12);
  font-size:10px;
  color:#cbd5e1;
  line-height:1.45;
}

.accuracy-note strong {
  color:#e2e8f0;
}

.mini-form-row {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  margin-bottom:10px;
}

.mini-form-row input {
  width:74px;
  padding:4px 8px;
  border:1px solid var(--border);
  border-radius:4px;
  text-align:right;
  font-family:var(--mono);
  font-size:12px;
}

.calc-result {
  border-top:1px solid var(--border);
  margin-top:12px;
  padding-top:12px;
}

.calc-k {
  font-size:10px;
  color:var(--muted);
  margin-top:8px;
}

.calc-v {
  font-family:var(--numeric-sans);
  font-size:17px;
  font-weight:700;
  color:var(--blue);
  letter-spacing:0;
  line-height:1.15;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.intel-note {
  font-size:11px;
  color:var(--muted);
  margin-top:10px;
}

.resource-calc-card {
  border:1px solid rgba(96,165,250,0.28);
  background:rgba(239,246,255,0.75);
  box-shadow:inset 0 1px 0 rgba(255,255,255,0.35);
}

.resource-calc-card .card-header {
  background:transparent;
  border-bottom:none;
  padding-bottom:8px;
}

.resource-calc-card .card-title {
  color:#1d4ed8;
}

.resource-calc-body {
  padding-top:4px;
}

.resource-calc-body .mini-form-row {
  margin-bottom:12px;
}

.resource-calc-body .mini-form-row span {
  font-size:12px;
  color:#64748b;
}

.resource-calc-body .mini-form-row input {
  width:72px;
  height:24px;
  padding:2px 8px;
  border:1px solid rgba(96,165,250,0.45);
  border-radius:4px;
  background:#f8fbff;
  color:#1d4ed8;
  box-shadow:none;
}

.resource-calc-body .mini-form-row input:focus {
  outline:none;
  border-color:#60a5fa;
  box-shadow:0 0 0 2px rgba(96,165,250,0.12);
}

.resource-calc-body .calc-result {
  border-top:1px solid rgba(96,165,250,0.25);
  margin-top:10px;
  padding-top:10px;
}

.resource-calc-body .calc-k {
  font-size:11px;
  color:#64748b;
  margin-top:10px;
}

.resource-calc-body .calc-v {
  font-family:var(--numeric-sans);
  font-size:18px;
  font-weight:700;
  color:#1d4ed8;
  line-height:1.15;
  letter-spacing:0;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.resource-calc-body .intel-note {
  font-size:10px;
  color:#64748b;
  margin-top:14px;
}

.audit-toolbar {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:12px;
  margin-bottom:10px;
}

.audit-sub {
  font-size:11px;
  color:var(--dim);
}

.audit-export-btn {
  border:1px solid var(--border);
  background:#fff;
  color:var(--muted);
  border-radius:6px;
  padding:6px 10px;
  font-size:11px;
  cursor:pointer;
}

.audit-export-btn:hover {
  border-color:#cbd5e1;
  color:var(--ink);
}

.audit-card {
  border:1px solid var(--border);
  border-radius:10px;
  background:#fff;
  overflow:hidden;
}

.audit-card-head {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  padding:10px 14px;
  border-bottom:1px solid var(--border);
  background:#fff;
}

.audit-card-title {
  display:flex;
  align-items:center;
  gap:8px;
  font-size:12px;
  font-weight:600;
  color:var(--ink);
}

.audit-card-sub {
  font-size:10px;
  color:var(--dim);
}

.audit-table-wrap {
  overflow:auto;
}

.audit-table {
  width:100%;
  border-collapse:collapse;
}

.audit-table th,
.audit-table td {
  padding:9px 12px;
  border-bottom:1px solid #eef2f7;
  text-align:left;
  font-size:11.5px;
  vertical-align:middle;
}

.audit-table th {
  font-family:var(--sans);
  font-size:10px;
  font-weight:700;
  letter-spacing:.04em;
  text-transform:uppercase;
  color:#334155;
  background:#fafbfd;
}

.audit-table tbody tr:hover {
  background:#fbfdff;
}

.audit-time,
.audit-case {
  color:var(--muted);
}

.audit-case-link {
  font-family:var(--sans);
  font-size:11.5px;
  font-weight:700;
  letter-spacing:0;
  color:var(--blue);
  text-decoration:none;
  cursor:pointer;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.audit-status {
  display:inline-flex;
  align-items:center;
  justify-content:center;
  min-width:84px;
  border-radius:999px;
  padding:2px 8px;
  font-size:10px;
  font-weight:600;
}

.audit-status.completed {
  color:#15803d;
  background:#f0fdf4;
}

.audit-status.accepted {
  color:#0369a1;
  background:#f0f9ff;
}

.audit-status.pending {
  color:#b45309;
  background:#fffbeb;
}

.audit-status.queued {
  color:#475569;
  background:#f8fafc;
}

.audit-status.escalated {
  color:#b91c1c;
  background:#fef2f2;
}

.audit-empty {
  padding:18px 14px;
  font-size:12px;
  color:var(--muted);
}

.ehr-toolbar {
  display:flex;
  align-items:flex-start;
  justify-content:space-between;
  gap:12px;
  margin-bottom:10px;
}

.ehr-sub {
  font-size:11px;
  color:var(--dim);
}

.ehr-sync-btn {
  border:none;
  background:var(--blue);
  color:#fff;
  border-radius:999px;
  padding:7px 12px;
  font-size:11px;
  font-weight:600;
  cursor:pointer;
}

.ehr-sync-btn:hover {
  filter:brightness(.97);
}

.ehr-section {
  border:1px solid var(--border);
  border-radius:10px;
  background:#fff;
  overflow:hidden;
  margin-bottom:14px;
}

.ehr-section-head {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:10px;
  padding:10px 14px;
  border-bottom:1px solid var(--border);
  background:#fff;
}

.ehr-section-title {
  display:flex;
  align-items:center;
  gap:8px;
  font-size:12px;
  font-weight:600;
  color:var(--ink);
}

.ehr-section-sub {
  font-size:10px;
  color:var(--dim);
}

.ehr-endpoint-list {
  display:flex;
  flex-direction:column;
}

.ehr-endpoint-row {
  display:grid;
  grid-template-columns:1fr auto auto;
  gap:12px;
  align-items:center;
  padding:11px 14px;
  border-bottom:1px solid #eef2f7;
}

.ehr-endpoint-row:last-child {
  border-bottom:none;
}

.ehr-endpoint-main {
  display:flex;
  align-items:flex-start;
  gap:10px;
}

.ehr-dot {
  width:8px;
  height:8px;
  border-radius:999px;
  margin-top:5px;
  flex:0 0 auto;
}

.ehr-dot.green { background:#22c55e; }
.ehr-dot.amber { background:#f59e0b; }

.ehr-endpoint-name {
  font-size:11px;
  font-weight:600;
  color:var(--ink);
}

.ehr-endpoint-url,
.ehr-endpoint-latency {
  font-size:10px;
  color:var(--dim);
}

.ehr-endpoint-status {
  font-size:10px;
  color:#16a34a;
  text-align:right;
}

.ehr-endpoint-status.amber {
  color:#b45309;
}

.ehr-mini-btn {
  border:none;
  background:transparent;
  color:var(--muted);
  font-size:10px;
  cursor:pointer;
}

.ehr-mini-btn:hover {
  color:var(--ink);
}

.ehr-table-wrap {
  overflow:auto;
}

.ehr-table {
  width:100%;
  border-collapse:collapse;
}

.ehr-table th,
.ehr-table td {
  padding:9px 12px;
  border-bottom:1px solid #eef2f7;
  text-align:left;
  font-size:11.5px;
  vertical-align:middle;
}

.ehr-table th {
  font-family:var(--sans);
  font-size:10px;
  font-weight:700;
  letter-spacing:.04em;
  text-transform:uppercase;
  color:#334155;
  background:#fafbfd;
}

.ehr-case {
  font-family:var(--sans);
  font-size:11.5px;
  font-weight:700;
  letter-spacing:0;
  color:#475569;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.ehr-dx {
  text-transform:uppercase;
}

.ehr-badge {
  display:inline-flex;
  align-items:center;
  justify-content:center;
  min-width:46px;
  border-radius:999px;
  padding:2px 8px;
  font-size:10px;
  font-weight:600;
}

.ehr-badge.red {
  color:#b91c1c;
  background:#fff5f5;
  box-shadow:0 2px 8px rgba(239,68,68,0.08);
}

.ehr-badge.amber {
  color:#b45309;
  background:#fffbeb;
}

.ehr-badge.green {
  color:#15803d;
  background:#f0fdf4;
}

.ehr-push-btn {
  border:none;
  background:var(--blue);
  color:#fff;
  border-radius:6px;
  padding:5px 10px;
  font-size:10px;
  font-weight:600;
  cursor:pointer;
}

.ehr-push-btn:hover {
  filter:brightness(.97);
}

.ehr-queue-status {
  font-size:10px;
  color:var(--dim);
}

.ehr-queue-status.sent {
  color:#16a34a;
}

.ehr-queue-status.queued {
  color:#b45309;
}

.perf-monitor {
  display:flex;
  flex-direction:column;
  gap:6px;
}

.perf-reliability {
  display:flex;
  align-items:center;
  justify-content:space-between;
  gap:8px;
  margin:4px 0 2px;
}

.perf-pill {
  display:inline-flex;
  align-items:center;
  justify-content:center;
  border-radius:999px;
  padding:2px 8px;
  font-size:10px;
  font-weight:700;
}

.perf-pill.green {
  color:#15803d;
  background:#f0fdf4;
}

.perf-pill.yellow {
  color:#a16207;
  background:#fef08a;
}

.perf-pill.red {
  color:#b91c1c;
  background:#fef2f2;
}

.perf-score {
  font-family:var(--numeric-sans);
  font-size:12px;
  font-weight:700;
  color:var(--ink);
  letter-spacing:0;
  -webkit-font-smoothing:antialiased;
  text-rendering:optimizeLegibility;
}

.perf-note {
  font-size:10px;
  line-height:1.4;
  color:var(--dim);
}

.perf-legend {
  display:flex;
  flex-direction:column;
  gap:4px;
  margin-top:2px;
  padding-top:6px;
  border-top:1px solid rgba(148,163,184,0.18);
}

.perf-legend-row {
  display:flex;
  align-items:center;
  gap:6px;
  font-size:10px;
  color:var(--dim);
}

.perf-dot {
  width:8px;
  height:8px;
  border-radius:999px;
  flex:0 0 auto;
}

.perf-dot.green {
  background:#16a34a;
}

.perf-dot.yellow {
  background:#facc15;
}

.perf-dot.red {
  background:#dc2626;
}

.demo-progress {
  margin-bottom:10px;
}
</style>
<script>
function recomputeSuggestedEdds() {
  PATIENTS.forEach((p) => {
    const currentDay = Number.isFinite(p.current_day) ? p.current_day : (Number.isFinite(p.stay_days) ? p.stay_days : 3);
    const tasks = p.workflow?.tasks || [];
    const openTasks = tasks.filter((t) => t.status !== 'done');
    const overdueTasks = openTasks.filter((t) => t.alert === 'Overdue' || t.escalated).length;
    const unassignedTasks = openTasks.filter((t) => t.owner === 'Unassigned').length;
    const dueSoonTasks = openTasks.filter((t) => t.alert === 'Due soon').length;

    let remaining = Number.isFinite(p.edd_days_remaining) ? p.edd_days_remaining : 2;
    if ((p.workflow?.readiness || 'PARTIAL') === 'LOW') remaining = Math.max(remaining, 4);
    else if ((p.workflow?.readiness || 'PARTIAL') === 'PARTIAL') remaining = Math.max(remaining, 2);

    remaining += Math.min(2, overdueTasks);
    if (unassignedTasks >= 2) remaining += 1;

    remaining = Math.min(10, Math.max(1, Math.round(remaining)));
    p.stay_days = currentDay;
    p.current_day = currentDay;
    p.edd_days_remaining = remaining;
    p.suggested_edd_day = currentDay + remaining;
    p.suggested_edd = `Day ${p.suggested_edd_day}`;
    p.open_tasks = openTasks.length;
    p.overdue_tasks = overdueTasks;
    p.unassigned_tasks = unassignedTasks;
    p.due_soon_tasks = dueSoonTasks;
    p.next_task = openTasks[0] || tasks[0] || null;

    const readiness = p.workflow?.readiness || 'PARTIAL';
    const missingCriticalTasks = overdueTasks > 0 || unassignedTasks > 0 || dueSoonTasks > 0;
    p.edd_risk = (
      p.risk_tier === 'VERY HIGH' &&
      remaining <= 2 &&
      missingCriticalTasks
    );
    p.task_health = overdueTasks > 0
      ? 'RED'
      : (unassignedTasks > 0 || dueSoonTasks > 0 || readiness === 'LOW')
      ? 'AMBER'
      : 'GREEN';
  });
}

function wardTaskBadge(p) {
  if ((p.overdue_tasks || 0) > 0) {
    return '<span class="task-alert ta-red">Overdue</span>';
  }
  if (p.edd_risk) {
    return '<span class="task-alert ta-red">EDD at risk</span>';
  }
  if ((p.unassigned_tasks || 0) > 0 || (p.due_soon_tasks || 0) > 0) {
    return '<span class="task-alert ta-amber">Due soon</span>';
  }
  return '<span class="task-alert ta-green">On track</span>';
}

function buildLiveSummary() {
  const summary = {
    highRisk: 0,
    ackDenom: 0,
    ackPatients: 0,
    totalTasks: 0,
    completedTasks: 0,
    overdueTasks: 0,
    unassignedTasks: 0,
    eddRisk: 0,
    ohaHours: [],
    ohaOpen: 0,
    roleStats: {},
    barrierCounts: {}
  };

  PATIENTS.forEach((p) => {
    if (['HIGH', 'VERY HIGH'].includes(p.risk_tier)) {
      summary.highRisk += 1;
      summary.ackDenom += 1;
      if ((p.workflow?.tasks || []).some((t) => t.status === 'doing' || t.status === 'done')) {
        summary.ackPatients += 1;
      }
    }

    if (p.edd_risk) {
      summary.eddRisk += 1;
    }

    (p.barriers || []).forEach((barrier) => {
      summary.barrierCounts[barrier] = (summary.barrierCounts[barrier] || 0) + 1;
    });

    (p.workflow?.tasks || []).forEach((task) => {
      const role = task.role || 'Discharge Planner';
      if (!summary.roleStats[role]) {
        summary.roleStats[role] = { open: 0, completed: 0 };
      }

      summary.totalTasks += 1;
      if (task.status === 'done') {
        summary.completedTasks += 1;
        summary.roleStats[role].completed += 1;
      } else {
        summary.roleStats[role].open += 1;
        if (task.owner === 'Unassigned') summary.unassignedTasks += 1;
        if (task.alert === 'Overdue' || task.escalated) summary.overdueTasks += 1;
      }

      if (role === 'OH@H / Discharge Planner') {
        if (task.status !== 'done') summary.ohaOpen += 1;
        if (typeof task.sla_hours === 'number') summary.ohaHours.push(task.sla_hours);
      }
    });
  });

  summary.ackRate = summary.ackDenom ? Math.round((summary.ackPatients / summary.ackDenom) * 100) : 100;
  summary.slaRate = summary.totalTasks ? Math.round((summary.completedTasks / summary.totalTasks) * 100) : 100;
  const avgOhaHours = summary.ohaHours.length
    ? summary.ohaHours.reduce((acc, hours) => acc + hours, 0) / summary.ohaHours.length
    : 0;
  summary.avgOhaDays = (avgOhaHours / 24).toFixed(1) + 'd';
  summary.topBarriers = Object.entries(summary.barrierCounts)
    .sort((a, b) => b[1] - a[1])
    .slice(0, 5)
    .map(([name, count]) => ({
      name,
      count,
      pct: PATIENTS.length ? Math.round((count / PATIENTS.length) * 100) : 0
    }));
  return summary;
}

let resourceScatterChart = null;
let resourceCategoryChart = null;
let accuracyRiskChart = null;
let accuracyDpqChart = null;
let accuracyShapChart = null;
let auditEventsCache = null;
let ehrQueueCache = null;

function average(values) {
  return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : 0;
}

function prettyFeatureLabel(name) {
  const labels = {
    age: 'Patient Age',
    hemoglobin: 'Min Hemoglobin (g/dL)',
    sodium: 'Min Sodium (mEq/L)',
    dx_count: 'Diagnosis Count',
    wbc: 'White Blood Cells',
    dpq_dx: 'Diagnosis Completeness',
    creatinine: 'Peak Creatinine (mg/dL)',
    dpq_score: 'DPQ Score',
    inr: 'Peak INR',
    abnormal_labs: 'Abnormal Lab Results',
    dpq_dest: 'Discharge Destination Logic',
    dpq_followup: 'Follow-up Specificity',
    dx_category_encoded: 'Diagnosis Category'
  };
  return labels[name] || String(name || '').replaceAll('_', ' ').replace(/\b\w/g, (m) => m.toUpperCase());
}

function prettyDxCategory(name) {
  const labels = {
    Neoplasm: 'Cancer',
    Circulatory: 'Cardiac',
    Respiratory: 'Respiratory',
    'Injury / Poisoning': 'Trauma',
    Digestive: 'GI',
    'Nervous System': 'Neuro',
    'Mental Disorders': 'Psych',
    'Endocrine / Metabolic': 'Metabolic',
    'Genitourinary': 'Renal',
    'External / Supplementary': 'Other',
    'Infectious Disease': 'Other',
    Perinatal: 'Other',
    Other: 'Other'
  };
  return labels[name] || String(name || 'Other');
}

function operationalProxyDays(patient) {
  const eddDays = Number(patient?.edd_days_remaining || 0);
  const overdue = Number(patient?.overdue_tasks || 0);
  const unassigned = Number(patient?.unassigned_tasks || 0);
  const dueSoon = Number(patient?.due_soon_tasks || 0);
  const risk = Number(patient?.alc_risk || 0);
  const eddRiskBoost = patient?.edd_risk ? 1.0 : 0;
  const riskBoost = risk >= 85 ? 0.8 : risk >= 65 ? 0.35 : 0;
  return Math.min(14, Math.max(0, eddDays * 0.45 + overdue * 0.35 + unassigned * 0.2 + dueSoon * 0.15 + eddRiskBoost + riskBoost));
}

function clamp(num, min, max) {
  return Math.min(max, Math.max(min, num));
}

function modelReliability() {
  const auc = Number(META.cv_auc || 0);
  const aucStd = Number(META.cv_auc_std || 0);
  const r2 = Number(META.cv_r2 || 0);
  const r2Std = Number(META.cv_r2_std || 0);
  const corr = Math.abs(Number(META.dpq_alc_r || 0));
  const shapCount = Object.keys(META.shap_importance || {}).length;

  const aucScore = clamp(((auc - 0.5) / 0.45) * 100, 0, 100);
  const regScore = clamp((r2 / 0.6) * 100, 0, 100);
  const corrScore = clamp((corr / 0.2) * 100, 0, 100);
  const stabilityScore = clamp(100 - (aucStd / 0.04) * 35 - (r2Std / 0.2) * 30, 0, 100);
  const explainabilityScore = shapCount >= 8 ? 100 : clamp((shapCount / 8) * 100, 0, 100);

  const score = Math.round(
    aucScore * 0.4 +
    regScore * 0.22 +
    corrScore * 0.14 +
    stabilityScore * 0.14 +
    explainabilityScore * 0.1
  );

  let tone = 'red';
  let label = 'Needs review';
  if (score >= 80) {
    tone = 'green';
    label = 'High reliability';
  } else if (score >= 60) {
    tone = 'yellow';
    label = 'Moderate reliability';
  }

  return {
    score,
    tone,
    label,
    note: `This summary combines classifier AUC, regressor R², correlation strength, fold stability, and SHAP coverage into a simple reliability score.`
  };
}

function auditActorForTask(task, patient, workflow) {
  if (task.owner && !['Unassigned', 'Role queue', 'Completed'].includes(task.owner)) return task.owner;
  if (task.role === 'Physician / Specialist') return workflow?.attending || patient?.attending || 'Dr. Chen';
  if (task.role === 'Social Work') return workflow?.coordinator || patient?.coordinator || 'Case Manager';
  if (task.role === 'OH@H / Discharge Planner') return workflow?.coordinator || patient?.coordinator || 'Discharge Planner';
  if (task.role === 'Discharge Planner') return workflow?.coordinator || patient?.coordinator || 'Discharge Planner';
  if (task.role === 'Bedside Nurse') return 'Assigned RN';
  return task.role || 'System';
}

function auditStatusClass(status) {
  const norm = String(status || '').toLowerCase();
  if (norm === 'completed') return 'completed';
  if (norm === 'accepted') return 'accepted';
  if (norm === 'pending') return 'pending';
  if (norm === 'escalated') return 'escalated';
  return 'queued';
}

function formatAuditTimestamp(date) {
  return new Intl.DateTimeFormat('en-US', {
    hour: '2-digit',
    minute: '2-digit',
    second: '2-digit',
    hour12: false
  }).format(date);
}

function buildAuditEvents() {
  if (auditEventsCache) return auditEventsCache;
  const events = [];
  const rankedPatients = [...PATIENTS].sort((a, b) => (b.alc_risk || 0) - (a.alc_risk || 0)).slice(0, 90);
  const baseTs = new Date();
  let eventIndex = 0;

  const pushEvent = (patient, action, actor, status, source) => {
    events.push({
      timestamp: new Date(baseTs.getTime() - eventIndex * 173000),
      caseId: patient.id,
      action,
      actor,
      status,
      source
    });
    eventIndex += 1;
  };

  rankedPatients.forEach((patient) => {
    const workflow = TASK_BLUEPRINTS[patient.id] || {};
    pushEvent(patient, 'Risk score computed', 'Model engine', 'Completed', 'Model inference');
    pushEvent(patient, 'DPQ score calculated', 'Model engine', 'Completed', 'Model inference');

    if (patient.brief) {
      pushEvent(patient, 'Discharge brief generated', workflow.coordinator || patient.coordinator || 'Case Manager', 'Completed', 'Workflow');
    }

    (workflow.tasks || []).slice(0, 3).forEach((task) => {
      let status = 'Queued';
      if (task.status === 'done') status = 'Completed';
      else if (task.alert === 'Overdue' || task.escalated) status = 'Escalated';
      else if (task.status === 'doing') status = 'Accepted';
      else if (task.owner === 'Unassigned') status = 'Pending';
      pushEvent(patient, task.title, auditActorForTask(task, patient, workflow), status, task.role || 'Workflow');
    });
  });

  auditEventsCache = events.sort((a, b) => b.timestamp - a.timestamp);
  return auditEventsCache;
}

function exportAuditCsv() {
  const rows = buildAuditEvents();
  const csv = [
    ['Timestamp', 'Case ID', 'Action', 'User/System', 'Status', 'Source'].join(','),
    ...rows.map((row) => [
      row.timestamp.toISOString(),
      row.caseId,
      `"${String(row.action).replace(/"/g, '""')}"`,
      `"${String(row.actor).replace(/"/g, '""')}"`,
      row.status,
      `"${String(row.source).replace(/"/g, '""')}"`
    ].join(','))
  ].join('\\n');
  const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = 'earlypath_audit_log.csv';
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
  showToast(`✓ Suggestion log exported — ${rows.length} records`);
}

function renderAuditView() {
  ensureIntelligenceViews();
  ensureSystemViews();
  const events = buildAuditEvents();
  const body = document.getElementById('audit-body');
  const subtitle = document.getElementById('audit-subtitle');
  const count = document.getElementById('audit-count');
  if (subtitle) subtitle.textContent = `${events.length.toLocaleString()} suggested items timestamped`;
  if (count) count.textContent = `${events.filter((row) => row.source === 'Model inference').length} model inference events included`;
  if (!body) return;
  body.innerHTML = '';
  if (!events.length) {
    body.innerHTML = '<tr><td colspan="5" class="audit-empty">No audit events available.</td></tr>';
    return;
  }
  events.slice(0, 180).forEach((event) => {
    const row = document.createElement('tr');
    row.innerHTML = `
      <td class="audit-time">${formatAuditTimestamp(event.timestamp)}</td>
      <td class="audit-case"><a class="audit-case-link" onclick="openPatient('${event.caseId}')">${event.caseId}</a></td>
      <td>${event.action}</td>
      <td>${event.actor}</td>
      <td><span class="audit-status ${auditStatusClass(event.status)}">${event.status}</span></td>
    `;
    body.appendChild(row);
  });
}

function buildEhrEndpoints() {
  return [
    { name: 'Epic EMR (Main Campus)', url: 'epic://main-campus/prd/FHIR/R4', status: 'Connected', latency: '< 1m ago', tone: 'green' },
    { name: 'Ontario Health atHome', url: 'https://ontariohealth/athome/fhir', status: 'Connected', latency: '2 min ago', tone: 'green' },
    { name: 'GP Referral Portal (OTN)', url: 'https://otn-referral/ontario.ca', status: 'Connected', latency: '8 min ago', tone: 'green' },
    { name: 'OLIS Lab Results', url: 'https://olis/ontario.ca/r4', status: 'Connected', latency: '1 min ago', tone: 'green' },
    { name: 'CML Healthcare (Labs)', url: 'https://cml/fhir/r4', status: 'Standby', latency: '18 min ago', tone: 'amber' },
    { name: 'Provincial Drug Repository', url: 'https://pdr/ontario-health/r4', status: 'Standby', latency: '22 min ago', tone: 'amber' }
  ];
}

function buildEhrQueue() {
  if (ehrQueueCache) return ehrQueueCache;
  const candidates = [...PATIENTS]
    .filter((p) => p.brief && (p.edd_risk || p.risk_tier === 'VERY HIGH' || p.risk_tier === 'HIGH'))
    .sort((a, b) => (b.alc_risk || 0) - (a.alc_risk || 0))
    .slice(0, 8);

  ehrQueueCache = candidates.map((patient, idx) => {
    const status = idx % 3 === 0 ? 'Queued' : 'Sent';
    return {
      id: patient.id,
      diagnosis: patient.admission_dx,
      acuity: String(patient.risk_tier || 'HIGH'),
      acuityTone: ['VERY HIGH', 'HIGH'].includes(patient.risk_tier) ? 'red' : patient.risk_tier === 'MEDIUM' ? 'amber' : 'green',
      status,
      pushable: true
    };
  });
  return ehrQueueCache;
}

function syncEhrEndpoint(name) {
  showToast(`✓ Suggested sync review opened: ${name}`);
}

function syncEhrNow(caseId) {
  const queue = buildEhrQueue();
  const item = queue.find((row) => row.id === caseId);
  if (item) item.status = 'Sent';
  renderEhrView();
  showToast(`✓ Suggested FHIR handoff sent: ${caseId}`);
}

function syncAllEhr() {
  buildEhrQueue().forEach((row) => {
    row.status = 'Sent';
  });
  renderEhrView();
  showToast('✓ Suggested sync review completed across all endpoints');
}

function renderEhrView() {
  ensureSystemViews();
  const endpoints = buildEhrEndpoints();
  const queue = buildEhrQueue();
  const transmitted = 411;
  const endpointBody = document.getElementById('ehr-endpoint-body');
  const queueBody = document.getElementById('ehr-queue-body');
  const txEl = document.getElementById('ehr-transmitted');
  const lastSyncEl = document.getElementById('ehr-last-sync');
  const uptimeEl = document.getElementById('ehr-uptime');
  const connectedEl = document.getElementById('ehr-connected');
  const queueCountEl = document.getElementById('ehr-queue-count');
  if (txEl) txEl.textContent = transmitted.toLocaleString();
  if (lastSyncEl) lastSyncEl.textContent = '2m';
  if (uptimeEl) uptimeEl.textContent = '99.8%';
  if (connectedEl) connectedEl.textContent = '✓';
  if (queueCountEl) queueCountEl.textContent = 'High-risk patients pending suggested transmission review';

  if (endpointBody) {
    endpointBody.innerHTML = '';
    endpoints.forEach((endpoint) => {
      const row = document.createElement('div');
      row.className = 'ehr-endpoint-row';
      row.innerHTML = `
        <div class="ehr-endpoint-main">
          <span class="ehr-dot ${endpoint.tone}"></span>
          <div>
            <div class="ehr-endpoint-name">${endpoint.name}</div>
            <div class="ehr-endpoint-url">${endpoint.url}</div>
          </div>
        </div>
        <div class="ehr-endpoint-status ${endpoint.tone === 'amber' ? 'amber' : ''}">${endpoint.status}<div class="ehr-endpoint-latency">${endpoint.latency}</div></div>
        <button class="ehr-mini-btn" onclick="syncEhrEndpoint('${endpoint.name.replace(/'/g, "\\'")}')">Sync</button>
      `;
      endpointBody.appendChild(row);
    });
  }

  if (queueBody) {
    queueBody.innerHTML = '';
    queue.forEach((item) => {
      const row = document.createElement('tr');
      row.innerHTML = `
        <td class="ehr-case">${item.id}</td>
        <td class="ehr-dx">${item.diagnosis}</td>
        <td><span class="ehr-badge ${item.acuityTone}">${item.acuity}</span></td>
        <td><span class="ehr-queue-status ${item.status === 'Sent' ? 'sent' : 'queued'}">${item.status}</span></td>
        <td><button class="ehr-push-btn" onclick="syncEhrNow('${item.id}')">Review &amp; Send</button></td>
      `;
      queueBody.appendChild(row);
    });
  }
}

function samplePatients(maxPoints) {
  if (PATIENTS.length <= maxPoints) return [...PATIENTS];
  const step = Math.ceil(PATIENTS.length / maxPoints);
  return PATIENTS.filter((_, idx) => idx % step === 0).slice(0, maxPoints);
}

function ensureSystemViews() {
  const systemLabel = [...document.querySelectorAll('.sidebar-label')].find((el) => el.textContent.trim() === 'System');
  const systemSection = systemLabel ? systemLabel.parentElement : null;
  if (!systemSection) return;
  const navItems = [...systemSection.querySelectorAll('.nav-item')];
  const auditNav = navItems[0];
  const ehrNav = navItems[1];

  if (auditNav) {
    auditNav.id = 'nav-audit';
    auditNav.onclick = () => showView('audit');
    auditNav.innerHTML = '<span class="nav-icon">🧾</span> Audit Log';
  }
  if (ehrNav) {
    ehrNav.id = 'nav-ehr';
    ehrNav.onclick = () => showView('ehr');
    ehrNav.innerHTML = '<span class="nav-icon">🔌</span> EHR Sync <span class="nav-badge nb-green">Live</span>';
  }

  if (!document.getElementById('view-audit')) {
    const mainContent = document.getElementById('main-content');
    if (!mainContent) return;
    const view = document.createElement('div');
    view.className = 'view';
    view.id = 'view-audit';
    view.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-title">Audit Log</div>
          <div class="audit-sub" id="audit-subtitle">Suggested items timestamped</div>
        </div>
      </div>
      <div class="audit-toolbar">
        <div class="audit-sub" id="audit-count">Model inference events included</div>
        <button class="audit-export-btn" onclick="exportAuditCsv()">Export Suggestions CSV</button>
      </div>
      <div class="audit-card">
        <div class="audit-card-head">
          <div class="audit-card-title"><span>🔎</span><span>Suggestion History</span></div>
          <div class="audit-card-sub">Sorted newest first · includes model inference events</div>
        </div>
        <div class="audit-table-wrap">
          <table class="audit-table">
            <thead>
              <tr>
                <th>Timestamp</th>
                <th>Case ID</th>
                <th>Item</th>
                <th>User/System</th>
                <th>Status</th>
              </tr>
            </thead>
            <tbody id="audit-body"></tbody>
          </table>
        </div>
      </div>
    `;
    mainContent.appendChild(view);
  }

  if (!document.getElementById('view-ehr')) {
    const mainContent = document.getElementById('main-content');
    if (!mainContent) return;
    const view = document.createElement('div');
    view.className = 'view';
    view.id = 'view-ehr';
    view.innerHTML = `
      <div class="ehr-toolbar">
        <div>
          <div class="page-title">EHR Sync Dashboard</div>
          <div class="ehr-sub">FHIR R4 · HL7 v2.7 · Ontario Health connectivity</div>
        </div>
        <button class="ehr-sync-btn" onclick="syncAllEhr()">Review All</button>
      </div>
      <div class="intel-stats">
        <div class="intel-stat green"><div class="intel-num" id="ehr-connected">Connected</div><div class="intel-label">Epic ADT Connected</div><div class="intel-sub">FHIR R4 · HL7 v2.7</div></div>
        <div class="intel-stat"><div class="intel-num" id="ehr-transmitted">-</div><div class="intel-label">Briefs Transmitted</div><div class="intel-sub">Last 30h · EDS queued</div></div>
        <div class="intel-stat amber"><div class="intel-num" id="ehr-last-sync">-</div><div class="intel-label">Last Sync</div><div class="intel-sub">Auto-sync every 5 min</div></div>
        <div class="intel-stat green"><div class="intel-num" id="ehr-uptime">-</div><div class="intel-label">Uptime (30d)</div><div class="intel-sub">SLA 99.0%</div></div>
      </div>
      <div class="ehr-section">
        <div class="ehr-section-head">
          <div class="ehr-section-title"><span>🔌</span><span>Connected Endpoints</span></div>
          <div class="ehr-section-sub">FHIR R4 · Auto-sync every 5 min</div>
        </div>
        <div class="ehr-endpoint-list" id="ehr-endpoint-body"></div>
      </div>
      <div class="ehr-section">
        <div class="ehr-section-head">
          <div class="ehr-section-title"><span>📤</span><span>Suggested FHIR Queue</span></div>
          <div class="ehr-section-sub" id="ehr-queue-count">High-risk patients with suggested transmission review</div>
        </div>
        <div class="ehr-table-wrap">
          <table class="ehr-table">
            <thead>
              <tr>
                <th>Case ID</th>
                <th>Diagnosis</th>
                <th>Risk</th>
                <th>Status</th>
                <th>Suggested Action</th>
              </tr>
            </thead>
            <tbody id="ehr-queue-body"></tbody>
          </table>
        </div>
      </div>
    `;
    mainContent.appendChild(view);
  }
}

function ensureIntelligenceViews() {
  const mainContent = document.getElementById('main-content');
  const resourceNav = document.getElementById('nav-resource') || document.getElementById('nav-analytics');
  if (!resourceNav || !mainContent) return;

  const resourceIcon = resourceNav.querySelector('.nav-icon');
  resourceNav.id = 'nav-resource';
  resourceNav.onclick = () => showView('resource');
  resourceNav.innerHTML = `${resourceIcon ? resourceIcon.outerHTML : '<span class="nav-icon">📉</span>'} Analytics`;

  if (!document.getElementById('nav-accuracy')) {
    const accuracyNav = document.createElement('div');
    accuracyNav.className = 'nav-item';
    accuracyNav.id = 'nav-accuracy';
    accuracyNav.onclick = () => showView('accuracy');
    accuracyNav.innerHTML = '<span class="nav-icon">🎯</span> Model Accuracy';
    resourceNav.insertAdjacentElement('afterend', accuracyNav);
  }

  if (!document.getElementById('view-resource')) {
    const view = document.createElement('div');
    view.className = 'view';
    view.id = 'view-resource';
    view.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-title">Resource Utilisation Analytics</div>
          <div class="resource-page-sub" id="resource-subtitle">n=${Number(META.n_patients || 0).toLocaleString()} MIMIC-III admissions</div>
        </div>
      </div>
      <div class="intel-stats">
        <div class="intel-stat"><div class="intel-num" id="resource-auc">-</div><div class="intel-label">ALC Model CV AUC</div><div class="intel-sub" id="resource-auc-sub">5-fold, no LOS leakage</div></div>
        <div class="intel-stat red"><div class="intel-num" id="resource-corr">-</div><div class="intel-label">DPQ-ALC Correlation</div><div class="intel-sub" id="resource-corr-sub">p-value · stat sig</div></div>
        <div class="intel-stat amber"><div class="intel-num" id="resource-dpq">-</div><div class="intel-label">Avg DPQ Score</div><div class="intel-sub" id="resource-dpq-sub">Cohort mean</div></div>
        <div class="intel-stat green"><div class="intel-num" id="resource-proxy">-</div><div class="intel-label">Avg Proxy ALC Days</div><div class="intel-sub" id="resource-proxy-sub">Acuity-adjusted</div></div>
      </div>
      <div class="intel-grid-2">
        <div class="card">
          <div class="card-header"><span>📉</span><span class="card-title">DPQ Score vs Proxy ALC Days</span><span class="card-sub" id="resource-sample-size">sampled admissions</span></div>
          <div class="card-body" style="height:360px"><canvas id="resourceScatterChart"></canvas></div>
        </div>
        <div class="card">
          <div class="card-header"><span>🚧</span><span class="card-title">Discharge Barriers</span></div>
          <div class="card-body"><div id="resource-barrier-body"></div></div>
        </div>
      </div>
      <div class="intel-grid-eq">
        <div class="card">
          <div class="card-header"><span>📊</span><span class="card-title">ALC Risk by Diagnosis Category</span></div>
          <div class="card-body" style="height:320px"><canvas id="resourceCategoryChart"></canvas></div>
        </div>
        <div class="card resource-calc-card">
          <div class="card-header"><span class="card-title">Resource Release Calculator</span></div>
          <div class="card-body resource-calc-body">
            <div class="mini-form-row"><span>Daily ALC patients</span><input id="calc-daily-patients" type="number" value="45"></div>
            <div class="mini-form-row"><span>Current avg DPQ</span><input id="calc-current-dpq" type="number" value="71"></div>
            <div class="mini-form-row"><span>Target DPQ</span><input id="calc-target-dpq" type="number" value="82"></div>
            <div class="calc-result">
              <div class="calc-k">ALC days saved per admission</div><div class="calc-v" id="calc-days-saved">-</div>
              <div class="calc-k">Beds freed per day</div><div class="calc-v" id="calc-beds-freed">-</div>
              <div class="calc-k">Extra patients / year</div><div class="calc-v" id="calc-extra-patients">-</div>
              <div class="intel-note" id="calc-note"></div>
            </div>
          </div>
        </div>
      </div>
    `;
    mainContent.appendChild(view);
  }

  if (!document.getElementById('view-accuracy')) {
    const view = document.createElement('div');
    view.className = 'view';
    view.id = 'view-accuracy';
    view.innerHTML = `
      <div class="page-header">
        <div>
          <div class="page-title">Model Accuracy &amp; Validity</div>
          <div class="page-sub">Transparent performance reporting — real MIMIC-III data</div>
        </div>
      </div>
      <div class="accuracy-hero">
        <div class="accuracy-hero-top">
          <div class="accuracy-hero-title"><span class="accuracy-dot"></span>Model Performance</div>
          <div class="accuracy-badge">Real MIMIC-III dataset</div>
        </div>
        <div class="accuracy-kpi-row">
          <div class="accuracy-kpi">
            <div class="accuracy-meta">ALC classifier</div>
            <div class="accuracy-value green" id="accuracy-auc">-</div>
            <div class="accuracy-caption" id="accuracy-auc-sub">5-fold CV AUC</div>
          </div>
          <div class="accuracy-kpi">
            <div class="accuracy-meta">ALC days regressor</div>
            <div class="accuracy-value amber" id="accuracy-r2">-</div>
            <div class="accuracy-caption" id="accuracy-r2-sub">5-fold CV R²</div>
          </div>
          <div class="accuracy-kpi">
            <div class="accuracy-meta">Validity check</div>
            <div class="accuracy-value slate" id="accuracy-r">-</div>
            <div class="accuracy-caption" id="accuracy-r-sub">Pearson r</div>
          </div>
        </div>
        <div class="accuracy-note" id="accuracy-note">Clinical decision support only — not autonomous decisions.</div>
      </div>
      <div class="intel-grid-eq">
        <div class="card">
          <div class="card-header"><span>📊</span><span class="card-title">Predicted ALC Risk Distribution</span></div>
          <div class="card-body" style="height:320px"><canvas id="accuracyRiskChart"></canvas></div>
        </div>
        <div class="card">
          <div class="card-header"><span>📊</span><span class="card-title">DPQ Score Distribution</span></div>
          <div class="card-body" style="height:320px"><canvas id="accuracyDpqChart"></canvas></div>
        </div>
      </div>
      <div class="card">
        <div class="card-header"><span>🔍</span><span class="card-title">Top Model Drivers</span></div>
        <div class="card-body" style="height:320px"><canvas id="accuracyShapChart"></canvas></div>
      </div>
    `;
    mainContent.appendChild(view);
  }

  ['calc-daily-patients', 'calc-current-dpq', 'calc-target-dpq'].forEach((id) => {
    const input = document.getElementById(id);
    if (input && !input.dataset.bound) {
      input.addEventListener('input', renderResourceAnalytics);
      input.dataset.bound = 'true';
    }
  });
}

function renderResourceAnalytics() {
  ensureIntelligenceViews();
  const avgDpq = average(PATIENTS.map((p) => Number(p.dpq || 0)));
  const avgProxy = average(PATIENTS.map((p) => operationalProxyDays(p)));
  const sample = samplePatients(500);
  document.getElementById('resource-auc').textContent = Number(META.cv_auc || 0).toFixed(2);
  document.getElementById('resource-auc-sub').textContent = '5-fold, no LOS leakage';
  document.getElementById('resource-corr').textContent = Number(META.dpq_alc_r || 0).toFixed(4);
  document.getElementById('resource-corr-sub').textContent = `p=${Number(META.dpq_alc_p || 0).toFixed(3)} · stat sig`;
  document.getElementById('resource-dpq').textContent = avgDpq.toFixed(1);
  document.getElementById('resource-dpq-sub').textContent = 'Cohort mean';
  document.getElementById('resource-proxy').textContent = avgProxy.toFixed(2);
  document.getElementById('resource-proxy-sub').textContent = 'Acuity-adjusted';
  document.getElementById('resource-subtitle').textContent = `n=${Number(META.n_patients || 0).toLocaleString()} MIMIC-III admissions · DPQ-ALC r=${Number(META.dpq_alc_r || 0).toFixed(3)} · p=${Number(META.dpq_alc_p || 0).toFixed(3)}`;
  document.getElementById('resource-sample-size').textContent = `${sample.length.toLocaleString()} sampled admissions`;

  const categoryColors = {
    Cancer: 'rgba(239,68,68,0.45)',
    Other: 'rgba(148,163,184,0.45)',
    Cardiac: 'rgba(59,130,246,0.5)',
    Trauma: 'rgba(245,158,11,0.5)',
    Respiratory: 'rgba(16,185,129,0.5)',
    Renal: 'rgba(99,102,241,0.5)',
    GI: 'rgba(168,85,247,0.5)',
    Neuro: 'rgba(124,58,237,0.5)',
    Psych: 'rgba(100,116,139,0.5)',
    Metabolic: 'rgba(71,85,105,0.5)'
  };
  const categoryOrder = ['Cancer', 'Other', 'Cardiac', 'Trauma', 'Respiratory', 'Renal', 'GI', 'Neuro', 'Psych', 'Metabolic'];
  const scatterGroups = new Map();
  sample.forEach((p) => {
    const cat = prettyDxCategory(p.dx_category);
    if (!scatterGroups.has(cat)) scatterGroups.set(cat, []);
    scatterGroups.get(cat).push({
      x: p.dpq,
      y: operationalProxyDays(p),
      label: p.id,
      cat
    });
  });
  const scatterDatasets = [...scatterGroups.entries()]
    .sort((a, b) => {
      const aIdx = categoryOrder.indexOf(a[0]);
      const bIdx = categoryOrder.indexOf(b[0]);
      return (aIdx === -1 ? 999 : aIdx) - (bIdx === -1 ? 999 : bIdx);
    })
    .map(([cat, points]) => ({
      label: cat.toUpperCase(),
      data: points,
      backgroundColor: categoryColors[cat] || 'rgba(29,78,216,0.45)',
      borderColor: categoryColors[cat] || 'rgba(29,78,216,0.45)',
      pointRadius: 3,
      pointHoverRadius: 5
    }));
  const scatterCtx = document.getElementById('resourceScatterChart').getContext('2d');
  if (resourceScatterChart) resourceScatterChart.destroy();
  resourceScatterChart = new Chart(scatterCtx, {
    type: 'scatter',
    data: {
      datasets: scatterDatasets
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { position: 'bottom', labels: { font: { size: 10 }, boxWidth: 10, usePointStyle: true, pointStyle: 'rect' } },
        tooltip: { callbacks: { label: (d) => `${d.raw.label}: ${d.dataset.label} · DPQ ${d.parsed.x} · Proxy ALC ${d.parsed.y.toFixed(1)}d` } }
      },
      scales: {
        x: { title: { display: true, text: 'DPQ Score' }, min: 0, max: 100 },
        y: { title: { display: true, text: 'Proxy ALC Days' }, beginAtZero: true }
      }
    }
  });

  const barrierBody = document.getElementById('resource-barrier-body');
  const summary = buildLiveSummary();
  barrierBody.innerHTML = '';
  summary.topBarriers.forEach((barrier) => {
    const row = document.createElement('div');
    row.className = 'barrier-row';
    row.innerHTML = `<span class="barrier-name">${barrier.name}</span><div class="barrier-bar"><div class="bb-fill" style="width:${Math.max(12, barrier.pct)}%"></div></div><span class="barrier-pct">${barrier.pct}%</span>`;
    barrierBody.appendChild(row);
  });

  const categoryStats = new Map();
  PATIENTS.forEach((p) => {
    const cat = prettyDxCategory(p.dx_category);
    if (!categoryStats.has(cat)) {
      categoryStats.set(cat, { dpqSum: 0, alcSum: 0, count: 0 });
    }
    const row = categoryStats.get(cat);
    row.dpqSum += Number(p.dpq || 0);
    row.alcSum += Number(p.alc_risk || 0);
    row.count += 1;
  });
  const orderedCategoryStats = categoryOrder
    .filter((cat) => categoryStats.has(cat))
    .map((cat) => {
      const row = categoryStats.get(cat);
      return {
        cat,
        avg_dpq: row.count ? row.dpqSum / row.count : 0,
        avg_alc: row.count ? row.alcSum / row.count : 0
      };
    });

  const categoryCtx = document.getElementById('resourceCategoryChart').getContext('2d');
  if (resourceCategoryChart) resourceCategoryChart.destroy();
  resourceCategoryChart = new Chart(categoryCtx, {
    type: 'bar',
    data: {
      labels: orderedCategoryStats.map((c) => c.cat.toUpperCase()),
      datasets: [
        { label: 'Avg DPQ', data: orderedCategoryStats.map((c) => c.avg_dpq), backgroundColor: 'rgba(99,102,241,0.75)' },
        { label: 'Avg ALC Risk', data: orderedCategoryStats.map((c) => c.avg_alc), backgroundColor: 'rgba(251,146,60,0.65)' }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: 'bottom', labels: { font: { size: 10 }, boxWidth: 10 } } },
      scales: { y: { beginAtZero: true }, x: { ticks: { font: { size: 10 } } } }
    }
  });

  const dailyPatients = Number(document.getElementById('calc-daily-patients').value || 0);
  const currentDpq = Number(document.getElementById('calc-current-dpq').value || avgDpq);
  const targetDpq = Number(document.getElementById('calc-target-dpq').value || currentDpq);
  const slope = Math.abs(Number(META.dpq_alc_r || 0));
  const impactScale = Math.max(0.6, Math.min(1.0, slope * 2.4));
  const daysSaved = Math.max(0, (targetDpq - currentDpq) / 100) * avgProxy * impactScale;
  const bedsFreed = dailyPatients * daysSaved / 7;
  const extraPatients = bedsFreed * 365;
  document.getElementById('calc-days-saved').textContent = `${daysSaved.toFixed(2)}d`;
  document.getElementById('calc-beds-freed').textContent = bedsFreed.toFixed(2);
  document.getElementById('calc-extra-patients').textContent = `~${Math.round(extraPatients).toLocaleString()}`;
  document.getElementById('calc-note').textContent = `Based on normalized operational proxy days and r=${Number(META.dpq_alc_r || 0).toFixed(3)} slope · Conservative estimate`;
}

function renderAccuracyView() {
  ensureIntelligenceViews();
  const auc = Number(META.cv_auc || 0);
  const aucStd = Number(META.cv_auc_std || 0);
  const r2 = Number(META.cv_r2 || 0);
  const r2Std = Number(META.cv_r2_std || 0);
  const corr = Number(META.dpq_alc_r || 0);
  const corrP = Number(META.dpq_alc_p || 0);
  const featureCount = Object.keys(META.shap_importance || {}).length;
  const explainedPct = Math.max(0, corr * corr * 100);

  document.getElementById('accuracy-auc').textContent = `${auc.toFixed(2)} ± ${aucStd.toFixed(3)}`;
  document.getElementById('accuracy-auc-sub').textContent = `5-fold CV AUC${featureCount ? ` · ${featureCount} features` : ''}`;
  document.getElementById('accuracy-r2').textContent = r2.toFixed(3);
  document.getElementById('accuracy-r2-sub').textContent = `5-fold CV R²${r2Std ? ` ± ${r2Std.toFixed(3)}` : ''}`;
  document.getElementById('accuracy-r').textContent = corr.toFixed(4);
  document.getElementById('accuracy-r-sub').textContent = `Pearson r · p=${corrP.toFixed(3)}`;
  document.getElementById('accuracy-note').innerHTML = `Assessment: AUC <strong>${auc.toFixed(3)}</strong> is clinically useful for stratification. DPQ-ALC r=<strong>${corr.toFixed(3)}</strong> is real but explains only <strong>${explainedPct.toFixed(1)}%</strong> of variance. Prospective validation required before clinical deployment. <strong>Clinical decision support only — not autonomous decisions.</strong>`;

  const riskBuckets = ['0-10','10-20','20-30','30-40','40-50','50-60','60-70','70-80','80-90','90-100'];
  const riskCounts = Array(riskBuckets.length).fill(0);
  PATIENTS.forEach((p) => {
    const idx = Math.min(9, Math.max(0, Math.floor((p.alc_risk || 0) / 10)));
    riskCounts[idx] += 1;
  });

  const dpqBuckets = ['20-30','30-40','40-50','50-60','60-70','70-80','80-90','90+'];
  const dpqCounts = Array(dpqBuckets.length).fill(0);
  PATIENTS.forEach((p) => {
    const score = Number(p.dpq || 0);
    const idx = score >= 90 ? 7 : Math.max(0, Math.min(6, Math.floor((score - 20) / 10)));
    dpqCounts[idx] += 1;
  });

  const riskCtx = document.getElementById('accuracyRiskChart').getContext('2d');
  if (accuracyRiskChart) accuracyRiskChart.destroy();
  accuracyRiskChart = new Chart(riskCtx, {
    type: 'bar',
    data: {
      labels: riskBuckets,
      datasets: [{
        label: 'Patients',
        data: riskCounts,
        backgroundColor: riskBuckets.map((_, idx) => idx < 4 ? 'rgba(34,197,94,0.65)' : idx < 7 ? 'rgba(251,146,60,0.65)' : 'rgba(239,68,68,0.65)')
      }]
    },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } }
  });

  const dpqCtx = document.getElementById('accuracyDpqChart').getContext('2d');
  if (accuracyDpqChart) accuracyDpqChart.destroy();
  accuracyDpqChart = new Chart(dpqCtx, {
    type: 'bar',
    data: { labels: dpqBuckets, datasets: [{ label: 'Patients', data: dpqCounts, backgroundColor: 'rgba(99,102,241,0.75)' }] },
    options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true } } }
  });

  const shapCtx = document.getElementById('accuracyShapChart').getContext('2d');
  if (accuracyShapChart) accuracyShapChart.destroy();
  const shapEntries = Object.entries(META.shap_importance || {}).sort((a,b) => b[1]-a[1]).slice(0, 10);
  accuracyShapChart = new Chart(shapCtx, {
    type: 'bar',
    data: {
      labels: shapEntries.map(([name]) => prettyFeatureLabel(name)),
      datasets: [{ label: 'Mean |SHAP|', data: shapEntries.map(([, value]) => value), backgroundColor: 'rgba(59,130,246,0.8)' }]
    },
    options: {
      indexAxis: 'y',
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { display: false } },
      scales: { x: { beginAtZero: true } }
    }
  });
}

function refreshChrome() {
  const summary = buildLiveSummary();
  const navBadge = document.getElementById('nav-high-badge');
  if (navBadge) navBadge.textContent = String(summary.highRisk);

  const sidebar = document.getElementById('sidebar-status');
  if (sidebar) {
    const reliability = modelReliability();
    sidebar.innerHTML = [
      '<div class="perf-monitor">',
      '<div style="font-family:var(--mono);font-size:9px;letter-spacing:.14em;text-transform:uppercase;color:var(--dim);margin-bottom:6px">Performance monitor</div>',
      '<div style="color:var(--green)">● Model loaded</div>',
      '<div class="perf-reliability">',
      `<span class="perf-pill ${reliability.tone}">${reliability.label}</span>`,
      `<span class="perf-score">${reliability.score}/100</span>`,
      '</div>',
      `<div>AUC: ${Number(META.cv_auc).toFixed(3)} ± ${Number(META.cv_auc_std || 0).toFixed(3)}</div>`,
      `<div>R²: ${Number(META.cv_r2).toFixed(3)}</div>`,
      `<div>r(DPQ, ALC): ${Number(META.dpq_alc_r).toFixed(3)}</div>`,
      `<div>Scored cohort: ${Number(META.n_patients || 0).toLocaleString()}</div>`,
      `<div>Current worklist: ${PATIENTS.length}</div>`,
      '<div class="perf-legend">',
      '<div class="perf-legend-row"><span class="perf-dot green"></span><span>Green: reliable at 80-100</span></div>',
      '<div class="perf-legend-row"><span class="perf-dot yellow"></span><span>Yellow: caution at 60-79</span></div>',
      '<div class="perf-legend-row"><span class="perf-dot red"></span><span>Red: review below 60</span></div>',
      '</div>',
      `<div class="perf-note">${reliability.note}</div>`,
      '</div>'
    ].join('');
  }

  const note = document.querySelector('#patient-table-card .table-note');
  if (note) {
    const visible = typeof window.__visibleWardCount === 'number' ? window.__visibleWardCount : PATIENTS.length;
    const pageStart = typeof window.__pageStart === 'number' ? window.__pageStart : (visible ? 1 : 0);
    const pageEnd = typeof window.__pageEnd === 'number' ? window.__pageEnd : visible;
    note.textContent = `Sortable ward worklist derived from the latest scored cohort. Showing ${pageStart.toLocaleString()}–${pageEnd.toLocaleString()} of ${visible.toLocaleString()} filtered patients from ${PATIENTS.length.toLocaleString()} operational patients (${Number(META.n_patients || 0).toLocaleString()} model-scored records).`;
  }

  const highRiskSub = document.getElementById('stat-highrisk-sub');
  if (highRiskSub) {
    highRiskSub.textContent = 'Immediate discharge planning required';
  }
}

const wardState = {
  search: '',
  tier: 'ALL',
  sort: 'risk_desc',
  queueFilter: 'ALL',
  page: 1,
  pageSize: 50
};

function ensureSummaryCards() {
  const mappings = [
    { anchorId: 'planner-focus-title', filter: 'UNASSIGNED', id: 'summary-unassigned-card' },
    { anchorId: 'huddle-focus-title', filter: 'EDD_RISK', id: 'summary-edd-card' },
    { anchorId: 'escalation-focus-title', filter: 'OVERDUE', id: 'summary-overdue-card' }
  ];

  mappings.forEach(({ anchorId, filter, id }) => {
    const anchor = document.getElementById(anchorId);
    const card = anchor ? anchor.closest('.alert-card') : null;
    if (!card) return;
    card.id = id;
    card.dataset.filter = filter;
    card.classList.add('summary-card-clickable');
    if (!card.dataset.bound) {
      card.addEventListener('click', () => {
        wardState.queueFilter = filter;
        wardState.page = 1;
        renderWard();
      });
      card.dataset.bound = 'true';
    }
  });
}

function ensureQueuePills() {
  const pills = document.querySelectorAll('#view-ward .queue-pills .queue-pill');
  if (!pills.length) return;
  const configs = [
    { key: 'ALL', id: 'pill-all-btn' },
    { key: 'UNASSIGNED', id: 'pill-unassigned-btn' },
    { key: 'OVERDUE', id: 'pill-overdue-btn' },
    { key: 'EDD_RISK', id: 'pill-risk-btn' }
  ];

  pills.forEach((pill, idx) => {
    const config = configs[idx];
    if (!config) return;
    pill.id = config.id;
    pill.dataset.filter = config.key;
    if (!pill.dataset.bound) {
      pill.addEventListener('click', () => {
        wardState.queueFilter = config.key;
        wardState.page = 1;
        renderWard();
      });
      pill.dataset.bound = 'true';
    }
  });
}

function ensureWardControls() {
  if (document.getElementById('ward-controls-host')) return;
  const toolbar = document.querySelector('#view-ward .queue-toolbar');
  const card = document.getElementById('patient-table-card');
  if (!card) return;
  const host = document.createElement('div');
  host.id = 'ward-controls-host';
  host.style.cssText = 'display:flex;gap:10px;align-items:center;flex-wrap:wrap;margin:0 0 14px 0;';
  host.innerHTML = `
    <input id="ward-search" placeholder="Search case, diagnosis, destination..." style="flex:1;min-width:260px;padding:8px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);font-family:var(--sans)">
    <select id="ward-tier-filter" style="padding:8px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);font-family:var(--sans)">
      <option value="ALL">All tiers</option>
      <option value="VERY HIGH">Very high</option>
      <option value="HIGH">High</option>
      <option value="MEDIUM">Medium</option>
      <option value="LOW">Low</option>
    </select>
    <select id="ward-sort" style="padding:8px 10px;border:1px solid var(--border);border-radius:6px;font-size:12px;background:var(--surface);font-family:var(--sans)">
      <option value="risk_desc">Sort: ALC risk ↓</option>
      <option value="risk_asc">Sort: ALC risk ↑</option>
      <option value="edd_asc">Sort: Earliest EDD</option>
      <option value="dpq_desc">Sort: DPQ ↓</option>
      <option value="tasks_desc">Sort: Open tasks ↓</option>
      <option value="overdue_desc">Sort: Overdue ↓</option>
      <option value="age_desc">Sort: Age ↓</option>
    </select>
    <div id="ward-visible-count" style="font-size:11px;color:var(--muted);margin-left:auto"></div>
  `;
  if (toolbar && toolbar.parentNode) {
    toolbar.parentNode.insertBefore(host, card);
  } else {
    card.parentNode.insertBefore(host, card);
  }

  document.getElementById('ward-search').addEventListener('input', (e) => {
    wardState.search = e.target.value || '';
    wardState.page = 1;
    renderWard();
  });
  document.getElementById('ward-tier-filter').addEventListener('change', (e) => {
    wardState.tier = e.target.value;
    wardState.page = 1;
    renderWard();
  });
  document.getElementById('ward-sort').addEventListener('change', (e) => {
    wardState.sort = e.target.value;
    wardState.page = 1;
    renderWard();
  });
}

function ensureWardPagination() {
  if (document.getElementById('ward-pagination-host')) return;
  const card = document.getElementById('patient-table-card');
  if (!card) return;
  const cardBody = card.querySelector('.card-body');
  if (!cardBody) return;
  const host = document.createElement('div');
  host.id = 'ward-pagination-host';
  host.style.cssText = 'display:flex;align-items:center;justify-content:center;flex-wrap:wrap;margin-top:12px;padding-top:10px;border-top:1px solid var(--border);';
  cardBody.appendChild(host);
}

function renderWardPagination(totalRows) {
  ensureWardPagination();
  const host = document.getElementById('ward-pagination-host');
  if (!host) return;

  const totalPages = Math.max(1, Math.ceil(totalRows / wardState.pageSize));
  wardState.page = Math.min(Math.max(1, wardState.page), totalPages);
  const start = totalRows === 0 ? 0 : (wardState.page - 1) * wardState.pageSize + 1;
  const end = Math.min(totalRows, wardState.page * wardState.pageSize);

  const pageButtons = [];
  const startPage = Math.max(1, wardState.page - 1);
  const endPage = Math.min(totalPages, startPage + 2);
  for (let page = startPage; page <= endPage; page += 1) {
    pageButtons.push(`
      <button
        data-page="${page}"
        style="min-width:32px;height:28px;padding:0 8px;border-radius:6px;border:1px solid ${page === wardState.page ? 'var(--blue)' : 'var(--border)'};background:${page === wardState.page ? 'var(--blue)' : 'var(--surface)'};color:${page === wardState.page ? '#fff' : 'var(--muted)'};font-size:12px;font-weight:600;cursor:pointer;font-family:var(--sans)"
      >${page}</button>
    `);
  }

  host.innerHTML = `
    <div style="display:flex;gap:6px;align-items:center;justify-content:center;flex-wrap:wrap;width:100%">
      <button
        id="ward-prev-page"
        style="min-width:32px;height:28px;padding:0 8px;border-radius:6px;border:1px solid var(--border);background:var(--surface);color:var(--muted);font-size:14px;font-weight:600;cursor:${wardState.page <= 1 ? 'default' : 'pointer'};opacity:${wardState.page <= 1 ? 0.45 : 1};font-family:var(--sans)"
      >‹</button>
      ${pageButtons.join('')}
      <button
        id="ward-next-page"
        style="min-width:32px;height:28px;padding:0 8px;border-radius:6px;border:1px solid var(--border);background:var(--surface);color:var(--muted);font-size:14px;font-weight:600;cursor:${wardState.page >= totalPages ? 'default' : 'pointer'};opacity:${wardState.page >= totalPages ? 0.45 : 1};font-family:var(--sans)"
      >›</button>
      <div style="font-size:11px;color:var(--muted);font-weight:500;margin-left:6px;white-space:nowrap">
        ${start.toLocaleString()}–${end.toLocaleString()} of ${totalRows.toLocaleString()}
      </div>
    </div>
  `;

  host.querySelectorAll('[data-page]').forEach((button) => {
    button.addEventListener('click', () => {
      const nextPage = Number(button.getAttribute('data-page'));
      if (!Number.isFinite(nextPage) || nextPage === wardState.page) return;
      wardState.page = nextPage;
      renderWard();
      host.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });
  });

  const prevButton = document.getElementById('ward-prev-page');
  if (prevButton) {
    prevButton.addEventListener('click', () => {
      if (wardState.page <= 1) return;
      wardState.page -= 1;
      renderWard();
      host.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });
  }

  const nextButton = document.getElementById('ward-next-page');
  if (nextButton) {
    nextButton.addEventListener('click', () => {
      if (wardState.page >= totalPages) return;
      wardState.page += 1;
      renderWard();
      host.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
    });
  }
}

function filteredWardPatients() {
  const query = wardState.search.trim().toLowerCase();
  let rows = [...PATIENTS];

  if (wardState.queueFilter === 'UNASSIGNED') {
    rows = rows.filter((p) => (p.unassigned_tasks || 0) > 0);
  } else if (wardState.queueFilter === 'OVERDUE') {
    rows = rows.filter((p) => (p.overdue_tasks || 0) > 0);
  } else if (wardState.queueFilter === 'EDD_RISK') {
    rows = rows.filter((p) => Boolean(p.edd_risk));
  }

  if (wardState.tier !== 'ALL') {
    rows = rows.filter((p) => p.risk_tier === wardState.tier);
  }
  if (query) {
    rows = rows.filter((p) => [
      p.id,
      p.admission_dx,
      p.predicted_dest,
      p.coordinator,
      p.attending
    ].some((value) => String(value || '').toLowerCase().includes(query)));
  }

  const compare = {
    risk_desc: (a, b) => b.alc_risk - a.alc_risk || a.suggested_edd_day - b.suggested_edd_day,
    risk_asc: (a, b) => a.alc_risk - b.alc_risk || a.suggested_edd_day - b.suggested_edd_day,
    edd_asc: (a, b) => a.suggested_edd_day - b.suggested_edd_day || b.alc_risk - a.alc_risk,
    dpq_desc: (a, b) => b.dpq - a.dpq || b.alc_risk - a.alc_risk,
    tasks_desc: (a, b) => b.open_tasks - a.open_tasks || b.alc_risk - a.alc_risk,
    overdue_desc: (a, b) => b.overdue_tasks - a.overdue_tasks || b.alc_risk - a.alc_risk,
    age_desc: (a, b) => b.age - a.age || b.alc_risk - a.alc_risk
  }[wardState.sort] || ((a, b) => b.alc_risk - a.alc_risk);

  rows.sort(compare);
  return rows;
}

function renderWard() {
  recomputeSuggestedEdds();
  ensureSummaryCards();
  ensureQueuePills();
  ensureWardControls();

  const tbody = document.getElementById('patient-tbody');
  tbody.innerHTML = '';
  const rows = filteredWardPatients();
  const totalFilteredRows = rows.length;
  const totalPages = Math.max(1, Math.ceil(totalFilteredRows / wardState.pageSize));
  wardState.page = Math.min(Math.max(1, wardState.page), totalPages);
  const startIdx = (wardState.page - 1) * wardState.pageSize;
  const pageRows = rows.slice(startIdx, startIdx + wardState.pageSize);
  const allPatients = [...PATIENTS].sort((a, b) => b.alc_risk - a.alc_risk);
  const active = allPatients.length;
  const highrisk = allPatients.filter((p) => ['HIGH', 'VERY HIGH'].includes(p.risk_tier)).length;
  const overdue = allPatients.reduce((n, p) => n + (p.overdue_tasks || 0), 0);
  const edd = allPatients.filter((p) => p.edd_risk).length;
  const unassignedTaskCount = allPatients.reduce((n, p) => n + p.unassigned_tasks, 0);
  const unassignedPatientCount = allPatients.filter((p) => (p.unassigned_tasks || 0) > 0).length;
  const overduePatientCount = allPatients.filter((p) => (p.overdue_tasks || 0) > 0).length;
  const eddRiskPatientCount = allPatients.filter((p) => Boolean(p.edd_risk)).length;

  document.getElementById('stat-active').textContent = active.toLocaleString();
  document.getElementById('stat-highrisk').textContent = highrisk.toLocaleString();
  document.getElementById('stat-overdue').textContent = overdue.toLocaleString();
  document.getElementById('stat-edd').textContent = edd.toLocaleString();
  const allPatientsCount = allPatients.length;
  document.getElementById('pill-unassigned').textContent = unassignedPatientCount.toLocaleString();
  document.getElementById('pill-overdue').textContent = overduePatientCount.toLocaleString();
  document.getElementById('pill-risk').textContent = eddRiskPatientCount.toLocaleString();
  const allPillCount = document.querySelector('#pill-all-btn .count');
  if (allPillCount) {
    allPillCount.textContent = allPatientsCount.toLocaleString();
  }

  const pillButtons = document.querySelectorAll('#view-ward .queue-pills .queue-pill');
  pillButtons.forEach((button) => {
    button.classList.toggle('active', button.dataset.filter === wardState.queueFilter);
  });

  const summaryCards = document.querySelectorAll('.summary-card-clickable');
  summaryCards.forEach((card) => {
    card.classList.toggle('active-filter', card.dataset.filter === wardState.queueFilter);
  });

  document.getElementById('planner-focus-title').textContent = `${unassignedTaskCount.toLocaleString()} tasks for ${unassignedPatientCount.toLocaleString()} patients still need owner confirmation`;
  document.getElementById('planner-focus-sub').textContent = 'System-generated tasks should be reviewed and assigned by the discharge planner, then pushed into role worklists.';
  document.getElementById('huddle-focus-title').textContent = `${eddRiskPatientCount.toLocaleString()} patients at risk of missing EDD today`;
  const huddleSub = document.querySelector('#summary-edd-card .alert-sub');
  if (huddleSub) {
    huddleSub.textContent = 'Patient-level flag within 48 hours of target discharge; colour-coded task health aligns with the PRD 06:00 refresh and huddle workflow.';
  }
  document.getElementById('escalation-focus-title').textContent = `${overdue.toLocaleString()} tasks across ${overduePatientCount.toLocaleString()} patients already breached SLA`;
  const escalationSub = document.querySelector('#summary-overdue-card .alert-sub');
  if (escalationSub) {
    escalationSub.textContent = 'Overdue tasks should alert the discharge planner and the relevant discipline lead.';
  }

  const visibleCount = document.getElementById('ward-visible-count');
  if (visibleCount) {
    visibleCount.textContent = `Filtered: ${totalFilteredRows.toLocaleString()} / ${PATIENTS.length.toLocaleString()}`;
  }
  const sortLabel = document.getElementById('ward-sort-label');
  if (sortLabel) {
    sortLabel.textContent = {
      risk_desc: 'SORTED BY ALC RISK ↓',
      risk_asc: 'SORTED BY ALC RISK ↑',
      edd_asc: 'SORTED BY EARLIEST EDD',
      dpq_desc: 'SORTED BY DPQ ↓',
      tasks_desc: 'SORTED BY OPEN TASKS ↓',
      overdue_desc: 'SORTED BY OVERDUE ↓',
      age_desc: 'SORTED BY AGE ↓'
    }[wardState.sort] || 'SORTED BY ALC RISK ↓';
  }
  window.__visibleWardCount = totalFilteredRows;
  window.__pageStart = totalFilteredRows === 0 ? 0 : startIdx + 1;
  window.__pageEnd = Math.min(totalFilteredRows, startIdx + pageRows.length);

  const fragment = document.createDocumentFragment();
  pageRows.forEach((p) => {
    const tierClass = riskTagClass(p.risk_tier);
    const barClass = p.alc_risk >= 85 ? 'rf-red' : p.alc_risk >= 65 ? 'rf-red' : p.alc_risk >= 35 ? 'rf-amber' : 'rf-green';
    const scoreClass = p.alc_risk >= 85 ? 'rs-red' : p.alc_risk >= 65 ? 'rs-red' : p.alc_risk >= 35 ? 'rs-amber' : 'rs-green';
    const action = ['HIGH', 'VERY HIGH'].includes(p.risk_tier)
      ? `<button class="action-btn ab-urgent" onclick="openPatient('${p.id}');event.stopPropagation()">Open Tasks</button>`
      : p.risk_tier === 'MEDIUM'
      ? `<button class="action-btn ab-warn" onclick="openPatient('${p.id}');event.stopPropagation()">Review</button>`
      : `<button class="action-btn ab-ok" onclick="openPatient('${p.id}');event.stopPropagation()">Monitor</button>`;

    const row = document.createElement('tr');
    row.onclick = () => openPatient(p.id);
    row.innerHTML = `
      <td><span class="case-id">${p.id}</span></td>
      <td>
        <div class="table-stack">
          <div class="table-main">${p.gender} / ${p.age}</div>
          <div class="table-sub">Day ${p.current_day || p.stay_days}</div>
        </div>
      </td>
      <td><div class="table-dx">${p.admission_dx}</div></td>
      <td>
        <div class="risk-bar-wrap">
          <div class="risk-bar-track"><div class="risk-bar-fill ${barClass}" style="width:${p.alc_risk}%"></div></div>
          <span class="risk-score ${scoreClass}">${p.alc_risk}%</span>
        </div>
      </td>
      <td><span class="risk-tag ${tierClass}">${p.risk_tier}</span></td>
      <td><div class="table-stack"><div class="table-main">${p.suggested_edd}</div><div class="table-sub">${p.edd_risk ? 'within 48h target' : `${p.edd_days_remaining}d remaining`}</div></div></td>
      <td><div class="table-stack">${wardTaskBadge(p)}<div class="table-sub">${p.open_tasks} open · ${p.unassigned_tasks} unassigned · ${p.overdue_tasks} late</div></div></td>
      <td><div class="table-stack"><span class="owner-chip">DP · ${p.coordinator}</span><div class="table-sub">MD: ${p.attending}</div></div></td>
      <td><div class="table-stack table-next"><strong>${p.next_task ? p.next_task.title : 'No open tasks'}</strong><div class="table-sub">${p.next_task ? p.next_task.sla : 'All clear'}</div></div></td>
      <td><div class="table-dest">${p.predicted_dest}</div></td>
      <td>${action}</td>
    `;
    fragment.appendChild(row);
  });
  tbody.appendChild(fragment);
  renderWardPagination(totalFilteredRows);
  refreshChrome();
}

const __originalRenderDetail = renderDetail;
renderDetail = function () {
  recomputeSuggestedEdds();
  __originalRenderDetail();
};

function renderAnalytics() {
  const summary = buildLiveSummary();

  const ackEl = document.getElementById('ana-ack');
  const slaEl = document.getElementById('ana-sla');
  const riskEl = document.getElementById('ana-risk');
  const ohaEl = document.getElementById('ana-oha');
  if (ackEl) ackEl.textContent = summary.ackRate + '%';
  if (slaEl) slaEl.textContent = summary.slaRate + '%';
  if (riskEl) riskEl.textContent = String(summary.eddRisk);
  if (ohaEl) ohaEl.textContent = summary.avgOhaDays;

  const riskMap = { LOW: 1, MEDIUM: 2, HIGH: 3, 'VERY HIGH': 4 };
  const ctx1 = document.getElementById('scatterChart').getContext('2d');
  if (scatterChart) scatterChart.destroy();
  scatterChart = new Chart(ctx1, {
    type: 'scatter',
    data: {
      datasets: [{
        label: 'Current worklist',
        data: PATIENTS.map((p) => ({
          x: riskMap[p.risk_tier],
          y: (p.workflow?.tasks || []).filter((t) => t.status !== 'done').length + (p.edd_risk ? 1 : 0),
          label: p.id
        })),
        backgroundColor: 'rgba(29,78,216,0.55)',
        pointRadius: 7,
        pointHoverRadius: 9
      }]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: {
        legend: { display: false },
        tooltip: {
          callbacks: {
            label: (d) => `${d.raw.label}: ${Object.keys(riskMap).find((k) => riskMap[k] === d.parsed.x)} risk · ${d.parsed.y} open trigger(s)`
          }
        }
      },
      scales: {
        x: {
          min: 0.5,
          max: 4.5,
          ticks: { callback: (v) => ({ 1: 'LOW', 2: 'MED', 3: 'HIGH', 4: 'V HIGH' }[v] || '') },
          title: { display: true, text: 'Risk tier' }
        },
        y: {
          beginAtZero: true,
          title: { display: true, text: 'Open workflow / EDD triggers' }
        }
      }
    }
  });

  const roleOrder = ['Discharge Planner', 'Social Work', 'OH@H / Discharge Planner', 'Physician / Specialist', 'Allied Health', 'Bedside Nurse'];
  const labels = roleOrder.filter((role) => summary.roleStats[role]).slice(0, 4);
  const roleLabels = labels.length ? labels : Object.keys(summary.roleStats);
  const ctx2 = document.getElementById('barChart').getContext('2d');
  if (barChart) barChart.destroy();
  barChart = new Chart(ctx2, {
    type: 'bar',
    data: {
      labels: roleLabels,
      datasets: [
        {
          label: 'Open tasks',
          data: roleLabels.map((role) => summary.roleStats[role]?.open || 0),
          backgroundColor: 'rgba(217,119,6,0.75)'
        },
        {
          label: 'Completed tasks',
          data: roleLabels.map((role) => summary.roleStats[role]?.completed || 0),
          backgroundColor: 'rgba(22,163,74,0.75)'
        }
      ]
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      plugins: { legend: { position: 'bottom', labels: { font: { size: 11 }, boxWidth: 10 } } },
      scales: {
        y: { beginAtZero: true, ticks: { font: { size: 10 } } },
        x: { ticks: { font: { size: 10 } } }
      }
    }
  });

  const barrierBody = document.getElementById('barrier-body');
  barrierBody.innerHTML = '';
  summary.topBarriers.forEach((barrier) => {
    const row = document.createElement('div');
    row.className = 'barrier-row';
    row.innerHTML = `
      <span class="barrier-name">${barrier.name}</span>
      <div class="barrier-bar"><div class="bb-fill" style="width:${Math.max(12, barrier.pct)}%"></div></div>
      <span class="barrier-pct">${barrier.pct}%</span>
    `;
    barrierBody.appendChild(row);
  });

  const calcMetrics = document.querySelectorAll('#calc-box .mini-metric-v');
  if (calcMetrics.length >= 3) {
    calcMetrics[0].textContent = `${summary.overdueTasks} tasks breached SLA`;
    calcMetrics[1].textContent = `${summary.eddRisk} patients at EDD risk today`;
    calcMetrics[2].textContent = `${summary.ohaOpen} referral(s) awaiting confirmation`;
  }
}

function demoPrimaryPatient() {
  return PATIENTS.find((p) => p.dx_category === 'Circulatory' && ['VERY HIGH', 'HIGH'].includes(p.risk_tier))
    || [...PATIENTS].sort((a, b) => (b.alc_risk || 0) - (a.alc_risk || 0))[0]
    || PATIENTS[0]
    || null;
}

function applyDemoWardState({ tier = 'ALL', sort = 'risk_desc', search = '', queueFilter = 'ALL' } = {}) {
  wardState.tier = tier;
  wardState.sort = sort;
  wardState.search = search;
  wardState.queueFilter = queueFilter;
  wardState.page = 1;
  const searchInput = document.getElementById('ward-search');
  const tierSelect = document.getElementById('ward-tier-filter');
  const sortSelect = document.getElementById('ward-sort');
  if (searchInput) searchInput.value = search;
  if (tierSelect) tierSelect.value = tier;
  if (sortSelect) sortSelect.value = sort;
  renderWard();
}

function installDemoTour() {
  const patient = demoPrimaryPatient();
  const patientId = patient?.id || 'CASE_00002';
  const dx = patient?.admission_dx || 'high-complexity discharge case';

  DEMO_STEPS.length = 0;
  DEMO_STEPS.push(
    {
      view:'ward',
      title:'Step 1 — 2,000 Real Patients',
      body:`This dashboard opens on the full operational worklist: <strong>${Number(META.n_patients || PATIENTS.length).toLocaleString()} scored admissions</strong>, each prioritized for discharge risk, task burden, and expected discharge date.\n\nThe first screen is designed for charge nurses, discharge planners, and bed management to triage the entire unit in one place.`,
      highlight:'patient-table-card',
      action:()=>applyDemoWardState({ tier:'ALL', sort:'risk_desc', search:'', queueFilter:'ALL' })
    },
    {
      view:'ward',
      title:'Step 2 — Filter Highest-Priority Cases',
      body:`The worklist can be narrowed with live filters and sort controls. Here we focus on the most urgent discharge planning cases by switching to <strong>Very high</strong> risk and sorting by <strong>Overdue</strong>.\n\nThat turns a 2,000-patient list into the small set that needs action first.`,
      highlight:'ward-controls-host',
      action:()=>{ applyDemoWardState({ tier:'VERY HIGH', sort:'overdue_desc' }); if (patient) openPatient(patient.id); }
    },
    {
      view:'detail',
      title:'Step 3 — Open a Patient',
      body:`Clicking a row opens the workflow-first patient view. In this case, <strong>${patientId}</strong> with <strong>${dx}</strong> is already showing the likely pathway, discharge readiness, and current task state before the team drills into details.`,
      highlight:'readiness-card'
    },
    {
      view:'detail',
      title:'Step 4 — SHAP Explanation',
      body:`The SHAP panel shows <em>why</em> this patient scored high risk. It breaks the prediction into feature-level contributors so the team can see which clinical or documentation signals pushed risk up or down.`,
      highlight:'shap-card'
    },
    {
      view:'detail',
      title:'Step 5 — DPQ Score Breakdown',
      body:`The DPQ section breaks discharge quality into dimensions like diagnosis completeness, medication documentation, follow-up specificity, and destination planning.\n\nLow dimensions reveal exactly where the discharge plan is incomplete.`,
      highlight:'dpq-card'
    },
    {
      view:'detail',
      title:'Step 6 — Suggested Actions',
      body:`Below that, EarlyPath converts the risk profile into suggested next steps with owners, status, escalation logic, and recommendation context. This is where the model becomes operational, not just predictive.`,
      highlight:'action-card'
    },
    {
      view:'discharge',
      title:'Step 7 — Discharge Brief + AI Flags',
      body:`The discharge brief restructures the patient summary into a cleaner handoff, while the AI flags panel surfaces contradictions or missing follow-up details before the patient leaves the hospital.`,
      highlight:'flags-card'
    },
    {
      view:'discharge',
      title:'Step 8 — Suggested FHIR R4 Handoff',
      body:`Once the brief is reviewed, the same workflow can be prepared for transmission. The goal is a recommendation-ready handoff into Epic, Ontario Health atHome, and related downstream systems instead of manual copy-paste.`,
      highlight:'brief-main-card',
      action:()=>showToast('✓ Suggested handoff reviewed and sent via FHIR R4 to connected endpoints')
    },
    {
      view:'audit',
      title:'Step 9 — Audit Log',
      body:`Every model-triggered action and clinical follow-up can be timestamped in the audit log. That gives the team a record of what was generated, reviewed, escalated, and transmitted.`,
      highlight:'view-audit'
    },
    {
      view:'ehr',
      title:'Step 10 — EHR Sync Dashboard',
      body:`The EHR sync page shows live endpoint connectivity and a transmission queue for high-risk patients. It makes the interoperability layer visible instead of hidden behind a backend process.`,
      highlight:'view-ehr'
    },
    {
      view:'resource',
      title:'Step 11 — Population Analytics',
      body:`At the population level, the analytics page shows how documentation quality, barriers, and discharge burden relate across the cohort. It helps leadership see where the operational bottlenecks are concentrated.`,
      highlight:'view-resource'
    },
    {
      view:'accuracy',
      title:'Step 12 — Model Accuracy',
      body:`The final page is the honesty page: model performance, distribution, feature drivers, and reliability summary. It makes clear that this is clinical decision support, not autonomous decision-making.`,
      highlight:'view-accuracy',
      last:true
    }
  );
}

function startDemo() {
  ensureIntelligenceViews();
  ensureSystemViews();
  installDemoTour();
  demoStep = 0;
  renderDemoStep();
  const overlay = document.getElementById('demo-overlay');
  if (overlay) overlay.classList.add('visible');
}

const __originalRenderDemoStep = typeof renderDemoStep === 'function' ? renderDemoStep : null;
renderDemoStep = function() {
  if (__originalRenderDemoStep) __originalRenderDemoStep();
  const backBtn = document.getElementById('demo-back');
  if (backBtn) backBtn.style.display = demoStep === 0 ? 'none' : 'inline-flex';
}

function previousDemoStep() {
  if (demoStep <= 0) return;
  demoStep -= 1;
  renderDemoStep();
}

const __originalShowToast = typeof showToast === 'function' ? showToast : null;
showToast = function(msg) {
  let toast = document.getElementById('toast');
  if (!toast) {
    toast = document.createElement('div');
    toast.id = 'toast';
    toast.className = 'toast';
    document.body.appendChild(toast);
  }
  toast.innerHTML = msg;
  toast.classList.add('visible');
  window.clearTimeout(window.__clearpathToastTimer);
  window.__clearpathToastTimer = window.setTimeout(() => {
    toast.classList.remove('visible');
  }, 3000);
  if (__originalShowToast && __originalShowToast !== showToast) {
    try { __originalShowToast(msg); } catch (e) {}
  }
}

function relocatePatientNav() {
  const detailNav = document.getElementById('nav-detail');
  const dischargeNav = document.getElementById('nav-discharge');
  if (!detailNav || !dischargeNav) return;
  const clinicalSection = detailNav.parentElement;
  if (!clinicalSection || dischargeNav.parentElement === clinicalSection) return;
  clinicalSection.insertBefore(dischargeNav, detailNav.nextSibling);
}

const __originalShowView = showView;
showView = function(name) {
  ensureIntelligenceViews();
  ensureSystemViews();
  __originalShowView(name);
  relocatePatientNav();
  const inPatientContext = name === 'detail' || name === 'discharge';
  const detailNav = document.getElementById('nav-detail');
  const dischargeNav = document.getElementById('nav-discharge');
  if (detailNav) detailNav.style.display = inPatientContext ? 'flex' : 'none';
  if (dischargeNav) dischargeNav.style.display = inPatientContext ? 'flex' : 'none';
  if (name === 'resource') renderResourceAnalytics();
  if (name === 'accuracy') renderAccuracyView();
  if (name === 'audit') renderAuditView();
  if (name === 'ehr') renderEhrView();
};

ensureIntelligenceViews();
ensureSystemViews();
relocatePatientNav();
recomputeSuggestedEdds();
renderWard();
refreshChrome();
const initialDetailNav = document.getElementById('nav-detail');
const initialDischargeNav = document.getElementById('nav-discharge');
if (initialDetailNav) initialDetailNav.style.display = 'none';
if (initialDischargeNav) initialDischargeNav.style.display = 'none';
currentPatient = null;
</script>
"""
    return html.replace("</body>", runtime_patch + "\n</body>", 1)


def apply_advisory_copy(value):
    """Recursively soften directive copy in the prebuilt payload."""
    if isinstance(value, dict):
        rewritten = {}
        for k, v in value.items():
            if k == "cta" and isinstance(v, str):
                rewritten[k] = {
                    "Review": "Suggested review",
                    "Open": "View suggestion",
                }.get(v, apply_advisory_copy(v))
            else:
                rewritten[k] = apply_advisory_copy(v)
        return rewritten
    if isinstance(value, list):
        return [apply_advisory_copy(v) for v in value]
    if isinstance(value, str):
        for old, new in ADVISORY_TEXT_REPLACEMENTS.items():
            value = value.replace(old, new)
        return value
    return value


def transform_reference_template(html: str, payload: dict) -> str:
    """Bind the reference HTML to the real payload from step 4."""
    html = insert_reference_blocks(html, payload)

    patients_binding = (
        "const META = JSON.parse(document.getElementById('d_meta').textContent);\n"
        "const SCATTER = JSON.parse(document.getElementById('d_s').textContent);\n"
        "const CAT_STATS = JSON.parse(document.getElementById('d_c').textContent);\n"
        "const SHAP_FEATURES = JSON.parse(document.getElementById('d_f').textContent);\n"
        "const WORKFLOW_SUMMARY = JSON.parse(document.getElementById('d_ws').textContent);\n"
        "const PATIENTS = JSON.parse(document.getElementById('d_ui').textContent);\n"
    )
    html, patients_replaced = PATIENTS_BLOCK_RE.subn(patients_binding, html, count=1)
    if not patients_replaced:
        raise ValueError("Could not replace PATIENTS block in reference template.")

    workflow_binding = "const TASK_BLUEPRINTS = JSON.parse(document.getElementById('d_wf').textContent);\n"
    html, workflow_replaced = TASK_BLUEPRINTS_RE.subn(workflow_binding, html, count=1)
    if not workflow_replaced:
        raise ValueError("Could not replace TASK_BLUEPRINTS block in reference template.")

    html = html.replace(
        '<span class="nav-badge nb-red">3</span>',
        '<span class="nav-badge nb-red" id="nav-high-badge">0</span>',
        1,
    )
    html = html.replace(
        '<div style="font-size:11px;color:var(--dim);line-height:1.7">',
        '<div id="sidebar-status" style="font-size:11px;color:var(--dim);line-height:1.7">',
        1,
    )
    html = html.replace(
        '<span style="font-family:var(--mono);font-size:9px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim);margin-left:auto">SORTED BY ALC RISK ↓</span>',
        '<span id="ward-sort-label" style="font-family:var(--mono);font-size:9px;letter-spacing:.1em;text-transform:uppercase;color:var(--dim);margin-left:auto">SORTED BY ALC RISK ↓</span>',
        1,
    )
    html = html.replace(
        """    <div class="nav-item" id="nav-detail" onclick="showView('detail')" style="display:none">
      <span class="nav-icon">👤</span> Patient Detail
    </div>
  </div>
  <div class="sidebar-divider"></div>
  <div class="sidebar-section">
    <div class="sidebar-label">Intelligence</div>
    <div class="nav-item" id="nav-discharge" onclick="showView('discharge')" style="display:none">
      <span class="nav-icon">📋</span> Discharge Brief
    </div>
    <div class="nav-item" id="nav-analytics" onclick="showView('analytics')">""",
        """    <div class="nav-item" id="nav-detail" onclick="showView('detail')" style="display:none">
      <span class="nav-icon">👤</span> Patient Detail
    </div>
    <div class="nav-item" id="nav-discharge" onclick="showView('discharge')" style="display:none">
      <span class="nav-icon">📋</span> Discharge Brief
    </div>
  </div>
  <div class="sidebar-divider"></div>
  <div class="sidebar-section">
    <div class="sidebar-label">Intelligence</div>
    <div class="nav-item" id="nav-resource" onclick="showView('resource')">""",
        1,
    )
    html = html.replace("Send Morning Huddle View", "View Suggested Huddle", 1)
    html = html.replace("Refresh worklists", "Refresh suggestions", 1)
    html = html.replace("Escalation digest", "Suggested escalation digest", 1)
    html = html.replace("Export huddle pack", "Export suggested pack", 1)
    html = html.replace("Recommended Actions", "Suggested Actions")
    html = html.replace("<div>Actions</div>", "<div>Suggested Actions</div>", 1)
    html = html.replace("<div>Task</div>", "<div>Task</div>", 1)
    html = html.replace("Next Critical Task", "Suggested Next Task", 1)
    html = html.replace("Likely Pathway", "Suggested Pathway", 1)
    html = html.replace('<div style="overflow-x:auto">', '<div class="table-scroll">', 1)
    html = html.replace("Remind owners", "Suggest reminder")
    html = html.replace("Add to rounds", "Suggest for rounds")
    html = html.replace(
        "✓ Unit task digest sent to charge nurse + hospitalist",
        "✓ Suggested huddle view prepared for charge nurse + hospitalist",
        1,
    )
    html = html.replace(
        "✓ Role-based worklists refreshed for OT, SW, nursing, and physician inboxes",
        "✓ Suggested worklists refreshed for OT, SW, nursing, and physician inboxes",
        1,
    )
    html = html.replace(
        "✓ Escalation digest sent to discharge planner and discipline leads",
        "✓ Suggested escalation digest prepared for discharge planner and discipline leads",
        1,
    )
    html = html.replace(
        "✓ Morning huddle pack exported",
        "✓ Suggested morning huddle pack exported",
        1,
    )
    html = re.sub(
        r"currentPatient = PATIENTS\.find\(p=>p\.id==='CASE_00004'\);\s*renderDetail\(\);",
        "currentPatient = null;",
        html,
        count=1,
    )
    html = re.sub(
        r"function showView\(name\) \{\s*document\.querySelectorAll\('\.view'\)\.forEach\(v=>v\.classList\.remove\('active'\)\);\s*document\.querySelectorAll\('\.nav-item'\)\.forEach\(n=>n\.classList\.remove\('active'\)\);\s*document\.getElementById\('view-'\+name\)\.classList\.add\('active'\);\s*const nav=document\.getElementById\('nav-'\+name\);\s*if\(nav\) nav\.classList\.add\('active'\);\s*if\(name==='analytics'\) renderAnalytics\(\);\s*if\(name==='discharge'\) renderDischargeBrief\(\);\s*window\.scrollTo\(0,0\);\s*\}",
        """function showView(name) {
  document.querySelectorAll('.view').forEach(v=>v.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(n=>n.classList.remove('active'));
  document.getElementById('view-'+name).classList.add('active');
  const nav=document.getElementById('nav-'+name);
  if(nav) nav.classList.add('active');
  const inPatientContext = name === 'detail' || name === 'discharge';
  document.getElementById('nav-detail').style.display = inPatientContext ? 'flex' : 'none';
  document.getElementById('nav-discharge').style.display = inPatientContext ? 'flex' : 'none';
  if(name==='analytics') renderAnalytics();
  if(name==='discharge') renderDischargeBrief();
  window.scrollTo(0,0);
}""",
        html,
        count=1,
    )
    html = inject_runtime_patch(html)
    return html


# ─── main ─────────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("Step 5 — Build Self-Contained HTML App")
    print("=" * 60)

    print(f"\n[1/3] Loading {DATA_JSON} ...")
    if not os.path.exists(DATA_JSON):
        print(f"ERROR: {DATA_JSON} not found — run 04_build_app_data.py first")
        sys.exit(1)
    with open(DATA_JSON, encoding="utf-8") as f:
        payload = json.load(f)
    payload = apply_advisory_copy(payload)
    n_patients = len(payload["patients"])
    print(f"  {n_patients:,} patients loaded")

    print("\n[2/3] Loading HTML template ...")
    try:
        template_path, html = load_template(TEMPLATE_CANDIDATES)
        print(f"  Using: {template_path}")
    except FileNotFoundError as e:
        print(f"\nERROR: {e}")
        sys.exit(1)

    print("\n[3/3] Injecting data blocks ...")
    if is_action_reference_template(template_path, html):
        html = transform_reference_template(html, payload)
        print("  Bound action-oriented reference UI to live payload")
    else:
        html = inject_legacy_data_blocks(html, payload)
        html = update_patient_count(html, n_patients)
        print("  Updated legacy EarlyPath template")

    html = normalize_branding(html)

    with open(OUTPUT_HTML, "w", encoding="utf-8") as f:
        f.write(html)

    size_kb = os.path.getsize(OUTPUT_HTML) / 1024
    print(f"\n✓  Output: {OUTPUT_HTML}  ({size_kb:.0f} KB)")
    print("\n  To view:")
    print(f"    open {OUTPUT_HTML}")
    print("    (or drag the file into Chrome / Firefox / Safari)")


if __name__ == "__main__":
    main()
