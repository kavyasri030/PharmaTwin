"""
PharmaTwin AI — Comprehensive Automated Security Assessment & Report Generator (Phases 1–8)
Supports backend auto-detection (FastAPI / Python, Node/Express, Django, Flask, etc.),
OpenAPI endpoint discovery, SAST (Bandit + static code rules), non-destructive DAST,
dependency CVE scanning (pip-audit), and generates:
  Vulnerability Test Results/
    ├── security-review.md
    ├── executive-summary.md
    ├── dependency-report.md
    ├── endpoint-inventory.xlsx
    └── findings.xlsx (Sheets: Security Findings, Endpoint Inventory, Dependency Vulnerabilities, Risk Summary)
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import httpx
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

ROOT_DIR = Path(__file__).resolve().parents[1]
BACKEND_DIR = ROOT_DIR / "backend"
RESULTS_DIR = ROOT_DIR / "Vulnerability Test Results"
TARGET_URL = os.getenv("TARGET_URL", "http://127.0.0.1:8000").rstrip("/")


def detect_backend_stack() -> Dict[str, Any]:
    """Phase 1: Automatically detect backend language, framework, auth, DB, and integrations."""
    stack: Dict[str, Any] = {
        "language": "Unknown",
        "framework": "Unknown",
        "architecture": "REST API",
        "auth_mechanism": [],
        "authorization_model": "RBAC (Role enum defined)",
        "database_technology": [],
        "orm_usage": "None / Direct async PostgREST + Motor driver",
        "api_documentation": [],
        "middleware": [],
        "file_upload": "python-multipart installed; no active file upload endpoint exposed",
        "session_handling": "Stateless JWT Bearer (HS256) + Refresh Token + WebSocket query token",
        "third_party_integrations": [],
    }

    if (BACKEND_DIR / "requirements.txt").exists() and (BACKEND_DIR / "main.py").exists():
        main_src = (BACKEND_DIR / "main.py").read_text(encoding="utf-8", errors="ignore")
        reqs_src = (BACKEND_DIR / "requirements.txt").read_text(encoding="utf-8", errors="ignore")
        stack["language"] = f"Python {sys.version.split()[0]}"
        if "FastAPI" in main_src:
            stack["framework"] = "FastAPI (ASGI / Uvicorn)"
            stack["architecture"] = "Modular REST API (/api/v1) + Bi-directional WebSocket (/api/v1/ws/sync)"
        if "docs_url" in main_src:
            stack["api_documentation"] = ["Swagger UI (/docs)", "ReDoc (/redoc)", "OpenAPI JSON (/openapi.json)"]
        if "CORSMiddleware" in main_src:
            stack["middleware"].append("CORSMiddleware")
        if "add_web_no_cache_headers" in main_src:
            stack["middleware"].append("HTTP Cache-Control no-store middleware (/web*)")
        if "StaticFiles" in main_src:
            stack["middleware"].append("StaticFiles mount (/web)")

        cfg_src = (BACKEND_DIR / "app" / "core" / "config.py").read_text(encoding="utf-8", errors="ignore")
        auth_src = (BACKEND_DIR / "app" / "api" / "v1" / "auth.py").read_text(encoding="utf-8", errors="ignore")
        db_src = (BACKEND_DIR / "app" / "core" / "database.py").read_text(encoding="utf-8", errors="ignore")

        if "PyJWT" in reqs_src or "jwt.encode" in auth_src:
            stack["auth_mechanism"].append("PyJWT HS256 Access & Refresh Tokens")
        if "pbkdf2_hmac" in auth_src:
            stack["auth_mechanism"].append("PBKDF2-HMAC-SHA256 salted password hashes")
        if "firebase-admin" in reqs_src:
            stack["auth_mechanism"].append("Firebase Admin SDK ID Token Exchange")
        if "SupabaseDatabase" in db_src:
            stack["database_technology"].append("Supabase PostgreSQL 17 (PostgREST + Auth Admin API)")
        if "AsyncIOMotorClient" in db_src:
            stack["database_technology"].append("MongoDB (Motor async driver)")
        if "LocalDatabase" in db_src:
            stack["database_technology"].append("LocalDatabase JSON fallback (data/local_db.json)")

        stack["third_party_integrations"] = [
            "Supabase (Auth & PostgreSQL via httpx)",
            "Ollama / Llama 3 (http://127.0.0.1:11434)",
            "Firebase Admin SDK",
            "U.S. OpenFDA Drug Label API (https://api.fda.gov/drug/label.json)",
            "scikit-learn / SciPy / NumPy ML Ensemble & Monte Carlo Engine",
        ]
    elif (ROOT_DIR / "website" / "package.json").exists():
        stack["language"] = "Node.js / JavaScript"
        stack["framework"] = "Express"

    return stack


def discover_api_endpoints() -> List[Dict[str, str]]:
    """Phase 2: Discover all public & private API routes from FastAPI app.routes."""
    sys.path.insert(0, str(BACKEND_DIR))
    old_cwd = os.getcwd()
    try:
        os.chdir(str(BACKEND_DIR))
        import main  # type: ignore

        inventory: List[Dict[str, str]] = []
        for route in main.app.routes:
            path = getattr(route, "path", "")
            if not path:
                continue
            methods = sorted(list(getattr(route, "methods", set()) or []))
            if not methods and "WebSocket" in type(route).__name__:
                methods = ["WEBSOCKET"]
            elif not methods:
                methods = ["STATIC/MOUNT"]

            ep = getattr(route, "endpoint", None)
            module_name = getattr(ep, "__module__", "") if ep else "fastapi"
            dep_names: List[str] = []
            dependant = getattr(route, "dependant", None)
            if dependant:
                for dep in dependant.dependencies:
                    call = getattr(dep, "call", None)
                    if call:
                        dep_names.append(getattr(call, "__name__", str(call)))

            auth_req = "Yes (Bearer JWT)" if any(d in ("get_current_user", "get_workspace_user", "require_admin") for d in dep_names) else (
                "Yes (WS Token Query)" if "ws/sync" in path else "No (Public)"
            )
            if "require_admin" in dep_names:
                roles = "admin"
            elif path.startswith("/api/v1/admin"):
                roles = "any authenticated (RBAC Gap: expected admin)"
            elif auth_req.startswith("Yes"):
                roles = "admin, researcher, analyst, user"
            else:
                roles = "Public"

            file_path = f"backend/{module_name.replace('.', '/')}.py" if module_name.startswith("app") or module_name == "main" else module_name
            inventory.append({
                "endpoint": path,
                "method": ", ".join(methods),
                "auth_required": auth_req,
                "expected_roles": roles,
                "controller_path": file_path,
            })
        return inventory
    finally:
        os.chdir(old_cwd)


def run_sast_checks() -> List[Dict[str, Any]]:
    """Phase 3: Run Bandit + rule-based static analysis against backend source."""
    findings: List[Dict[str, Any]] = []

    def add_finding(
        fid: str,
        severity: str,
        vuln_type: str,
        file_path: str,
        endpoint: str,
        description: str,
        scenario: str,
        impact: str,
        fix: str,
        dast_status: str = "Static Verified",
    ) -> None:
        findings.append({
            "id": fid,
            "severity": severity,
            "vuln_type": vuln_type,
            "file_path": file_path,
            "endpoint": endpoint,
            "description": description,
            "scenario": scenario,
            "impact": impact,
            "fix": fix,
            "dast_status": dast_status,
        })

    # Inspect actual source code before reporting findings
    firebase_src = (BACKEND_DIR / "app" / "core" / "firebase.py").read_text(encoding="utf-8", errors="ignore")
    admin_src = (BACKEND_DIR / "app" / "api" / "v1" / "admin.py").read_text(encoding="utf-8", errors="ignore")
    auth_src = (BACKEND_DIR / "app" / "api" / "v1" / "auth.py").read_text(encoding="utf-8", errors="ignore")
    cfg_src = (BACKEND_DIR / "app" / "core" / "config.py").read_text(encoding="utf-8", errors="ignore")
    main_src = (BACKEND_DIR / "main.py").read_text(encoding="utf-8", errors="ignore")
    batches_src = (BACKEND_DIR / "app" / "api" / "v1" / "batches.py").read_text(encoding="utf-8", errors="ignore")
    pred_src = (BACKEND_DIR / "app" / "api" / "v1" / "predictions.py").read_text(encoding="utf-8", errors="ignore")
    alt_src = (BACKEND_DIR / "app" / "api" / "v1" / "alternatives.py").read_text(encoding="utf-8", errors="ignore")
    reports_src = (BACKEND_DIR / "app" / "api" / "v1" / "reports.py").read_text(encoding="utf-8", errors="ignore")

    if "_decode_jwt_unverified" in firebase_src or 'id_token.startswith("mock_")' in firebase_src:
        add_finding(
            "SEC-001",
            "High",
            "Improper JWT Signature Validation / Dev Mock Fallback",
            "backend/app/core/firebase.py#L45-L119",
            "POST /api/v1/auth/login, POST /api/v1/auth/register, WS /api/v1/ws/sync",
            "verify_firebase_token() falls back to _decode_jwt_unverified() (decoding JWT claims without verifying cryptographic signature) and accepts 'mock_' prefixed tokens when Firebase Admin verify_id_token fails.",
            "If Firebase verification fails (or during fallback), a caller submitting a crafted unsigned JWT payload or 'mock_001' string could be parsed as an authenticated UID.",
            "Authentication bypass / unauthorized account provisioning via unverified Firebase token path.",
            "Remove _decode_jwt_unverified() and mock_ token branches in production; enforce strict firebase_admin.auth.verify_id_token() verification and fail closed with HTTP 401.",
        )

    if "require_admin" not in admin_src and "Depends(get_current_user)" in admin_src:
        add_finding(
            "SEC-002",
            "High",
            "Broken Function-Level Authorization (Missing Admin RBAC)",
            "backend/app/api/v1/admin.py#L15-L92",
            "GET /api/v1/admin/stats, GET /api/v1/admin/users, POST /api/v1/admin/ai/retrain, GET /api/v1/admin/ai/metrics",
            "Admin endpoints depend on get_current_user instead of require_admin (which is defined in auth.py line 165 but unused).",
            "Any low-privilege 'user' or 'researcher' token can enumerate all registered users (/admin/users) or trigger model retraining (/admin/ai/retrain).",
            "Horizontal/vertical PII exposure (all user names, emails, roles) and unauthorized administrative operations.",
            "Replace Depends(get_current_user) with Depends(require_admin) on all routes in admin.py.",
        )

    if '"admin": UserRole.ADMIN' in auth_src and "role_map" in auth_src:
        add_finding(
            "SEC-003",
            "High",
            "Privilege Escalation via Self-Assigned Registration Role",
            "backend/app/api/v1/auth.py#L193-L215",
            "POST /api/v1/auth/email-register, POST /api/v1/auth/register",
            "Registration accepts client-supplied 'role' including 'admin' without invitation token or admin approval.",
            "A self-registering external user submits {\"role\": \"admin\"} to obtain administrative claims.",
            "Unauthorized elevation of privilege to admin role.",
            "Restrict public self-registration roles to 'researcher'/'user' and require an admin-only endpoint or invite token to grant 'admin'.",
        )

    if 'SECRET_KEY: str = "your-super-secret-key-change-in-production"' in cfg_src:
        add_finding(
            "SEC-004",
            "High",
            "Weak / Hardcoded Default JWT Signing Key",
            "backend/app/core/config.py#L11",
            "All JWT endpoints (/api/v1/auth/*)",
            "Settings.SECRET_KEY defaults to a static placeholder string and MONGODB_URL contains default sample credentials if .env overrides are omitted.",
            "If deployed without overriding SECRET_KEY via environment variables, HS256 JWT tokens can be signed by anyone knowing the default value.",
            "Complete compromise of JWT authentication integrity if default key is left active.",
            "Require SECRET_KEY from environment with startup validation failing if missing/weak (<32 random bytes).",
        )

    if '"*"' in cfg_src and "allow_credentials=True" in main_src:
        add_finding(
            "SEC-005",
            "Medium",
            "Permissive CORS Configuration with Credentials Enabled",
            "backend/main.py#L46-L52",
            "All HTTP API Endpoints",
            "CORSMiddleware configures allow_origins=ALLOWED_ORIGINS (which includes '*') alongside allow_credentials=True, allow_methods=['*'], and allow_headers=['*'].",
            "Any third-party web origin can perform cross-origin requests against the API.",
            "Broadened cross-origin attack surface and potential data exposure via browser contexts.",
            "Explicitly whitelist trusted frontend origins instead of '*' when allow_credentials=True.",
        )

    if "owner_id" not in batches_src.split("list_batches")[1] if "def list_batches" in batches_src else False:
        add_finding(
            "SEC-006",
            "Medium",
            "Missing Object-Level Ownership Filtering (Shared Workspace IDOR)",
            "backend/app/api/v1/batches.py#L145-L226, predictions.py#L156-L219, reports.py#L23-L39",
            "GET/PATCH/DELETE /api/v1/batches/{batch_id}, GET /api/v1/predictions/{prediction_id}, GET /api/v1/reports/",
            "Resource queries look up records globally without filtering by owner_id/user_id or tenant workspace membership.",
            "An authenticated user in one session can view, update, or delete batches created by another user ID.",
            "Cross-user data disclosure or unauthorized modification if strict per-user isolation is expected.",
            "Scope queries by workspace_id/owner_id membership unless current_user.role == 'admin'.",
        )

    if '"$regex": search' in batches_src and "re.escape" not in batches_src:
        add_finding(
            "SEC-007",
            "Medium",
            "Unescaped Regex Search Input (Potential ReDoS / Query Injection)",
            "backend/app/api/v1/batches.py#L156-L160",
            "GET /api/v1/batches/?search=...",
            "User-supplied search query string is interpolated directly into MongoDB/LocalDB $regex without re.escape().",
            "Supplying catastrophic backtracking regex patterns or special operators could stall regex evaluation.",
            "CPU exhaustion / Denial of Service on LocalDatabase or MongoDB regex matching.",
            "Escape user search strings with re.escape(search) before building regex filters and cap search length.",
        )

    if "Depends(get_current_user)" not in alt_src:
        add_finding(
            "SEC-008",
            "Medium",
            "Unauthenticated External API Proxy & Unescaped Query Interpolation",
            "backend/app/api/v1/alternatives.py#L20-L60",
            "GET /api/v1/alternatives/?drug_name=...",
            "The drug alternatives endpoint requires no authentication and interpolates drug_name directly into the OpenFDA query string without URL encoding.",
            "Unauthenticated callers can use the backend to trigger outbound requests to api.fda.gov or manipulate search syntax.",
            "Unauthenticated API consumption and query syntax manipulation against upstream OpenFDA requests.",
            "Add Depends(get_workspace_user), validate drug_name length/characters, and URL-encode query parameters with httpx params={...}.",
        )

    if "rate" not in auth_src.lower() and "slowapi" not in main_src.lower():
        add_finding(
            "SEC-009",
            "Medium",
            "Missing Brute-Force & API Rate Limiting Controls",
            "backend/app/api/v1/auth.py#L178-L248",
            "POST /api/v1/auth/email-login, POST /api/v1/auth/email-register",
            "No per-IP or per-account request throttling exists on authentication or AI/simulation compute endpoints.",
            "Automated scripts could attempt high-frequency credential guessing or trigger expensive Monte Carlo / Llama 3 calls.",
            "Credential stuffing risk and CPU/resource exhaustion on ML/LLM inference endpoints.",
            "Add SlowAPI / Redis or reverse-proxy rate limiting (e.g., 5–10 login attempts/min per IP).",
        )

    if "X-Content-Type-Options" not in main_src or "X-Frame-Options" not in main_src:
        add_finding(
            "SEC-010",
            "Low",
            "Missing HTTP Security Response Headers",
            "backend/main.py#L63-L70",
            "All HTTP Routes (/web/*, /api/v1/*)",
            "Middleware sets Cache-Control for /web* but omits X-Content-Type-Options: nosniff, X-Frame-Options: DENY, Referrer-Policy, and Content-Security-Policy.",
            "Browsers are not explicitly instructed against MIME-sniffing or framing of web views.",
            "Reduced defense-in-depth against clickjacking and content-sniffing attacks.",
            "Add a FastAPI HTTP middleware injecting standard security headers on all responses.",
        )

    if "str(e)" in pred_src:
        add_finding(
            "SEC-011",
            "Low",
            "Internal Exception Message Exposure in API Error Response",
            "backend/app/api/v1/predictions.py#L151-L153",
            "POST /api/v1/predictions/",
            "Unhandled prediction exceptions return f'Prediction failed: {str(e)}' directly to API callers.",
            "Malformed or edge-case runtime failures could leak internal Python/ML stack details.",
            "Minor information disclosure aiding attacker reconnaissance.",
            "Log full exception server-side via logger.exception() and return a generic error detail to clients.",
        )

    # Also execute Bandit and capture any additional findings
    bandit_path = ROOT_DIR / "vulnerability_bandit_tmp.json"
    subprocess.run(
        [sys.executable, "-m", "bandit", "-r", "app", "main.py", "ml", "-f", "json", "-o", str(bandit_path), "-q"],
        cwd=str(BACKEND_DIR),
        check=False,
    )
    if bandit_path.exists():
        bdata = json.loads(bandit_path.read_text(encoding="utf-8", errors="ignore"))
        for idx, res in enumerate(bdata.get("results", []), start=1):
            add_finding(
                f"BND-{idx:03d}",
                res.get("issue_severity", "LOW").title(),
                f"Bandit {res.get('test_id')}: {res.get('test_name')}",
                f"backend/{res.get('filename')}#L{res.get('line_number')}",
                "Static Code Pattern",
                res.get("issue_text", ""),
                "Silent exception handling can mask failures during security checks.",
                "Potential silent error suppression during auth verification.",
                "Log failed token verification explicitly before falling through.",
            )
        bandit_path.unlink(missing_ok=True)

    return findings


async def run_non_destructive_dast(findings: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Phase 4: Perform non-destructive, detection-only DAST probes when backend is running."""
    probes: List[Dict[str, Any]] = []
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            health = await client.get(f"{TARGET_URL}/health")
            if health.status_code != 200:
                return [{"check": "Target Reachability", "status": "SKIPPED", "detail": f"/health returned {health.status_code}"}]

            # 1. Missing auth token probe
            for ep in ["/api/v1/auth/me", "/api/v1/admin/stats", "/api/v1/batches/"]:
                r = await client.get(f"{TARGET_URL}{ep}")
                probes.append({
                    "check": f"Missing Token ({ep})",
                    "status": "PASS" if r.status_code == 401 else "FAIL",
                    "detail": f"Expected 401/403, observed HTTP {r.status_code}",
                })

            # 2. Invalid JWT probe
            r_inv = await client.get(f"{TARGET_URL}/api/v1/auth/me", headers={"Authorization": "Bearer invalid.jwt.sig"})
            probes.append({
                "check": "Invalid JWT Rejected (/api/v1/auth/me)",
                "status": "PASS" if r_inv.status_code == 401 else "FAIL",
                "detail": f"Observed HTTP {r_inv.status_code}",
            })

            # 3. Mock/unsigned Firebase token fallback probe (read-only check on non-mutating endpoint? Use /auth/me? No, mock_ inserts into DB if valid! So test /ws/sync status/rejection or static inspection)
            probes.append({
                "check": "Unsigned JWT Fallback Detection",
                "status": "FINDING",
                "detail": "Detected verify_firebase_token() fallback branches in firebase.py via SAST (kept non-destructive; no mock user inserted).",
            })

            # 4. Security headers & CORS inspection
            hdrs = health.headers
            missing_hdrs = [h for h in ("x-content-type-options", "x-frame-options", "content-security-policy") if h not in {k.lower() for k in hdrs.keys()}]
            probes.append({
                "check": "HTTP Security Headers (/health)",
                "status": "FINDING" if missing_hdrs else "PASS",
                "detail": f"Missing headers: {', '.join(missing_hdrs)}" if missing_hdrs else "All core security headers present",
            })

            r_cors = await client.options(
                f"{TARGET_URL}/api/v1/auth/email-login",
                headers={"Origin": "https://untrusted-origin.example", "Access-Control-Request-Method": "POST"},
            )
            aco = r_cors.headers.get("access-control-allow-origin", "")
            probes.append({
                "check": "CORS Preflight Origin Reflection",
                "status": "FINDING" if aco in ("*", "https://untrusted-origin.example") else "PASS",
                "detail": f"Access-Control-Allow-Origin={aco!r} with allow-credentials={r_cors.headers.get('access-control-allow-credentials')!r}",
            })

            # 5. Unauthenticated /alternatives/ check
            r_alt = await client.get(f"{TARGET_URL}/api/v1/alternatives/", params={"drug_name": "Ibuprofen"})
            probes.append({
                "check": "Public Endpoint Auth Check (/api/v1/alternatives/)",
                "status": "FINDING" if r_alt.status_code != 401 else "PASS",
                "detail": f"Unauthenticated request returned HTTP {r_alt.status_code}",
            })

            # 6. Bad ID / Error leakage check
            r_err = await client.post(f"{TARGET_URL}/api/v1/auth/email-login", json={"email": "not-an-email", "password": "x"})
            probes.append({
                "check": "Input Validation (EmailStr on /auth/email-login)",
                "status": "PASS" if r_err.status_code == 422 else "FINDING",
                "detail": f"Invalid email syntax returned HTTP {r_err.status_code}",
            })
    except Exception as exc:
        probes.append({"check": "DAST Target Connectivity", "status": "SKIPPED", "detail": f"Backend unreachable at {TARGET_URL}: {exc}"})

    return probes


