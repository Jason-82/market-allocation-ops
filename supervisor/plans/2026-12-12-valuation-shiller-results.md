# Valuation, Shiller route: build results and side-by-side (2026-12-11 close)

Built 2026-12-12 under `supervisor/plans/2026-12-12-valuation-shiller.md`; Jason approved the build that day. Decision
support only; not financial advice. **Nothing here is official.** Under Mode A, the switch to Shiller becomes official
only after Jason approves this side-by-side. Until then the Valuation treatment he chose on 2026-12-12 stands: the last
verified 85 (2026-11-19 close), with a stale-data warning, in a blend labelled PROVISIONAL.

## 1. Source file

| Item | Value |
|---|---|
| Landing page | `https://shillerdata.com/` (HTTPS). The first 4 fetches, 16:30-16:36Z, reset (`ws_closed_mid_exchange`); the 5th, 16:39:22Z, succeeded |
| File link (the only `.xls` link on the page; no `old_ie_data.xls` link present) | `https://img1.wsimg.com/blobby/go/e5e77e0b-59d1-44d9-ab25-4763ac982e53/downloads/0d0587e6-7cac-4f90-aca1-314aab25f4ae/ie_data.xls?ver=1796408277969` |
| Downloaded | 2026-12-12T16:39:36Z, HTTPS, first attempt, into a new empty scratch directory |
| Last-Modified | Fri, 04 Dec 2026 18:17:47 GMT (ETag `f332247fe239c78be11fc3b9463bcd7d`) |
| Size | 1,666,560 bytes |
| sha256 | `fff204626299078fb5ddfa31272739579de493f8e8a68efdf2ebcdc33578f447` |
| Content | OLE2/BIFF8. Sheets: Disclaimer, Index Plot, PE (CAPE) Plot, Excess CAPE Yield (ECY), Data. The Data header is on sheet row 7 (0-based); monthly rows run 1871.01-2026.12 |
| Latest rows | E and D through **2026-09**. P runs through 2026-12, and the footnote says "Dec price is Dec 3rd close". "Nov/Dec CPI estimated". "Dec GS10 is Dec 3rd value" |
| Raw file | Kept in the scratchpad only; not committed |

Parser check: the stdlib reader (`tools/xls_biff8.py`) and `xlrd` 2.0.1 (scratch venv, never a repo dependency) agree on
all **37,014** Data-sheet cells, with exact float equality and 0 differences.

Shiller's conventions were pinned from the file itself, and the tool re-checks them on every load:
- real earnings = E × CPI(latest row) / CPI, max difference 7e-15;
- CAPE(t) = real price(t) / mean real earnings over months t-120..t-1, blanks skipped. This reproduces his CAPE
  column in all 1,752 months, max difference 2e-14.

## 2. Reconciliation targets (all exact; no tolerance changed)

| Target | Required | Shiller route | Result |
|---|---|---|---|
| 2026-08-14 validate() | 89; components within 1.5 of 99.4 / 96.8 / 100.0 / 89.3 / 49.8 | 89; 99.35 / 96.79 / 100.0 / 88.89 / 49.75 (unrounded 88.85; published 88.97, informational) | PASS |
| 2026-09-17 validate() | 86; ERP 81.5 ± 1.5 | 86; ERP 81.48 (unrounded 86.435) | PASS |
| 2026-11-19 regression | CAPE 153/155, P/E 143/156, P/S 27/27, ERP 22/27; 85.3541069295 → 85 | 153/155, 143/156, 27/27, 22/27; **85.3541069295** → 85 | PASS |

Target 3, anchor rows from committed Multpl-based packets against Shiller's January rows (rounded half-up to 2 dp):

