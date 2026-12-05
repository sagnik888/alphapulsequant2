# AlphaPulse Quant v6.6.3 — HTTP 401 Server Scan Fix and Validation

**Date:** 6 November 2026  
**Source:** Supplied `AlphaPulse_Quant_v6_6_2_Audited_Full_System.zip`  
**Output:** Full integrated v6.6.3 archive, not a patch-only package.

## Verified root cause

- `POST /api/run/scan` was newly operator-protected in v6.6.2.
- The page had a token input only under **Operations & Access**, and the prominent **Run Server Scan** button did not check authentication before submitting.
- Clicking without saving the correct token sent an anonymous POST, correctly returned HTTP 401 by `origin_and_safety_guard`, and the old UI rendered the generic message `Scan unavailable: Server scan rejected (HTTP 401)`. The worker did not run.
- A stale browser token after restarting or extracting into a different folder can produce the same result.

## Corrected v6.6.3 behavior

1. The scanner button verifies the stored operator token **before** changing state or submitting a job.
2. When missing, the dashboard opens an accessible local-operator password dialog. The user can find the token in `output/operator_token.txt` after startup, or provide the environment-defined `ALPHAPULSE_API_TOKEN`.
3. `GET /api/operator/check` returns a signed-in/authorized Boolean only **after** enforcing the existing `X-AlphaPulse-Token`, local-loopback and browser-origin security guard. No token is returned to HTML, JSON or logs.
4. Wrong token produces an actionable error and does not send the scan request. Correct token is cached in **per-tab sessionStorage**, explicitly verified, and injected into subsequent protected calls.
5. A cancelled login does not send a request; concurrent clicks while the dialog is open cannot queue duplicate scan/stop commands.
6. Other user-triggered protected endpoints calling the shared authenticated-fetch wrapper receive the same preflight/re-authentication behavior on HTTP 401.
7. Server Scan cancellation verifies the response before claiming cancellation was requested.
8. Existing operations-panel Save token action now validates the supplied credential rather than merely storing any arbitrary string.
9. Added `Open_Operator_Token.bat` for the local operator to open the locally generated token file in Notepad. This file is **not shipped with the token**.
10. API/frontend/server/launcher and application metadata updated to **6.6.3**; the app's live broker order-lock remains unchanged.

## Validation evidence

- Full source regression suite: **134 passed, 0 failed** (`python -m pytest -q tests --disable-warnings`).
- New API tests: valid/missing/wrong operator tokens and scan access, no echoed secret, cache-control, protected mutation guard, frontend contract.
- JavaScript: `node --check static/pro-unified.js` and separate inline script extraction/syntax check **passed**.
- Optional Node.js DOM simulation (`node tools/test_operator_frontend_node.js`) **passed**: missing token opens dialog, invalid token refused, authorized token submitted in header, clearing and cancelling block commands.
- Python compilation and distribution manifest verification required in extracted package acceptance.
- **Limitation:** Headless Chromium browser automation could not open the local app because this test environment has a managed `URLBlocklist` browser policy. Actual Windows 11 visual interaction was not verified; Node simulation is not a browser replacement.
- Scans still require available and verified actual data; this auth fix is not evidence of complete 3,226-stock market coverage or mathematical strategy accuracy.

## Immediate workaround for users retaining the older v6.6.2 installation

Open `output/operator_token.txt` (created when `start.bat` starts the backend), copy its text, go to **Operations & Access**, paste under **Operator access** and click **Save token**, then return to the Screener and click **Run Server Scan**. If `ALPHAPULSE_API_TOKEN` is configured, use its value instead. Never disclose the token. The new v6.6.3 flow performs this verification directly when Server Scan is clicked.

## Security and operating scope

- A 401 remains the correct backend response to unauthorized requests. The user interface now avoids submitting them in the first place.
- All operational tokens, `.env`, local paper databases, WAL and account state are excluded from the distributable ZIP.
- Exchange broker execution remains disabled, and the scanner is neither a guaranteed live feed nor a backtested profitable strategy.
