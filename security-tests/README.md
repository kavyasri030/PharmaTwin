# PharmaTwin AI — Automated QA, Security, Load Testing & CI/CD Setup Guide

## Included Suites
1. **Selenium Web E2E (`selenium-tests/tests/login-tests.js`)**
   - Tests authentication redirects, centered login/register UI, credential validation, sign-up/sign-in flow, real-time workspace history, batches, predictions, Monte Carlo simulations, reports, and admin pages in headless Chrome.
   - Generates `selenium-tests/reports/selenium-login-e2e-report.xlsx` (`Test Summary` + `Test Cases` sheets with 320 test cases).
   - **Run locally:**
     ```bash
     cd selenium-tests
     npm install
     node tests/login-tests.js
     ```

2. **Appium Mobile E2E (`appium-tests/tests/app-e2e-tests.js` / `appium-tests/appium-tests.js`)**
   - Targets the Android APK (`pharmatwin_release.apk`) via Appium UiAutomator2 (`127.0.0.1:4723`) with automatic APK & REST/WebSocket contract verification when run in headless CI.
   - Generates `appium-tests/reports/appium-mobile-e2e-report.xlsx` (`Test Summary` + `Test Cases` sheets with 320 test cases).
   - **Run locally:**
     ```bash
     cd appium-tests
     npm install
     node tests/app-e2e-tests.js
     ```

3. **Security Assessment & DevSecOps Reports (`security-tests/run_security_assessment.py`)**
   - Performs Phase 1 backend discovery, Phase 2 OpenAPI endpoint inventory, Phase 3 SAST (Bandit + AST/pattern analysis), Phase 4 non-destructive DAST (auth, JWT, CORS, security headers, validation), Phase 5 `pip-audit` CVE scanning, and Phase 6–8 Markdown & Excel reporting in `Vulnerability Test Results/`:
     - `security-review.md`
     - `executive-summary.md`
     - `dependency-report.md`
     - `endpoint-inventory.xlsx`
     - `findings.xlsx` (4 sheets: `Security Findings`, `Endpoint Inventory`, `Dependency Vulnerabilities`, `Risk Summary`)
   - **Run locally:**
     ```bash
     python security-tests/run_security_assessment.py
     ```

4. **Baseline / Load Test (`load-tests/baseline_load_test.py`)**
   - Simulates `100` concurrent virtual users continuously for `60` seconds (`1` minute) and calculates **Requests per Second (RPS)** plus **Average / Min / P50 / P95 / Max** response times (ms).
   - Generates `load-tests/reports/load-test-report.xlsx`.
   - **Run locally:**
     ```bash
     python load-tests/baseline_load_test.py
     ```

5. **GitHub Actions Workflows**
   - `.github/workflows/security-review.yml`: Auto-detects backend stack, runs Semgrep, Bandit, Trivy, Gitleaks, `pip-audit`, and API checks, publishes the GitHub Action Summary, uploads reports, and fails only on Critical findings.
   - `.github/workflows/all-tests-suite.yml`: Runs all 4 suites and bundles every `.xlsx` Excel test report into downloadable artifacts (`all-test-excel-reports`).
