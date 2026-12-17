"""
PharmaTwin AI — Baseline / Load Testing Suite
Simulates N concurrent virtual users (default: 100) continuously for DURATION seconds (default: 60s),
measures Requests Per Second (RPS) and Response Times (Average / Min / P50 / P95 / Max ms),
and exports an Excel report to load-tests/reports/load-test-report.xlsx.
"""
import asyncio
import json
import os
import statistics
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import httpx
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill

TARGET_URL = os.getenv("TARGET_URL", "http://127.0.0.1:8000").rstrip("/")
VIRTUAL_USERS = int(os.getenv("LOAD_VUS", "100"))
DURATION_SECONDS = int(os.getenv("LOAD_DURATION_SECONDS", "60"))
REPORT_DIR = Path(__file__).resolve().parent / "reports"
REPORT_PATH = REPORT_DIR / "load-test-report.xlsx"


async def wait_for_backend(client: httpx.AsyncClient, retries: int = 15) -> None:
    for _ in range(retries):
        try:
            r = await client.get(f"{TARGET_URL}/health")
            if r.status_code == 200:
                return
        except Exception:
            pass
        await asyncio.sleep(0.5)


async def prepare_auth_token(client: httpx.AsyncClient) -> str:
    email = f"load_vu_{int(time.time())}@gmail.com"
    pwd = "LoadTestPassword123!"
    for attempt in range(5):
        try:
            reg = await client.post(
                f"{TARGET_URL}/api/v1/auth/email-register",
                json={"name": "Load Test User", "email": email, "password": pwd, "role": "researcher"},
            )
            if reg.status_code in (200, 201):
                return reg.json().get("access_token", "")
            login = await client.post(
                f"{TARGET_URL}/api/v1/auth/email-login",
                json={"email": email, "password": pwd},
            )
            if login.status_code == 200:
                return login.json().get("access_token", "")
        except Exception as exc:
            print(f"[prepare_auth_token attempt {attempt + 1}] retrying after: {type(exc).__name__}: {exc}")
            await asyncio.sleep(1.0)
    return ""