| Metric | Multpl row | Shiller January row | Same? | Note |
|---|---|---|---|---|
| CAPE | 43.77 (Jan 2000) | 2000: 43.77 | yes | |
| CAPE | 40.57 (Jan 1999) | 1999: **40.58** (40.57696) | differs by 0.01 | Multpl's row looks truncated, or comes from an older vintage |
| CAPE | 37.14 (year not recorded) | 2025: **37.13** (37.12922) | differs by 0.01 | the nearest Shiller row; vintage difference |
| P/E | 24.29 (Jan 1998) | 1998: 24.29 (24.29047) | yes | the 11-19 current value 24.2925 sits 0.0025 above it |
| P/E | 24.88 (Jan 2020) | 2020: 24.88 | yes | |
| P/E | 25.01 (year not recorded) | 2018: **24.97**, 2024: **25.07** | differs | Multpl also had one unobserved row in [24.88, 25.01]. Shiller has 24.97 (2018) and 25.07 (2024), so Multpl's 25.01 is most likely Jan 2024 with older earnings |
| P/E | 25.37 / 25.93 / 27.55 | 1895: 25.37; 1992: 25.93; 2001: 27.55 | yes | years inferred by value |
| EY | 3.18 (2003), 3.55 (2025), 1.41 (2009) | 3.18, 3.55, 1.41 | yes | |
| ERP row | 0.868571 (2003), 1.079048 (2025), 1.1075 (2009) | the same to 6 dp | yes | |
| ERP step | 1.54 (2001) | 1.530952 (EY 2001 = 3.63) | yes | The "1.54" came from the rounding-edge up-step display, which rounds up (`_ceil`). 1.530952 displays as 1.54, while 3.62 would have displayed 1.55. The first draft of this file said "differs"; the audit corrected it |

None of these differences changes any count in the three reconciliation cases, or at 12-11 (the audit checked the margins).

Anchors with no recorded year are matched to the nearest Shiller value, so "same" for those is weak evidence.

The 11-19 case passes under half-up, half-even, truncated and unrounded history alike, so the data do not discriminate
the 2-decimal rounding convention. Only the `round2` unit test pins it. The windows are discriminated: 1881 start,
convention B, December rows and February rows all fail the targets.

The 09-17 case is thin: 0.0645 below its flip, with ERP 0.009 below the 2025 row and CAPE 0.03 above the 1999 row.

## 3. Side-by-side at the latest completed close, 2026-12-11

Inputs common to all three readings, except where a column states otherwise:
- **SPX:** FRED SP500 for 2026-12-11 = 7066.17.
- **10y:** FRED DGS10 = 4.93% (2026-12-10). The 12-11 value was not yet posted, and there is no same-day cross-check.
- **Forecasts:** institutional forecasts carried from `supervisor/runs/2026-12-10/valuation_facts_unscored.json`:
  - RA 3.3, giving risk 67.00;
  - Vanguard 4.8-6.8, giving 37.50;
  - Schwab 5.9, giving 36.25;
  - institutional risk 46.9167.

| Component | (A) Last verified official, 2026-11-19 close (Multpl) | (B) Non-official Multpl re-price to 12-11 (k = 7066.17/7225.31 = 0.977975) | (C) **Shiller route, 12-11** |
|---|---|---|---|
| CAPE value | 37.60 (37.86 × 0.993152) | 37.03 | **36.78** = 7066.17 / E10 192.1302 |
| CAPE count / risk | 153/155 → 98.71 | 152/155 → 98.06 | **150/155 → 96.77** |
| P/E value | 24.29 (24.2925) | 23.92 | **23.91** = 7066.17 / E 295.5184 (2026-09) |
| P/E count / risk | 143/156 → 91.67 | 142/156 → 91.03 | **142/156 → 91.03** |
| P/S value | 3.52 | 3.46 | **3.46** = 7066.17 / 2,042.16 (sales to 2025-09-30) |
| P/S count / risk | 27/27 → 100 | 27/27 → 100 | **27/27 → 100** (bound: 3.46 > 3.35) |
| Earnings yield | 4.12% | 4.18% | **4.18%** |
| 10y used | 5.07% (11-18) | 4.93% (12-10) | **4.93% (12-10)** |
| ERP tightness, count / risk | +0.95pp, 22/27 → 81.48 | +0.75pp, 21/27 → 77.78 | **+0.75pp, 21/27 → 77.78** |
| Institutional risk | 46.92 | 46.92 | **46.92** |
| Unrounded | 85.3541 | 84.1064 | **83.7193** |
| **Score** | **85** | **84** | **84** |
| Confidence | 73 | none assigned | 72 (tool heuristic: band top 79 for the >12-month sales denominator, less 7 minor issues) |

