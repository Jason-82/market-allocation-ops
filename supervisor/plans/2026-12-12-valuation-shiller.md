# Valuation: Shiller's spreadsheet as the source for CAPE, P/E and earnings yield

Status: approved for build and verification by Jason on 2026-12-12 ("go ahead with the Shiller route").
The switch becomes official only after Jason has seen the old and new readings side by side and
approved it. Until then the Valuation treatment stays as Jason chose on 2026-12-12: keep the last
verified 85 (2026-11-19 close) with a stale-data warning, in a blend labelled PROVISIONAL, reviewed
no later than the first run in January 2027.

## Why

- www.multpl.com has refused every connection since 2026-11-24. The last probe was 2026-12-12T15:12Z: curl
  rc 35, and the agent proxy reported `ws_closed_mid_exchange`. Other projects report the same outage. No
  official Valuation score has been possible since the 2026-11-19 close.
- The module spec already prefers Shiller's own data:
  - `supervisor/modules/valuation_expected_returns.yaml:174` names Shiller as the preferred source for CAPE
    and long-run earnings history;
  - `:277` is the splice rule: Multpl is only a Shiller-derived proxy;
  - `:711` recommends ingesting Shiller's primary spreadsheet directly.

## Network

- Environment `market-allocation-ops` was created 2026-12-12 with Jason's approval. It allows:
  - fred.stlouisfed.org, www.multpl.com and www.ssga.com;
  - shillerdata.com, the landing page;
  - img1.wsimg.com, the file host.
- Sessions that download Shiller's file must run in that environment. The Default environment does not allow
  either Shiller host.
- HTTPS only. Never use plain http://, never disable TLS, and never change proxy settings. Do not use
  third-party mirrors such as datahub.io or GitHub copies: they would route around the primary source.

## Source facts (WebSearch, 2026-12-12; verify on first download)

- **Landing page:** https://shillerdata.com/ links `ie_data.xls` on img1.wsimg.com.
  - The link is protocol-relative, and its path holds a UUID plus a `?ver=` token. Both rotate with each upload.
  - A look-alike `old_ie_data.xls` sits beside it. Take only the file named exactly `ie_data.xls`.
  - The last upload seen was 2026-12-04. Updates come roughly monthly, in the first week or two.
- **Format:** old BIFF8 `.xls` in an OLE2 container. On the Data sheet the header is around row 8, and rows
  are monthly from 1871.01.
- **Columns:** date (YYYY.MM), P, D, E, CPI, a date fraction, GS10, real price, real dividend, real
  total-return price, real earnings, real TR-scaled earnings, CAPE (from 1881), TR CAPE and Excess CAPE
  Yield.
- **What the values mean:**
  - P is the monthly average of daily closes.
  - E and D are S&P four-quarter totals, linearly interpolated to months.
  - The newest row is provisional: a single-day price and an estimated CPI.
  - Earnings lag about 2-3 months. A download on 2026-11-30 had earnings through 2026-09.
- **No sales data.** Price/sales cannot come from this file.
- **Handling:**
  - Download into a NEW empty directory in the session scratchpad.
  - Parse with `python3 -I`, from scripts kept in a different directory.
  - Never commit the raw `.xls` (CLAUDE.md raw-downloads rule).
  - Record the URL, Last-Modified time, size and sha256.

## Design

### 1. Stdlib-only reader

The repo tools are stdlib-only, so the reader needs:
- the OLE2 compound file layout (header, FAT, mini-FAT, directory, Workbook stream);
- the BIFF8 records BOF/EOF, BOUNDSHEET, SST with CONTINUE, LABELSST, LABEL, NUMBER, RK, MULRK, FORMULA
  (cached numeric result, plus STRING), BOOLERR, BLANK and MULBLANK.

Strict assertions:
- the sheet is named `Data`;
- the header row is found by its labels;
- there is exactly one row per month and 12 months per complete year;
- dates increase monotonically.

Cross-check the parse against `xlrd` in a scratch virtualenv. That is scratch-only and never a repo
dependency.

### 2. Annual history

Keep one observation per calendar year, through ASOF.year-1. The January monthly row stands for Multpl's
"Jan 1, Y" row. Round each derived annual value to 2 decimals, as Multpl's tables are.

- **CAPE:** January rows 1872..2025 at a 2026 as-of, so N = 155 (154 rows + current).
  - Shiller's CAPE column starts in 1881.
  - For 1872-1880, compute a partial-window CAPE: real price over mean real earnings for the available
    months since 1871.01. Multpl's table includes those years. Their exact values are unobserved, but all sit
    far below any plausible current value, so they do not change a count.
  - Report the score under both N=155 (recommended, continuity) and N=146.
- **Trailing P/E:** January rows 1871..2025, P/E = P/E, so N = 156.
- **Earnings yield:** January rows 2000..2025, 100*E/P, paired with FRED's January mean of DGS10 (the
  existing tool logic), so N = 27.
- **Dividend yield:** context only.

### 3. Current values at the official close

Use FRED SP500 at the ASOF. Never use Shiller's monthly-average price for a current value.

- **TTM EPS:** Shiller's latest non-blank E. State its month.
- **Ratios:** P/E = close / E; EY = 100 / P/E; DY = latest D / close (context).
- **CAPE:** close / E10. E10 is the mean of real earnings over the 120 most recent months that have
  earnings, in the dollars of the CPI month used.
  - State the CPI month and how the blank months are handled.
  - Compare the result with Shiller's own CAPE column for the latest month that has one.