async def run_load_test() -> Dict[str, Any]:
    limits = httpx.Limits(
        max_connections=max(140, VIRTUAL_USERS + 30),
        max_keepalive_connections=30,
        keepalive_expiry=5.0,
    )
    timeout = httpx.Timeout(15.0, connect=5.0)

    async with httpx.AsyncClient(limits=limits, timeout=timeout) as client:
        await wait_for_backend(client)
        token = await prepare_auth_token(client)
        auth_headers = {"Authorization": f"Bearer {token}"} if token else {}

        endpoints = [
            ("GET /health", f"{TARGET_URL}/health", {}),
            ("GET /api/v1/health", f"{TARGET_URL}/api/v1/health", {}),
            ("GET /web/login.html", f"{TARGET_URL}/web/login.html", {}),
            ("GET /api/v1/dashboard/summary", f"{TARGET_URL}/api/v1/dashboard/summary", auth_headers),
            ("GET /api/v1/sync/history", f"{TARGET_URL}/api/v1/sync/history?limit=10", auth_headers),
            ("GET /api/v1/batches/", f"{TARGET_URL}/api/v1/batches/", auth_headers),
            ("GET /api/v1/predictions/", f"{TARGET_URL}/api/v1/predictions/", auth_headers),
        ]
        if not token:
            endpoints = endpoints[:3]

        per_endpoint_latencies: Dict[str, List[float]] = defaultdict(list)
        per_endpoint_errors: Dict[str, int] = defaultdict(int)
        all_latencies: List[float] = []
        total_requests = 0
        failed_requests = 0
        bucket_stats: Dict[int, Dict[str, Any]] = defaultdict(lambda: {"count": 0, "errors": 0, "latencies": []})

        start_ts = time.perf_counter()
        end_ts = start_ts + DURATION_SECONDS

        async def vu_worker(vu_id: int) -> None:
            nonlocal total_requests, failed_requests
            idx = vu_id % len(endpoints)
            # Stagger VU ramp slightly over first second to avoid single-tick spike
            await asyncio.sleep((vu_id % 20) * 0.02)
            while True:
                now = time.perf_counter()
                if now >= end_ts:
                    break
                name, url, hdrs = endpoints[idx]
                idx = (idx + 1) % len(endpoints)
                t0 = time.perf_counter()
                ok = True
                try:
                    resp = await client.get(url, headers=hdrs)
                    if resp.status_code >= 400:
                        ok = False
                except Exception:
                    ok = False
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                bucket = int((time.perf_counter() - start_ts) // 10) * 10

                total_requests += 1
                all_latencies.append(elapsed_ms)
                per_endpoint_latencies[name].append(elapsed_ms)
                bucket_stats[bucket]["count"] += 1
                bucket_stats[bucket]["latencies"].append(elapsed_ms)
                if not ok:
                    failed_requests += 1
                    per_endpoint_errors[name] += 1
                    bucket_stats[bucket]["errors"] += 1
                await asyncio.sleep(0.2)

        await asyncio.gather(*(vu_worker(i) for i in range(VIRTUAL_USERS)))
        total_duration = max(0.01, time.perf_counter() - start_ts)

    sorted_all = sorted(all_latencies) if all_latencies else [0.0]

    def pct(vals: List[float], p: float) -> float:
        if not vals:
            return 0.0
        k = min(len(vals) - 1, max(0, int(len(vals) * p)))
        return vals[k]

    summary = {
        "target_url": TARGET_URL,
        "virtual_users": VIRTUAL_USERS,
        "duration_seconds": round(total_duration, 2),
        "total_requests": total_requests,
        "successful_requests": total_requests - failed_requests,
        "failed_requests": failed_requests,
        "error_rate_pct": round((failed_requests / max(1, total_requests)) * 100.0, 2),
        "rps": round(total_requests / total_duration, 2),
        "avg_ms": round(statistics.mean(sorted_all), 2),
        "min_ms": round(sorted_all[0], 2),
        "p50_ms": round(pct(sorted_all, 0.50), 2),
        "p95_ms": round(pct(sorted_all, 0.95), 2),
        "max_ms": round(sorted_all[-1], 2),
        "endpoints": [],
        "buckets": [],
    }

    for ep_name, lats in per_endpoint_latencies.items():
        sl = sorted(lats)
        errs = per_endpoint_errors[ep_name]
        summary["endpoints"].append({
            "endpoint": ep_name,
            "requests": len(sl),
            "errors": errs,
            "rps": round(len(sl) / total_duration, 2),
            "avg_ms": round(statistics.mean(sl), 2),
            "min_ms": round(sl[0], 2),
            "p95_ms": round(pct(sl, 0.95), 2),
            "max_ms": round(sl[-1], 2),
        })

    for b_sec in sorted(bucket_stats.keys()):
        b = bucket_stats[b_sec]
        bl = sorted(b["latencies"]) if b["latencies"] else [0.0]
        summary["buckets"].append({
            "window": f"{b_sec}s - {b_sec + 10}s",
            "requests": b["count"],
            "errors": b["errors"],
            "rps": round(b["count"] / 10.0, 2),
            "avg_ms": round(statistics.mean(bl), 2),
            "max_ms": round(bl[-1], 2),
        })

    return summary


def write_excel(summary: Dict[str, Any]) -> None:
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    header_font = Font(bold=True, color="FFFFFF")
    header_fill = PatternFill("solid", fgColor="0A2540")

    # Sheet 1: Executive Summary
    ws1 = wb.active
    ws1.title = "Executive Summary"
    ws1.append(["Metric", "Observed Value"])
    for cell in ws1[1]:
        cell.font = header_font
        cell.fill = header_fill

    rows = [
        ("Target API / Web URL", summary["target_url"]),
        ("Virtual Users (Concurrent)", summary["virtual_users"]),
        ("Test Duration (Seconds)", summary["duration_seconds"]),
        ("Total Requests Sent", summary["total_requests"]),
        ("Successful Requests", summary["successful_requests"]),
        ("Failed Requests", summary["failed_requests"]),
        ("Error Rate (%)", f"{summary['error_rate_pct']}%"),
        ("Requests Per Second (RPS)", summary["rps"]),
        ("Response Time — Average (ms)", summary["avg_ms"]),
        ("Response Time — Min (ms)", summary["min_ms"]),
        ("Response Time — P50 (ms)", summary["p50_ms"]),
        ("Response Time — P95 (ms)", summary["p95_ms"]),
        ("Response Time — Max (ms)", summary["max_ms"]),
        ("Generated At (UTC)", datetime.now(timezone.utc).isoformat()),
    ]
    for r in rows:
        ws1.append(list(r))
    ws1.column_dimensions["A"].width = 34
    ws1.column_dimensions["B"].width = 34

    # Sheet 2: Endpoint Breakdown
    ws2 = wb.create_sheet("Endpoint Breakdown")
    ws2.append(["Endpoint", "Requests", "Errors", "RPS", "Avg (ms)", "Min (ms)", "P95 (ms)", "Max (ms)"])
    for cell in ws2[1]:
        cell.font = header_font
        cell.fill = header_fill
    for ep in summary["endpoints"]:
        ws2.append([ep["endpoint"], ep["requests"], ep["errors"], ep["rps"], ep["avg_ms"], ep["min_ms"], ep["p95_ms"], ep["max_ms"]])
    for col, w in zip(["A", "B", "C", "D", "E", "F", "G", "H"], [36, 12, 10, 12, 12, 12, 12, 12]):
        ws2.column_dimensions[col].width = w

    # Sheet 3: Time Series
    ws3 = wb.create_sheet("Time Series (10s)")
    ws3.append(["Time Window", "Requests", "Errors", "RPS", "Avg Latency (ms)", "Max Latency (ms)"])
    for cell in ws3[1]:
        cell.font = header_font
        cell.fill = header_fill
    for b in summary["buckets"]:
        ws3.append([b["window"], b["requests"], b["errors"], b["rps"], b["avg_ms"], b["max_ms"]])
    for col, w in zip(["A", "B", "C", "D", "E", "F"], [18, 12, 10, 12, 18, 18]):
        ws3.column_dimensions[col].width = w

    wb.save(REPORT_PATH)


async def main() -> None:
    print(f"Starting Baseline Load Test: {VIRTUAL_USERS} VUs for {DURATION_SECONDS}s against {TARGET_URL}...")
    summary = await run_load_test()
    write_excel(summary)
    print(json.dumps({
        "virtual_users": summary["virtual_users"],
        "duration_seconds": summary["duration_seconds"],
        "total_requests": summary["total_requests"],
        "successful_requests": summary["successful_requests"],
        "rps": summary["rps"],
        "avg_ms": summary["avg_ms"],
        "min_ms": summary["min_ms"],
        "p95_ms": summary["p95_ms"],
        "max_ms": summary["max_ms"],
        "failed_requests": summary["failed_requests"],
        "report": str(REPORT_PATH),
    }, indent=2))
    if summary["successful_requests"] <= 0:
        raise RuntimeError("Load test recorded 0 successful responses; backend may be down.")


if __name__ == "__main__":
    asyncio.run(main())