Reading (B) uses the count-preserving Multpl context from the 2026-12-10 report:
- the 11-19 Multpl rows times k;
- the counts taken from the committed anchor rows.

Its P/E and ERP counts assume that no Multpl row lies in the unobserved gaps [23.92, 24.29) and [0.748, 0.837). The
Shiller history confirms no row there.

### Why the readings differ

- **(A) → (C), total −1.635.** It splits into a small source effect and a larger price/rate effect.
  - **Source change at the same 11-19 close: −0.128.**
    - The Shiller route at 7175.83 gives 85.2259 → 85. This is hypothetical, since the file postdates that close.
    - The whole difference is P/E: Shiller's E (295.5184, Sep 2026) is 0.04% above Multpl's implied 295.39.
    - That gives P/E 24.2822 instead of 24.2925, below the Jan-1998 row at 24.29 (142 vs 143/156).
    - The CAPE, ERP and P/S counts are unchanged.
  - **Price and rates, 11-19 → 12-11, both on Shiller: −1.507.**
    - SPX fell 1.53% and the 10y fell from 5.07 to 4.93.
    - CAPE fell below three rows: 37.13 (Jan 2025), 36.98 (Jan 2001) and 36.94 (Jan 2022). That is 153 → 150, −0.581.
    - ERP tightness fell from +0.95 to +0.75pp, below the 2003 row at 0.8686. That is 22 → 21, −0.926.
    - P/E stays at 142.
- **(B) → (C), −0.387: entirely CAPE, from newer earnings.**
  - Multpl's 11-19 CAPE implies E10 = 190.84. It stated earnings "through 2026-06-30".
  - Shiller's E10 over the 120 months 2016-10..2026-09 is 192.13, 0.68% higher. The same window ending 2026-06 gives
    188.06; Multpl sits between the two.
  - The re-price's 37.03 stays above the 2001 (36.98) and 2022 (36.94) rows; Shiller's 36.78 falls below both
    (152 → 150).
  - The P/E, P/S and ERP counts are identical. The earnings levels are 295.39 vs 295.52.
- **(A) → (B), −1.248: price and the 10y only.** It assumes Multpl's denominators had not changed since 11-20.

### CAPE definition notes

These are disclosed, and nothing in them changes the score.
- **CPI dollars.** E10 is in 2026-12 CPI dollars, Shiller's latest row; that CPI is an estimate.
  - On a September-2026 CPI basis, CAPE would be 36.89, still below 36.94.
- **Shiller's own window.** Shiller's own CAPE column for 2026-12 is 38.33 at his Dec-3 price, 7405.98. His formula
  averages months t-120..t-1, which for December has only 118 months with earnings (2016-12..2026-09).
  - At 7066.17 his window gives 36.57; the spec's "120 most recent months with earnings" gives 36.78.
  - Both are below 36.94, so the count is unchanged.
- **CAPE from 1881 (N=146):** CAPE risk 96.58, 83.6597 → 84, no change.

### Rounding edges at (C), 83.7193 → 84