- k = 1 by construction. Multpl's embedded-price gates do not apply to Shiller inputs. Keep the
  official-close checks.

### 4. Price/sales

Shiller has no sales data, so keep Multpl's method on its last data.

- **Current value:** current P/S = official close / 2,042.16.
  - 2,042.16 is Multpl's nominal trailing-12-month sales per share for Sep 2025, recorded in
    `supervisor/runs/2026-11-20/valuation_facts.json:232`.
  - Report the 2025-09-30 denominator date and keep the stale-sales confidence cap.
- **History:** Multpl's full Dec-31 rows for 2000-2025 are not available: Multpl is down and no cache
  survived.
  - Known: 26 history rows, the largest being 3.35 (Dec 31, 2025).
  - While current P/S > 3.35, the percentile is exactly 27/27 = 100, whatever the other rows are.
  - If current P/S <= 3.35, the percentile cannot be determined. Treat P/S as unavailable and score it
    neutral 50 under incomplete_row_rule (spec:312), and disclose it.
  - If Multpl returns, use its real table instead.
- Jason accepted keeping P/S scored on the old sales figure, clearly flagged as stale.

### 5. Multpl stays optional

When a complete Multpl cache is present, the original path still works. For CAPE, P/E, EY and DY, Shiller
is primary (spec:174, :277).

### 6. Spec and tool change in the same commit (CLAUDE.md)

Update `supervisor/modules/valuation_expected_returns.yaml`:
- `data_pipeline`: Shiller primary, Multpl secondary, and the P/S rule above;
- the current-value definitions: official close over Shiller denominators;
- a dated methodology note citing Jason's 2026-12-12 approval of the build. The switch itself is approved
  separately, after the side-by-side.

## Reconciliation targets

All must reproduce exactly. Never loosen a tolerance. If one fails, stop and report: do not change
windows, rounding or tolerances to force a match.

1. **The existing validate() cases** (`VALIDATION` in `tools/valuation_expected_returns.py`, about line
   107):
   - 2026-08-14: 89 exact, with components within COMPONENT_TOL 1.5 of 99.4 / 96.8 / 100.0 / 89.3 / 49.8;
   - 2026-09-17: 86 exact, with ERP 81.5 +/- 1.5.
2. **New exact-count regression case: the 2026-11-19 official** (`supervisor/runs/2026-11-20/packets.md`,
   lines 270-306).
   - Inputs: CAPE 37.86*k, P/E 24.46*k, P/S 3.54*k and EY 4.09/k, with k = 7175.83/7225.31 = 0.993152;
     UST10Y 5.07; forecasts RA 3.3, Vanguard 4.8-6.8, Schwab 5.9.
   - Required counts: CAPE 153/155, P/E 143/156, P/S 27/27, ERP 22/27.
   - Required score: 85.3541069295, which rounds to 85.
   - The 11-19 P/E (24.2925) is only 0.0025 above the Jan-1998 row 24.29, so 2-decimal rounding matters.
3. **Anchor rows recorded in committed packets.** Find each row's year in Shiller's January data, and
   report any row that differs.
   - CAPE: 37.14, 40.57 (Jan 1999), 43.77 (Jan 2000).
   - P/E: 24.29 (Jan 1998), 24.88 (Jan 2020), 25.01, 25.37, 25.93, 27.55.
   - Earnings yield:
     - Jan 2003, 3.18 (ERP row 4.048571 - 3.18 = 0.868571);
     - Jan 2025, 3.55 (ERP row 1.079048);
     - Jan 2009, 1.41 (ERP row 1.1075);
     - the 2001 ERP step 1.54.

## Deliverables

- **Branch** `claude/valuation-shiller-reader`, with no pull request:
  - the tool and spec change in one commit;
  - the stdlib parser with unit tests;
  - the self-test passing.
- **Verification:**
  - the self-test;
  - an independent blind re-implementation from the updated spec, without importing the tool;
  - an adversarial audit.
  - Report every disagreement.
- **Side-by-side results** in `supervisor/plans/2026-12-12-valuation-shiller-results.md`.
  - Readings at the latest completed close: the last verified 85, the non-official price-updated 84, and the
    new Shiller-based score, component by component.
  - For each difference, the reason: the source change, the newer earnings, or price.
  - The multiplier effect at the 2026-12-10 module mix (Quant 92, Macro 49, Liquidity 33, Sentiment 44),
    using `tools/dca_calc.py`.
- **Proposed CLAUDE.md text** for the data-sources section, written in the results file. The Supervisor
  merges it.
- **Out of scope:** `tools/quant_risk.py`, `tools/sentiment_technicals.py` and their specs. The Supervisor
  session is changing them in parallel (actual-dividend adjustment, approved 2026-12-12).

## Open questions for Jason (do not decide them in the build)

- Commit a small derived fixture of the annual January rows, with source and retrieval date, so the
  self-test runs offline? It is derived data, not the raw file, but it is still an exception to CLAUDE.md's
  raw-downloads rule.
- CAPE window: keep 1872 (partial-window early rows, N=155) or start in 1881 (N=146)?