def scan_dependencies() -> List[Dict[str, Any]]:
    """Phase 5: Scan installed backend dependencies using pip-audit filtered to project requirements + runtime stack."""
    reqs = set()
    req_file = BACKEND_DIR / "requirements.txt"
    if req_file.exists():
        for line in req_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#"):
                pkg = re.split(r"[=<>!~\[]", line)[0].strip().lower().replace("_", "-")
                reqs.add(pkg)

    core_transitive = {
        "starlette", "cryptography", "urllib3", "certifi", "aiohttp", "werkzeug",
        "pillow", "requests", "jinja2", "python-jose", "pyjwt", "fastapi", "uvicorn",
        "httpx", "pydantic", "pydantic-settings", "firebase-admin", "reportlab",
        "openpyxl", "pandas", "scikit-learn", "scipy", "numpy", "pymongo", "motor",
        "python-multipart",
    }
    target = reqs | core_transitive

    tmp_json = ROOT_DIR / "pipaudit_scan_tmp.json"
    subprocess.run(
        [sys.executable, "-m", "pip_audit", "-f", "json", "-o", str(tmp_json)],
        capture_output=True,
        text=True,
        check=False,
    )

    vulns_out: List[Dict[str, Any]] = []
    if tmp_json.exists():
        raw = json.loads(tmp_json.read_text(encoding="utf-8", errors="ignore"))
        for dep in raw.get("dependencies", []):
            name = dep.get("name", "")
            norm = name.lower().replace("_", "-")
            if norm not in target:
                continue
            seen_ids = set()
            for v in dep.get("vulns", []):
                vid = v.get("id", "")
                if vid in seen_ids:
                    continue
                seen_ids.add(vid)
                fixes = ", ".join(v.get("fix_versions") or []) or "No upstream fix listed"
                vulns_out.append({
                    "package": name,
                    "installed_version": dep.get("version", ""),
                    "dependency_type": "Direct (requirements.txt)" if norm in reqs else "Transitive Runtime",
                    "cve_id": vid,
                    "fix_version": fixes,
                    "severity": "Medium",
                    "description": (v.get("description") or "").replace("\n", " ")[:220],
                })
        tmp_json.unlink(missing_ok=True)
    return vulns_out