- **Distances.** +0.7807 to 84.5 (→ 85) and −0.2193 to 83.5 (→ 83). The down edge is the near one.
- **Single inputs that flip the score, each alone:**
  - Vanguard at its 6.8% range high instead of the midpoint: 83.0943 → 83.
  - P/S neutral-50, i.e. SPX below 6841.24, −3.18%: 78.7193 → 79.
  - Convention B, keeping the 2026 January row: 82.7228 → 83.
  - ERP tightness reaching the 2003 row at +0.87pp, i.e. 10y ≥ 5.06% (+12bp): 84.6453 → 85.
  - ERP tightness below the 2024 row at +0.068pp, i.e. 10y below about 4.25% (−68bp): 82.7934 → 83.
- **Forecast midpoints,** each moved alone:
  - RA (scored 3.30%): ≤ 1.651% → 85, > 3.739% → 83;
  - Vanguard (5.80%): ≤ 4.550% → 85, > 6.151% → 83;
  - Schwab (5.90%): ≤ 4.650% → 85, > 6.251% → 83.
- **Holds:**
  - CAPE ≥ 36.94 (SPX 7097.29, +0.44%, this ratio alone): 83.9129 → 84.
  - P/E ≥ 24.29 (SPX 7178.14, +1.58%): 83.8475 → 84.
  - RA fallback 3.2%: 84.
  - CAPE from 1881: 84.
- **A real SPX move shifts every ratio at once.**
  - At about +0.44% CAPE gains a row (+0.19); at +1.58% P/E also gains one (+0.13); and ERP gains a row near +2.97%.
  - All three together give 84.97, so a rally of about 3% (SPX ≥ 7276.74) would take (C) to 85.
  - Whole-market path on the way down (from the audit, which moves every ratio together):
    - SPX −1.34% (6971.48) → 83, as P/E crosses the 23.73 and 23.59 rows together with CAPE;
    - SPX ≤ −3.19% → about 78, the P/S cliff;
    - 10y ≤ 4.25% → 83. The threshold is 4.2503%, so a 4.25 print itself flips; the packet's "< 4.25" is the
      safe-side rounded bound.

## 4. Multiplier effect at the 2026-12-10 module mix

Quant 92, Macro 49, Liquidity 33, Sentiment 44; `tools/dca_calc.py`; baseline $220,000 (era from 2026-11-19); 75/25
catch-up split; blended robo cash 6.77%.