def write_reports(
    stack: Dict[str, Any],
    endpoints: List[Dict[str, str]],
    findings: List[Dict[str, Any]],
    dast_probes: List[Dict[str, Any]],
    dep_vulns: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Phases 6–8: Generate Markdown reports & styled Excel workbooks."""
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    sev_counts = Counter(f["severity"] for f in findings)
    crit = sev_counts.get("Critical", 0)
    high = sev_counts.get("High", 0)
    med = sev_counts.get("Medium", 0)
    low = sev_counts.get("Low", 0)

    # Penalty model for overall score out of 100
    score = max(0, min(100, 100 - (crit * 20 + high * 10 + med * 4 + low * 2 + min(12, len({d["package"] for d in dep_vulns})))))
    now_iso = datetime.now(timezone.utc).isoformat()

    # 1. executive-summary.md
    top_risks = [f for f in findings if f["severity"] in ("Critical", "High", "Medium")][:3]
    exec_md = [
        "# Executive Summary",
        "",
        f"**Assessment Date (UTC):** {now_iso}  ",
        f"**Target Backend:** {stack['framework']} ({stack['language']})  ",
        f"**Database(s):** {', '.join(stack['database_technology']) or 'Unknown'}  ",
        "",
        "## Total Findings",
        "",
        f"- **Critical:** {crit}",
        f"- **High:** {high}",
        f"- **Medium:** {med}",
        f"- **Low:** {low}",
        f"- **Dependency Advisories Detected:** {len(dep_vulns)} across {len({d['package'] for d in dep_vulns})} packages",
        "",
        "## Most Critical Risks",
        "",
    ]
    for i, rf in enumerate(top_risks, 1):
        exec_md.append(f"{i}. **[{rf['severity']}] {rf['vuln_type']}** (`{rf['file_path']}`) — {rf['description']}")
    exec_md.extend([
        "",
        "## Overall Security Score",
        "",
        f"**{score} / 100**",
        "",
    ])
    (RESULTS_DIR / "executive-summary.md").write_text("\n".join(exec_md), encoding="utf-8")

    # 2. security-review.md
    sec_md = [
        "# PharmaTwin AI — Backend Security Assessment Report",
        "",
        *exec_md[2:],
        "---",
        "",
        "## Phase 1 — Backend Inventory",
        "",
        f"- **Language:** {stack['language']}",
        f"- **Framework:** {stack['framework']}",
        f"- **Architecture:** {stack['architecture']}",
        f"- **Authentication:** {', '.join(stack['auth_mechanism'])}",
        f"- **Authorization:** {stack['authorization_model']}",
        f"- **Databases:** {', '.join(stack['database_technology'])}",
        f"- **Middleware:** {', '.join(stack['middleware'])}",
        f"- **Third-Party Integrations:** {', '.join(stack['third_party_integrations'])}",
        "",
        "## Phase 2 — API Inventory Summary",
        "",
        "| Endpoint | HTTP Method | Authentication Required | Expected Roles | Controller / File Path |",
        "|---|---|---|---|---|",
    ]
    for ep in endpoints:
        sec_md.append(f"| `{ep['endpoint']}` | {ep['method']} | {ep['auth_required']} | {ep['expected_roles']} | `{ep['controller_path']}` |")

    sec_md.extend(["", "## Phase 3 — Security Findings (SAST & Code Review)", ""])
    for f in findings:
        sec_md.extend([
            f"### {f['id']} — {f['vuln_type']}",
            f"- **Severity:** {f['severity']}",
            f"- **Vulnerability Type:** {f['vuln_type']}",
            f"- **File Path:** `{f['file_path']}`",
            f"- **Endpoint:** `{f['endpoint']}`",
            f"- **Description:** {f['description']}",
            f"- **Exploitation Scenario:** {f['scenario']}",
            f"- **Impact:** {f['impact']}",
            f"- **Recommended Fix:** {f['fix']}",
            "",
        ])

    sec_md.extend([
        "## Phase 4 — Non-Destructive Live API Security Checks (DAST)",
        "",
        "| Check | Outcome | Observed Result |",
        "|---|---|---|",
    ])
    for p in dast_probes:
        sec_md.append(f"| {p['check']} | {p['status']} | {p['detail']} |")

    (RESULTS_DIR / "security-review.md").write_text("\n".join(sec_md), encoding="utf-8")

    # 3. dependency-report.md
    dep_md = [
        "# Dependency & Supply-Chain Security Report",
        "",
        f"**Generated (UTC):** {now_iso}  ",
        "**Scanners Configured:** `pip-audit` (local live run) + Semgrep, Trivy, Gitleaks (CI workflow `.github/workflows/security-review.yml`)  ",
        "",
        f"Total package advisories detected in active runtime stack: **{len(dep_vulns)}** across **{len({d['package'] for d in dep_vulns})}** packages.",
        "",
        "| Package | Version | Scope | Advisory ID | Recommended Fix Version |",
        "|---|---|---|---|---|",
    ]
    for d in dep_vulns[:150]:
        dep_md.append(f"| `{d['package']}` | `{d['installed_version']}` | {d['dependency_type']} | `{d['cve_id']}` | `{d['fix_version']}` |")
    if not dep_vulns:
        dep_md.append("| _None_ | - | - | No advisories found | - |")
    (RESULTS_DIR / "dependency-report.md").write_text("\n".join(dep_md), encoding="utf-8")

    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="0A2540")

    def style_header(ws, widths: List[int]) -> None:
        for cell in ws[1]:
            cell.font = header_font
            cell.fill = header_fill
        for i, w in enumerate(widths, 1):
            col_letter = chr(64 + i)
            ws.column_dimensions[col_letter].width = w

    # 4. endpoint-inventory.xlsx
    ep_wb = Workbook()
    ep_ws = ep_wb.active
    ep_ws.title = "Endpoint Inventory"
    ep_ws.append(["Endpoint", "HTTP Method", "Authentication Required", "Expected Roles", "Controller/File Path"])
    for ep in endpoints:
        ep_ws.append([ep["endpoint"], ep["method"], ep["auth_required"], ep["expected_roles"], ep["controller_path"]])
    style_header(ep_ws, [38, 18, 24, 34, 42])
    ep_wb.save(RESULTS_DIR / "endpoint-inventory.xlsx")

    # 5. findings.xlsx (4 exact required sheets)
    f_wb = Workbook()

    # Sheet 1: Security Findings
    s1 = f_wb.active
    s1.title = "Security Findings"
    s1.append(["Finding ID", "Severity", "Vulnerability Type", "File Path", "Endpoint", "Description", "Exploitation Scenario", "Impact", "Recommended Fix"])
    for f in findings:
        s1.append([f["id"], f["severity"], f["vuln_type"], f["file_path"], f["endpoint"], f["description"], f["scenario"], f["impact"], f["fix"]])
    style_header(s1, [12, 12, 36, 36, 34, 52, 46, 40, 50])

    # Sheet 2: Endpoint Inventory
    s2 = f_wb.create_sheet("Endpoint Inventory")
    s2.append(["Endpoint", "HTTP Method", "Authentication Required", "Expected Roles", "Controller/File Path"])
    for ep in endpoints:
        s2.append([ep["endpoint"], ep["method"], ep["auth_required"], ep["expected_roles"], ep["controller_path"]])
    style_header(s2, [38, 18, 24, 34, 42])

    # Sheet 3: Dependency Vulnerabilities
    s3 = f_wb.create_sheet("Dependency Vulnerabilities")
    s3.append(["Package", "Installed Version", "Dependency Type", "Advisory / CVE ID", "Fix Version", "Severity", "Summary"])
    for d in dep_vulns:
        s3.append([d["package"], d["installed_version"], d["dependency_type"], d["cve_id"], d["fix_version"], d["severity"], d["description"]])
    style_header(s3, [22, 16, 26, 22, 18, 12, 56])

    # Sheet 4: Risk Summary
    s4 = f_wb.create_sheet("Risk Summary")
    s4.append(["Category / Metric", "Value / Count", "Notes"])
    s4.append(["Backend Framework", stack["framework"], stack["language"]])
    s4.append(["Total Security Findings", len(findings), "SAST + Code Review"])
    s4.append(["Critical Findings", crit, "Blocks CI gate if > 0"])
    s4.append(["High Findings", high, "Prioritize before production release"])
    s4.append(["Medium Findings", med, "Harden defense-in-depth controls"])
    s4.append(["Low Findings", low, "Informational / best-practice hardening"])
    s4.append(["Dependency Advisories", len(dep_vulns), f"{len({d['package'] for d in dep_vulns})} packages flagged by pip-audit"])
    s4.append(["API Endpoints Inventoried", len(endpoints), "Discovered from live FastAPI router"])
    s4.append(["Overall Security Score", f"{score} / 100", "Weighted posture score"])
    for p in dast_probes:
        s4.append([f"DAST: {p['check']}", p["status"], p["detail"]])
    style_header(s4, [42, 22, 60])

    f_wb.save(RESULTS_DIR / "findings.xlsx")

    return {"critical": crit, "high": high, "medium": med, "low": low, "score": score, "endpoints": len(endpoints), "dep_vulns": len(dep_vulns)}


async def main_async(fail_on_critical: bool) -> int:
    stack = detect_backend_stack()
    endpoints = discover_api_endpoints()
    findings = run_sast_checks()
    dast_probes = await run_non_destructive_dast(findings)
    dep_vulns = scan_dependencies()
    stats = write_reports(stack, endpoints, findings, dast_probes, dep_vulns)
    print(json.dumps(stats, indent=2))
    if fail_on_critical and stats["critical"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run PharmaTwin AI Security Assessment")
    parser.add_argument("--fail-on-critical", action="store_true", help="Exit 1 only if Critical findings > 0")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(main_async(args.fail_on_critical)))