| Valuation | Overall | Raw multiplier | Operational | Deploy | Effective |
|---|---|---|---|---|---|
| 85 (A, last verified) | 66.10 | 0.67375 | **0.65x** | $143,000 | 0.6170x |
| **84 (B re-price and C Shiller)** | **66.00** | **0.67500** | **0.70x** | **$154,000** | **0.6645x** |
| 83 (C's near flip) | 65.90 | 0.67625 | 0.70x | $154,000 | 0.6645x |
| 79 (C with P/S neutral-50) | 65.50 | 0.68125 | 0.70x | $154,000 | 0.6645x |
| 50 (spec-literal neutral-50 for all ratios) | 62.60 | 0.71750 | 0.70x | $154,000 | 0.6645x |

**This multiplier sits on a rounding edge, and it must be stated.**
- At Valuation 84 the overall is exactly 66.00. The slow-band raw multiplier is then exactly 0.675, the midpoint between
  0.65x and 0.70x.
- `dca_calc` rounds the tie half-up (Decimal), which gives 0.70x.
- So the switch from 85 to 84 is the single input that flips the multiplier, from 0.65x to 0.70x (+$11,000 deployed).
- At this mix any module rising by one point does the same in reverse. Quant 93, or Macro, Liquidity or Sentiment +1,
  takes the overall above 66.00 and back to 0.65x.
- The flip is a property of the 66.00 tie. It is not evidence that valuation has improved:
  - (C) is 84 mainly because SPX fell 1.5% and the 10y fell 14bp since 11-19;
  - the source change on its own moves the score by −0.13, which would still round to 85.

## 5. Verification

- **Self-test** (`python3 -I tools/valuation_expected_returns.py --self-test --cache <FRED dir> --shiller <ie_data.xls>`)
  passes:
  - the unit checks, including `tools/xls_biff8.py --self-test` (8 groups, synthetic OLE2/BIFF8 files covering SST
    CONTINUE, RK, MULRK, FORMULA/STRING, BOOLERR, the mini stream, version-4 sectors, loop detection);
  - the three reconciliation targets;
  - the rounding-edge consistency checks.

  The Multpl-path validation is skipped, because no Multpl cache exists (Multpl is unreachable).
- **Parser vs xlrd:** 37,014/37,014 cells identical.
- **Blind re-implementation:** a separate agent worked from the updated spec only and parsed with xlrd. It did not
  import the tool. It reproduced:
  - every count and score: 12-11 83.7193307141 → 84; CAPE-from-1881 83.6596753893;
  - 11-19 85.3541069295 with the four required counts;
  - 08-14 88.8501481941 → 89 and 09-17 86.4354758294 → 86;
  - every annual row in section 2.

  Two disagreements, both about edge statements, not scores:
  1. **Up edge.** The blind says 10y "≥ 5.05" flips the score to 85, and the tool prints 5.06. The exact threshold is
     4.18216 + 0.868571 = 5.0507%. The tool rounds the printed bound up, so the stated value really flips. This is
     display rounding, not a disagreement.
  2. **Down edge.** The blind says the score moves down only at 10y ≤ 3.93. That is wrong. Losing the 2024 row (0.068095)
     needs only 10y < 4.2503%, giving 82.7934 → 83. The blind itself states that drop ("losing one ERP count → 82.79")
     elsewhere in its report. The tool is right.

  The blind also flagged as spec ambiguities: CPI basis (§3 notes), the Shiller window vs "120 most recent months",
  unrounded current values and the DGS10 January mean, RA 3.3 vs the 3.2 fallback, and Schwab's 12-month flag date.
  None changes a count.
- **Adversarial audit:** a separate agent with full code access. It could not refute the 12-11 reading (its own
  xlrd-based blind also gives 83.7193 with the same counts), any reconciliation target, or the absence of loosened
  tolerances.
  - **Confirmed sound:**
    - full parity with xlrd;
    - RK decoding against xlrd on 300,000 random values;
    - every SST CONTINUE split case;
    - DIFAT on a 7.6 MB synthetic file;
    - link selection.
  - **Multpl path:** run on a synthetic Multpl cache, it is identical before and after the change, except column
    widths and the ERP up-probe fix. The audit judged that fix genuine: the old code printed "-> 83.7193 -> 84" where
    the end-to-end result is 84.6453 → 85.

  Its findings, and what was done about each (all fixed in a follow-up commit; no score, window or tolerance changed):
  1. **F1 (medium). P/S cliff hidden.** With P/S at or below 3.35, the rounding-edge "up" step probed exactly 3.35.
     The bound is strict (> 3.35), so the +5-point cliff was not reported as a flip. **Fixed:** the probe now steps
     just above the bound, and the self-test asserts the cliff is reported.
  2. **F2 (medium). Forecast thresholds missing.** The Shiller packet omitted the forecast-midpoint flip thresholds,
     and the self-test did not check them end to end. **Fixed:** both added; the thresholds are in section 3.
  3. **F3 (medium). File-date gate skippable.** The "file dated on or before ASOF" gate only ran when
     `--shiller-meta` was passed. Without it, ASOF 2026-12-02 scored 86 on a file dated 12-04. **Fixed:** the Shiller
     route now requires `--shiller-meta`.
  4. **F4 (medium/low). Provenance unchecked.** The `--shiller-meta` sha256 and size were never checked against the
     scored file. **Fixed:** a mismatch now fails the run.
  5. **F5 (low/medium). Spurious anchor flag.** The 2001 ERP anchor was flagged as differing, and this file's first
     draft wrongly concluded that Multpl's EY row was 3.62. **Fixed:** the anchor is compared with the display rounding
     it was recorded under, and section 2 is corrected.
  6. **F6 (low). Rounding convention untested by data.** The 2-decimal rounding is not discriminated by the data.
     **Disclosed** in section 2, not changed.
  7. **F7 (low). Unexplained CAPE gap.** The packet printed Shiller's own CAPE 38.33 next to 36.78 without explanation.
     **Fixed:** the packet now gives his price, his window and the value rescaled to the close (36.57). The
     whole-market path is in section 3.
  8. **F8 (low). Nested EOF.** `xls_biff8` stopped a sheet at the first EOF, including one belonging to an embedded
     chart substream; the TABLE record was also missing from the pending-STRING allowlist. Neither affects
     `ie_data.xls`, whose Data sheet has no substream. **Fixed,** with a new synthetic test.

  **Paths the real file never exercises.** It does not use SST CONTINUE, STRING, DIFAT or the mini stream for its
  Workbook stream. Those paths rest on synthetic tests only.

**Disagreements, all listed:**
- blind vs tool on two edge statements (above; the tool is right on both);
- audit findings F1-F8 (above).

No disagreement on any score, count, component, annual row or reconciliation target.

## 6. Proposed CLAUDE.md text (data-sources section; the Supervisor merges it)

> - **Shiller (`shillerdata.com`, file host `img1.wsimg.com`)**: Valuation source for CAPE, trailing P/E, earnings
>   yield and dividend yield. It is primary once Jason approves the switch; the build was approved 2026-12-12.
>   - **Where to run.** Only the `market-allocation-ops` environment allows both hosts. The landing page links
>     `ie_data.xls` with a protocol-relative URL whose UUID path and `?ver=` token rotate with each upload. Take only
>     the file named exactly `ie_data.xls`, never `old_ie_data.xls` or a mirror. Use HTTPS only.
>   - **Download.** `python3 -I tools/valuation_expected_returns.py --fetch-shiller NEWDIR` downloads it into a new
>     empty directory and records URL, Last-Modified, size and sha256. Then pass
>     `--shiller NEWDIR/ie_data.xls --shiller-meta NEWDIR/shiller_fetch.json`. The meta file is required: the tool checks
>     the sha256 and refuses a file dated after the ASOF.
>   - **Connection resets.** shillerdata.com reset the first four connections on 2026-12-12 (`ws_closed_mid_exchange`)
>     and answered the fifth. Retry with backoff, and report it if it keeps failing.
>   - **Earnings and CPI lag.** Earnings lag 2-3 months; the newest row has a single-day price and estimated CPI.
>   - **Official close.** The current values use the FRED `SP500` official close (k = 1), never Shiller's
>     monthly-average price.
>   - **Raw file.** Never commit it.
> - **Multpl** is now optional. When a complete cache exists, the original path still runs. P/S keeps Multpl's last
>   sales figure (2,042.16, 12 months to 2025-09-30), flagged stale. While P/S > 3.35 it scores exactly 100 (27/27).
>   At or below 3.35 the percentile cannot be determined, so it scores neutral 50 and is disclosed.

## 7. Open questions for Jason (not decided in this build)

1. **Approve the switch?** The Shiller route gives 84 at the 2026-12-11 close (83.7193; confidence 72), against the last
   verified 85 (2026-11-19). At the 2026-12-10 mix that moves the multiplier from 0.65x to 0.70x through the 66.00 tie
   (section 4).
2. **Offline fixture?** Should a small derived fixture of the annual January rows be committed, with source and retrieval
   date, so the self-test runs offline? It is derived data, not the raw file, but it is still an exception to the
   raw-downloads rule. Today the Shiller self-test needs the downloaded file.
3. **CAPE window:** keep 1872 (partial-window early rows, N=155, the recommended continuity choice) or start in 1881
   (N=146)? At 12-11 both give 84 (83.7193 vs 83.6597).

Not decided here, and flagged for completeness:
- whether to adopt CLAUDE.md text like that in section 6;
- whether the confidence heuristic should keep deducting for the P/S bound and the estimated CPI.
