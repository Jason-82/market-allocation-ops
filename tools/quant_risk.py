#!/usr/bin/env python3
"""QuantRisk module engine — fixed-band ETF continuation plus full-history VIX / modern NDX.

Implements supervisor/modules/quant_risk.yaml calculations.formulas.

ETF score inputs (SPY, QQQ; IWM diagnostic) use the method of the agent of record's 2026-09-17
packet ("ETF quantiles remain fixed at uploaded-history calibration"):

  * dev_low / dev_high are held FIXED at the uploaded-history 2025-12-26 calibration
    (files_or_code_needed_for_reproduction.deterministic_test_fixtures_from_uploaded_files).
  * CANONICAL (clean fixture) seed: the 504-observation log-price EMA trend is seeded at
    2025-12-26 by inverting the fixture price_at_r0.5:
        trend = ln(p@r0.5) - dev_low - 0.5*(dev_high - dev_low)
    and risk_smooth is seeded at the fixture risk_smooth. Every cached session strictly after
    2025-12-26 is rolled forward in date order.
  * LINEAGE (re-anchored) seed, sensitivity only: trend re-anchored on the 2026-08-14 published
    p@r0.5 and risk_smooth and rolled forward. This reproduces the 2026-09-17 published composite.
    The two seeds are separate engines and are never differenced against each other.

Known lineage gap (documented, not tuned away): the clean seed puts 2026-09-17 SPY/QQQ r-levels
~0.64% below the published packet and risk_raw ~+0.006 above it; the composite is +0.0019 and
the score is identical. --self-test gates on this gap staying inside LINEAGE_TOL / DOCUMENTED_GAP.

Context rows (0% weight, never blended into the score):
  * VIX: full-history recomputation per spec from FRED VIXCLS since 1990 (504-obs EMA trend,
    full as-of-sample linear 5/95 quantiles, 28-obs smoothing). Validated in --self-test
    against the published 2026-08-14 VIX state.
  * NDX_MODERN_1999 / SPX_MODERN_1999: full recomputation (same formulas) on the index close from
    the spec's modern-window start (NDX 1999-03-10, SPX 1999-01-04), computed only when a daily
    index history reaching back to that start is supplied (--fred-idx, FRED SP500/NASDAQ100);
    otherwise N/A with the reason. Full-history index readings are never mixed with ETF-era
    calibration; they are not computed here (Stooq full histories are not cached).

Price convention (spec data_pipeline.adjusted_or_unadjusted_prices; approved by Jason 2026-12-12)
  * OFFICIAL, with --dividends FILE --dividends-through DATE: every ETF close after the 2025-12-26
    seed is adjusted for the dividends ACTUALLY PAID with the discrete forward total-return method
    this tool already used for its sensitivity (_div_discrete):
        ln P_adj(t) = ln P(t) + sum over ex-dates e with seed < e <= t of -ln(1 - D_e / P(e-1))
    P = cached split-adjusted Robinhood close, D_e = FILE amount per current share, e-1 = the
    cached session before e. Only ex-dates after the seed and on or before the as-of count. The
    seed, the fixed bands and the engine are unchanged, so the composite, every SPY/QQQ/IWM risk
    value and the r-levels come from the adjusted closes. C(t) = exp(sum ...) >= 1 is the
    cumulative factor: engine levels are in ADJUSTED units, and level / C(as-of) is the RAW-PRICE
    EQUIVALENT, comparable with traded closes (identical to the level on a series back-adjusted
    to the as-of, the uploaded yfinance base's convention). Risk values do not depend on the units.
    Template keys, triggers, CSV and snapshot carry traded closes and raw-price equivalents; the
    *_adjusted keys carry adjusted units. FILE is tools/dividends.py output
    (symbol,ex_date,amount,prev_close,factor,source); DATE is the last session of the bars it was
    built from (its report's 'last'). Refused (exit 2): as-of after DATE; a FILE row after DATE;
    no SPY/QQQ/IWM row on or before the seed (coverage of the seed not shown, so a post-seed
    dividend could be missing); an ex-date in (seed, as-of] that is not a cached session;
    prev_close not equal to the cached prior close (to the cent); factor != 1 - amount/prev_close;
    duplicate, malformed or unsourced rows. The 2026-09-17 lineage validation keeps the raw-close
    engine, the agent of record's convention.
  * LEGACY, without --dividends: raw split-adjusted closes after the seed on the adjusted base,
    byte-identical to the tool before 2026-12-12, with the assumed-dividend sensitivity (DIV_EVENTS,
    DIV_YIELD) and its confidence deduction. Not the official convention since 2026-12-12; kept
    for comparison and for the self-test gates.

Inputs
  --cache DIR      DIR/{SPY,QQQ,IWM,SPX,NDX,VIX}.csv, header date,low,high,close
                   (Robinhood split-adjusted raw closes, NOT dividend-adjusted).
  --fred-vix CSV   FRED VIXCLS (observation_date,VIXCLS): VIX spot of record, VIX risk row,
                   bar cross-check.
  --fred-vix3m CSV FRED VXVCLS (observation_date,VXVCLS): VIX/VIX3M term structure.
  --fred-idx CSV   FRED observation_date,SP500,NASDAQ100[,...]: SPX/NDX close cross-check and
                   modern-window rows where the history is long enough.
  --dividends CSV  tools/dividends.py output: the dividends actually paid (official convention).
  --dividends-through DATE
                   last session covered by --dividends; required with it.
  --now T          America/Chicago wall clock YYYY-MM-DDTHH:MM (default: system clock).

Row rules, applied in order to every cached series:
  1. Current-day intraday rule (spec incomplete_row_rule): a row dated today (America/Chicago)
     before the 15:00 CT close is excluded and disclosed; a row dated after today is refused.
  2. Incomplete-final rule: a FINAL row with a missing close, missing low/high, low==high==close
     (interpolated/synthesized shape) or close outside low/high is refused unless
     --drop-incomplete-final is given; then it is dropped, the NEW final row is re-checked, and
     dropping repeats until the final row is clean (refused if more than MAX_DROP_FINAL rows
     would go). Every dropped row is disclosed and costs confidence.
  3. Any remaining row with a missing / non-positive close is refused.
  4. Interior-gap guard: each ETF series (SPY/QQQ/IWM) is checked against the NYSE session
     calendar between its first and last row. A missing session or a non-session row is refused
     unless --allow-session-gaps is given; then it is disclosed and costs confidence.
     SPX/NDX/VIX cache gaps are disclosed only (they are not score inputs).

Continuity check: after 2026-09-17 the SPY/SPX and QQQ/NDX close ratios (Robinhood caches) may
not move more than RATIO_JUMP_TOL (0.5%) per session except on the assumed ex-dividend dates
(looser 1.0% bound, reported). A break puts a WARNING line in the packet header and costs confidence; it is
not a refusal. The ex-dividend dates and amounts in DIV_EVENTS are assumed, not verified.
With --dividends the check runs on the actual-dividend-adjusted ETF closes: the ex-dividend drop
disappears, so no session is exempt; every session, actual ex-dates included, is held to 0.5%,
and the actual ex-dates are reported with their adjusted and raw-close ratio changes.

Exit codes
  0  report written (self-test: all checks passed)
  1  self-test failed
  2  refused: a data guard tripped (intraday/future row, incomplete final row, missing session,
     mismatched ETF dates, as-of not a cached session, unreadable input, a dividends-file guard);
     also argparse usage errors
  3  report written but the 2026-09-17 lineage validation FAILED and --allow-unvalidated was
     not given; the packet header carries a VALIDATION FAILED warning

Usage:
    python3 tools/quant_risk.py --cache DIR [--fred-vix F] [--fred-vix3m F] [--fred-idx F]
                                --dividends F --dividends-through YYYY-MM-DD
                                [--asof YYYY-MM-DD] [--now YYYY-MM-DDTHH:MM]
    python3 tools/quant_risk.py --cache DIR --fred-vix F [--fred-idx F] --self-test
                                [--dividends F --dividends-through YYYY-MM-DD]

Stdlib only. Decision support only; not financial advice.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import datetime as dt
import hashlib
import io
import math
import os
import shutil
import sys
import tempfile

SEED_DATE = "2025-12-26"
REANCHOR_DATE = "2026-08-14"
VALIDATION_DATE = "2026-09-17"
H_TREND = 504  # observation-count halflife
H_SMOOTH = 28  # observation-count halflife
DELTA_SESSIONS = 20
R_LEVELS = (0.2, 0.5, 0.8, 0.9)
WEIGHTS = {"SPY": 0.60, "QQQ": 0.40}  # official composite; IWM is diagnostic only
ETFS = ("SPY", "QQQ", "IWM")
SERIES = ("SPY", "QQQ", "IWM", "SPX", "NDX", "VIX")
MAX_DROP_FINAL = 3
RATIO_JUMP_TOL = 0.005  # SPY/SPX, QQQ/NDX per-session ratio jump tolerance
EXDIV_JUMP_TOL = 0.010  # looser bound on assumed ex-dividend dates (expected drop ~0.3%), never unbounded

# Spec history_windows.
MODERN_START = {"SPX": "1999-01-04", "NDX": "1999-03-10"}
VIX_FULL_START_BY = "1990-01-31"  # VIX_FULL_HISTORY: "1990 onward"

EXIT_OK, EXIT_SELFTEST_FAIL, EXIT_REFUSED, EXIT_UNVALIDATED = 0, 1, 2, 3


class Refuse(Exception):
    """A data guard refused the run (exit 2)."""


# Verbatim from quant_risk.yaml deterministic_test_fixtures_from_uploaded_files.
FIXTURES = {
    "SPY": {
        "dev_low": -0.21496076081706295,
        "dev_high": 0.44640374315131187,
        "risk_raw": 1.0,
        "risk_smooth": 0.9902766253271554,
        "price_at_r0_2": 401.33246349034664,
        "price_at_r0_5": 489.40947976853505,
        "price_at_r0_8": 596.8160083642703,
        "price_at_r0_9": 637.6218031795744,
    },
    "QQQ": {
        "dev_low": -0.4310183623750675,
        "dev_high": 0.6399819596397465,
        "risk_raw": 0.9256554977445975,
        "risk_smooth": 0.9208914491037786,
        "price_at_r0_2": 286.80335953065827,
        "price_at_r0_5": 395.4786957395883,
        "price_at_r0_8": 545.3332172950608,
        "price_at_r0_9": 606.9807322152335,
    },
    "IWM": {
        "dev_low": -0.14953250892067627,
        "dev_high": 0.40090574902138165,
        "risk_raw": 0.821953596392444,
        "risk_smooth": 0.7762091605826392,
        "price_at_r0_2": 178.533772692958,
        "price_at_r0_5": 210.58918886694363,
        "price_at_r0_8": 248.40009707242604,
        "price_at_r0_9": 262.4562933498076,
    },
}

# Seam check: u at 2025-12-26 from the cached close must reproduce these (6 dp).
SEAM_U = {"SPY": 1.020048, "QQQ": 0.925655, "IWM": 0.821954}

# Agent of record, published 2026-09-17 packet.
VALIDATION_0917 = {
    "SPY": {"spot": 762.60, "risk_raw": 0.9935, "risk_smooth": 0.9938,
            "r0.2": 451.22, "r0.5": 550.25, "r0.8": 671.00, "r0.9": 716.88},
    "QQQ": {"spot": 716.92, "risk_raw": 0.9203, "risk_smooth": 0.9340,
            "r0.2": 331.46, "r0.5": 457.06, "r0.8": 630.25, "r0.9": 701.50},
    "IWM": {"spot": 285.43, "risk_raw": 0.8906, "risk_smooth": 0.9545,
            "r0.2": 195.17, "r0.5": 230.21, "r0.8": 271.54, "r0.9": 286.91},
    "composite": 0.9698,
    "score": 97,
}

# Handoff latest_state (2026-08-14). Its p@r0.5 and smooth are the re-anchor point for the
# lineage seed. Comparison only; never forced.
REFERENCE_0814 = {
    "SPY": {"spot": 776.34, "risk_raw": 1.000, "risk_smooth": 0.992, "delta_4w": 0.001,
            "r0.5": 542.30, "r0.9": 707.20, "r0.8": 661.78},
    "QQQ": {"spot": 731.07, "risk_raw": 0.957, "risk_smooth": 0.942, "delta_4w": -0.008,
            "r0.5": 449.35, "r0.9": 687.82, "r0.8": 618.38},
    "IWM": {"spot": 305.09, "risk_raw": 1.000, "risk_smooth": 0.962, "delta_4w": 0.015,
            "r0.5": 228.17, "r0.9": 283.97, "r0.8": 268.86},
    "composite": 0.972,
}

# Handoff latest_state.key_metrics.VIX (2026-08-14), reported as a full-history recomputation.
VIX_REF_0814 = {"spot": 14.25, "risk_raw": 0.186, "risk_smooth": 0.385, "delta_4w": -0.035,
                "r0.2": 14.44, "r0.5": 19.17, "r0.8": 25.47, "r0.9": 27.99}
# Published to 3 dp (risk) / 2 dp (prices). Risk: +-0.0006 (rounding + float); prices: 0.05%
# relative (the published r0.8 25.47 vs recomputed 25.4627 is -0.029%).
VIX_TOL = {"risk": 0.0006, "price_rel": 0.0005, "spot_abs": 0.005}

# ---- Documented validation tolerances against the 2026-09-17 agent of record -------------
STRICT_TOL = {"risk": 0.003, "price_rel": 0.005}
LINEAGE_TOL = {
    "spot_rel": 0.00005,     # closes are the same data; must match to the cent
    "risk_raw": 0.010,       # observed SPY +0.0065, QQQ +0.0059
    "risk_smooth": 0.005,    # observed SPY +0.0011, QQQ +0.0030, IWM +0.0017
    "price_rel": 0.010,      # observed SPY -0.64%, QQQ -0.63%, IWM -0.05%
    "composite": 0.005,      # observed +0.0019 vs published 0.9698
    "score": 0,              # SCORE_0_100 must be identical
}
DOCUMENTED_GAP = {
    "price": {"SPY": (-0.0064, 0.0015), "QQQ": (-0.0063, 0.0015), "IWM": (-0.0005, 0.0015)},
    "risk_raw": {"SPY": (+0.0065, 0.0020), "QQQ": (+0.0059, 0.0020), "IWM": (+0.0009, 0.0020)},
    "risk_smooth": {"SPY": (+0.0011, 0.0010), "QQQ": (+0.0030, 0.0010),
                    "IWM": (+0.0017, 0.0010)},
    "composite": (+0.0019, 0.0010),
}
# Fields the known trend-state lineage gap is expected to push outside STRICT_TOL.
KNOWN_STRICT_GAP_FIELDS = {f"{s}_{k}" for s in ("SPY", "QQQ")
                           for k in ("risk_raw", "r0.2", "r0.5", "r0.8", "r0.9")}
REANCHOR_TOL = {"composite": 0.00005, "risk": 0.001, "price_rel": 0.001, "score": 0}

ETF_METHOD = ("Fixed-band continuation: uploaded-history bands fixed at 2025-12-26 fixtures; "
              "trend/smooth seeded 2025-12-26 (clean fixture seed); raw split-adjusted "
              "Robinhood closes after seed")

# ---- Dividend sensitivity inputs (APPROXIMATE, assumed, not verified; sensitivity only) --
DIV_EVENTS = {
    "SPY": [("2026-03-20", 1.75), ("2026-06-18", 1.85), ("2026-09-18", 1.90)],
    "QQQ": [("2026-03-23", 0.72), ("2026-06-22", 0.74), ("2026-09-21", 0.76)],
    "IWM": [("2026-03-18", 0.55), ("2026-06-09", 0.75), ("2026-09-16", 0.75)],
}
DIV_YIELD = {"SPY": 0.012, "QQQ": 0.005, "IWM": 0.010}  # continuous-accrual approximation

# ---- Actual dividends: the OFFICIAL price convention since 2026-12-12 (approved by Jason) ---
DIV_APPROVED = "2026-12-12"
DIV_COLUMNS = ("symbol", "ex_date", "amount", "prev_close", "factor", "source")
DIV_FACTOR_TOL = 1e-11      # CSV factor (printed to 12 dp) vs 1 - amount/prev_close
DIV_PREV_CLOSE_TOL = 0.005  # CSV prev_close vs the cached close of the prior session: to the cent
ETF_METHOD_ADJ = ("Fixed-band continuation: uploaded-history bands fixed at 2025-12-26 fixtures; "
                  "trend/smooth seeded 2025-12-26 (clean fixture seed); split-adjusted Robinhood "
                  "closes after seed adjusted for the dividends actually paid (discrete forward "
                  "total return, approved 2026-12-12)")
GOVERNANCE_NOTE_ADJ = (
    "Supervisor self-run at Jason's request (2026-10-30: 'it would be much easier going forward if "
    "you could simply run them all yourself'; recorded in CLAUDE.md), replacing the external agent; "
    "spec supervisor/modules/quant_risk.yaml via tools/quant_risk.py; one approved methodology "
    "change: ETF closes adjusted for the dividends actually paid (Jason 2026-12-12: 'we need to "
    "adjust the modules for the dividends actually paid').")

# Self-test fixture: the SPY/QQQ/IWM rows of the 2026-12-12 tools/dividends.py dataset (Robinhood
# day bars, adjustment_type split vs all, fetched 2026-12-12; SPY amounts confirmed by SSGA's
# historical distributions) with ex-dates through DIV_FIXTURE_THROUGH, in the --dividends format.
DIV_FIXTURE_THROUGH = "2026-10-28"
_DIV_RH = "robinhood-day-split-vs-all-20261212:offset-step"
_DIV_SSGA = _DIV_RH + ";ssga-hist-distributions-20261212:confirmed"
DIV_FIXTURE = (
    ("IWM", "2025-09-16", "0.676797", "239.35", "0.997172354293", _DIV_RH),
    ("IWM", "2025-12-16", "0.842454", "251.93", "0.996655999682", _DIV_RH),
    ("IWM", "2026-03-17", "0.442026", "248.92", "0.998224224650", _DIV_RH),
    ("IWM", "2026-06-15", "0.695129", "292.95", "0.997627141150", _DIV_RH),
    ("IWM", "2026-09-15", "0.750436", "287.91", "0.997393504915", _DIV_RH),
    ("QQQ", "2025-09-22", "0.693950", "599.35", "0.998842162343", _DIV_RH),
    ("QQQ", "2025-12-22", "0.794080", "617.05", "0.998713102666", _DIV_RH),
    ("QQQ", "2026-03-23", "0.732820", "582.06", "0.998740988901", _DIV_RH),
    ("QQQ", "2026-06-22", "0.813490", "740.62", "0.998901609462", _DIV_RH),
    ("QQQ", "2026-09-21", "0.751430", "721.45", "0.998958444799", _DIV_RH),
    ("SPY", "2025-09-19", "1.831114", "662.26", "0.997235052698", _DIV_SSGA),
    ("SPY", "2025-12-19", "1.993368", "676.47", "0.997053279525", _DIV_SSGA),
    ("SPY", "2026-03-20", "1.796999", "659.80", "0.997276448924", _DIV_SSGA),
    ("SPY", "2026-06-18", "1.903516", "740.96", "0.997431013820", _DIV_SSGA),
    ("SPY", "2026-09-18", "1.888834", "762.60", "0.997523165486", _DIV_SSGA),
)
# Pinned regression (self-test section 13), computed 2026-12-12 with adjusted_engines() on the
# self-test cache (the 2026-12-09 official cache cut at 2026-10-28) with DIV_FIXTURE, as-of
# 2026-10-28, and reproduced to 2e-16 by an independent re-implementation that builds the
# adjusted close series explicitly (no import of this tool). Composite/smooth tolerance 5e-7 (the
# existing composite-pin tolerance), factors 1e-9. Raw-close engine on the same cache: 0.971087.
DIV_PIN = {
    "c0917": 0.9730022,  # 0.9730021931873141
    "c1028": 0.9733259,  # 0.9733258621195967
    "score": 97,
    "smooth": {"SPY": 0.9972375, "QQQ": 0.9374584, "IWM": 0.9003871},
    "C": {"SPY": 1.0078098040, "QQQ": 1.0034066861, "IWM": 1.0067858506},
    "ex": ["2026-03-20", "2026-06-18", "2026-09-18", "2026-03-23", "2026-06-22", "2026-09-21",
           "2026-03-17", "2026-06-15", "2026-09-15"],
}

CLOSE_HOUR_CT = 15  # 15:00 America/Chicago regular close (early-close days treated as 15:00)

# Hard-coded published NYSE full-day closures used to pin the algorithmic calendar.
NYSE_HOLIDAYS_2025 = {"2025-01-01", "2025-01-09", "2025-01-20", "2025-02-17", "2025-04-18",
                      "2025-05-26", "2025-06-19", "2025-07-04", "2025-09-01", "2025-11-27",
                      "2025-12-25"}
NYSE_HOLIDAYS_2026 = {"2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
                      "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"}
NYSE_SPECIAL_CLOSURES = {"2001-09-11", "2001-09-12", "2001-09-13", "2001-09-14", "2004-06-11",
                         "2007-01-02", "2012-10-29", "2012-10-30", "2018-12-05", "2025-01-09"}


def alpha(h: float) -> float:
    return 1.0 - math.exp(math.log(0.5) / h)


# ---------------------------------------------------------------------------------------
# NYSE session calendar (1999 onward is what this module needs)
# ---------------------------------------------------------------------------------------

def _easter(y: int) -> dt.date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l_ = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l_) // 451
    month = (h + l_ - 7 * m + 114) // 31
    day = (h + l_ - 7 * m + 114) % 31 + 1
    return dt.date(y, month, day)


def _nth_weekday(y: int, m: int, wd: int, n: int) -> dt.date:
    d = dt.date(y, m, 1)
    d += dt.timedelta(days=(wd - d.weekday()) % 7)
    return d + dt.timedelta(weeks=n - 1)


def _last_weekday(y: int, m: int, wd: int) -> dt.date:
    d = dt.date(y + (m == 12), m % 12 + 1, 1) - dt.timedelta(days=1)
    return d - dt.timedelta(days=(d.weekday() - wd) % 7)


def _observed(d: dt.date) -> dt.date:
    return d - dt.timedelta(days=1) if d.weekday() == 5 else \
        d + dt.timedelta(days=1) if d.weekday() == 6 else d


_HOL_CACHE: dict[int, set[str]] = {}


def nyse_holidays(y: int) -> set[str]:
    """NYSE full-day closures for year y (weekday dates only)."""
    if y in _HOL_CACHE:
        return _HOL_CACHE[y]
    h = []
    ny = dt.date(y, 1, 1)
    if ny.weekday() == 6:
        h.append(dt.date(y, 1, 2))
    elif ny.weekday() < 5:
        h.append(ny)  # Saturday New Year: NYSE does not observe on the Friday before
    if y >= 1998:
        h.append(_nth_weekday(y, 1, 0, 3))  # MLK
    h.append(_nth_weekday(y, 2, 0, 3))      # Washington's Birthday
    h.append(_easter(y) - dt.timedelta(days=2))  # Good Friday
    h.append(_last_weekday(y, 5, 0))        # Memorial Day
    if y >= 2022:
        h.append(_observed(dt.date(y, 6, 19)))  # Juneteenth
    h.append(_observed(dt.date(y, 7, 4)))
    h.append(_nth_weekday(y, 9, 0, 1))      # Labor Day
    h.append(_nth_weekday(y, 11, 3, 4))     # Thanksgiving
    h.append(_observed(dt.date(y, 12, 25)))
    out = {d.isoformat() for d in h if d.year == y and d.weekday() < 5}
    out |= {d for d in NYSE_SPECIAL_CLOSURES if d.startswith(f"{y}-")}
    _HOL_CACHE[y] = out
    return out


def is_session(d: dt.date) -> bool:
    return d.weekday() < 5 and d.isoformat() not in nyse_holidays(d.year)


def sessions_between(a: str, b: str) -> list[str]:
    d, end, out = dt.date.fromisoformat(a), dt.date.fromisoformat(b), []
    while d <= end:
        if is_session(d):
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def calendar_gaps(dates: list[str]) -> dict:
    """Missing NYSE sessions and non-session rows between the first and last date."""
    if not dates:
        return {"missing": [], "extra": []}
    have = set(dates)
    exp = sessions_between(dates[0], dates[-1])
    exps = set(exp)
    return {"missing": [d for d in exp if d not in have],
            "extra": [d for d in dates if d not in exps]}


# ---------------------------------------------------------------------------------------
# Loading and row guards
# ---------------------------------------------------------------------------------------

def _num(x: str | None) -> float | None:
    x = (x or "").strip()
    if x in ("", ".", "NaN", "nan", "null", "None"):
        return None
    v = float(x)
    return v if math.isfinite(v) else None


def incomplete_reason(row: dict) -> str | None:
    """Why a bar looks incomplete or synthesized, or None if it looks like a real close."""
    lo, hi, c = row.get("low"), row.get("high"), row.get("close")
    if c is None:
        return "missing close"
    if lo is None or hi is None:
        return "missing low/high (close-only bar)"
    if lo == hi == c:
        return "low==high==close (looks interpolated/synthesized)"
    if not (lo <= c <= hi):
        return "close outside low/high range"
    return None


def load_rows(path: str) -> list[dict]:
    rows: dict[str, dict] = {}
    try:
        fh = open(path, newline="")
    except OSError as e:
        raise Refuse(f"cannot read {path}: {e}")
    with fh:
        for rec in csv.DictReader(fh):
            d = rec["date"].strip()
            if d in rows:
                raise Refuse(f"{path}: duplicate date {d}")
            rows[d] = {"date": d, "low": _num(rec.get("low")), "high": _num(rec.get("high")),
                       "close": _num(rec.get("close"))}
    return [rows[d] for d in sorted(rows)]


def apply_intraday(sym: str, rows: list[dict], now_ct: dt.datetime) -> tuple[list[dict], list]:
    """Spec incomplete_row_rule: exclude a current-day row before the America/Chicago close;
    refuse any row dated after the current America/Chicago date."""
    today = now_ct.date().isoformat()
    fut = [r["date"] for r in rows if r["date"] > today]
    if fut:
        raise Refuse(f"{sym} has row(s) dated after the America/Chicago date {today}: "
                     f"{', '.join(fut)}")
    if rows and rows[-1]["date"] == today and now_ct.hour < CLOSE_HOUR_CT:
        return rows[:-1], [{"sym": sym, "date": today,
                            "why": f"current-day row before {CLOSE_HOUR_CT}:00 CT close "
                                   f"(clock {now_ct:%Y-%m-%d %H:%M} CT)"}]
    return rows, []


def guard_final(sym: str, rows: list[dict], drop: bool) -> tuple[list[dict], list[dict]]:
    """Incomplete-final-row rule. With drop=True, drop and RE-CHECK the new final row until
    it is clean; refuse if more than MAX_DROP_FINAL rows would go or nothing is left."""
    issues: list[dict] = []
    while True:
        if not rows:
            raise Refuse(f"{sym}: no complete rows left after dropping "
                         f"{len(issues)} incomplete final row(s)")
        why = incomplete_reason(rows[-1])
        if why is None:
            return rows, issues
        if not drop:
            raise Refuse(f"{sym} final row {rows[-1]['date']} is incomplete ({why}). Refusing a "
                         "close-based report; fix the cache or rerun with "
                         "--drop-incomplete-final to exclude and flag it.")
        if len(issues) >= MAX_DROP_FINAL:
            raise Refuse(f"{sym}: more than {MAX_DROP_FINAL} consecutive incomplete final rows "
                         f"(latest {rows[-1]['date']}: {why}); refusing to keep dropping")
        issues.append({"sym": sym, "date": rows[-1]["date"], "why": why})
        rows = rows[:-1]


def interior_flags(sym: str, rows: list[dict]) -> list[dict]:
    return [{"sym": sym, "date": r["date"], "why": w} for r in rows[:-1]
            if (w := incomplete_reason(r)) is not None]


def load_fred(path: str | None, col: str | None = None) -> dict[str, float] | None:
    """FRED fredgraph CSV. col=None uses the second column; else the named column."""
    if not path:
        return None
    out: dict[str, float] = {}
    try:
        fh = open(path, newline="")
    except OSError as e:
        raise Refuse(f"cannot read {path}: {e}")
    with fh:
        rd = csv.reader(fh)
        hdr = next(rd)
        j = 1 if col is None else (hdr.index(col) if col in hdr else None)
        if j is None:
            return {}
        for rec in rd:
            if len(rec) > j and (v := _num(rec[j])) is not None and v > 0:
                out[rec[0].strip()] = v
    return out


# ---------------------------------------------------------------------------------------
# ETF fixed-band engine
# ---------------------------------------------------------------------------------------

def _state(date, price, trend, raw, smooth, u, dl, width):
    lv = {r: math.exp(trend + dl + r * width) for r in R_LEVELS}
    return {"date": date, "spot": price, "trend": trend, "u": u, "risk_raw": raw,
            "risk_smooth": smooth, "levels": lv,
            "vs": {r: price / lv[r] - 1.0 for r in R_LEVELS}}


def _units(st: dict, a: float) -> None:
    """Dividend-adjusted state: the engine levels are in ADJUSTED units (cumulative log factor a
    since the seed, C = exp(a)). Keep them as levels_adj / spot_adj and express levels in nominal
    terms (the raw-price equivalent, level / C); vs is unit-free and unchanged."""
    k = math.exp(-a)
    st["levels_adj"] = st["levels"]
    st["spot_adj"] = st["spot"] * math.exp(a)
    st["cum_log"] = a
    st["levels"] = {r: v * k for r, v in st["levels"].items()}
    st["vs"] = {r: st["spot"] / st["levels"][r] - 1.0 for r in R_LEVELS}


def run_engine(sym: str, series: list[tuple[str, float]], seed: str = "clean",
               log_adj=None) -> list[dict]:
    """Per-session states starting with the seed row.

    seed='clean'    : 2025-12-26 fixture seed (canonical).
    seed='reanchor' : 2026-08-14 published p@r0.5/risk_smooth (lineage sensitivity).
    log_adj(date, n): optional additive log adjustment to each post-seed close (dividends): the
                      actual dividends (official since 2026-12-12) or the legacy assumed ones.
                      States then also carry levels_adj, spot_adj and cum_log; levels are the
                      raw-price equivalents (see _units).
    """
    fx = FIXTURES[sym]
    dl, dh = fx["dev_low"], fx["dev_high"]
    width = dh - dl
    closes = dict(series)
    if seed == "clean":
        sd, mid, smooth = SEED_DATE, fx["price_at_r0_5"], fx["risk_smooth"]
    elif seed == "reanchor":
        sd, mid, smooth = REANCHOR_DATE, REFERENCE_0814[sym]["r0.5"], \
            REFERENCE_0814[sym]["risk_smooth"]
    else:
        raise ValueError(seed)
    if sd not in closes:
        raise Refuse(f"{sym}: cache lacks seed date {sd}")
    trend = math.log(mid) - dl - 0.5 * width
    if log_adj is not None:
        trend += log_adj(sd, 0)
    a_t, a_s = alpha(H_TREND), alpha(H_SMOOTH)
    p0 = closes[sd]
    lp0 = math.log(p0) + (log_adj(sd, 0) if log_adj else 0.0)
    u0 = (lp0 - trend - dl) / width
    raw0 = fx["risk_raw"] if seed == "clean" else min(1.0, max(0.0, u0))
    hist = [_state(sd, p0, trend, raw0, smooth, u0, dl, width)]
    if log_adj is not None:
        _units(hist[0], log_adj(sd, 0))
    n = 0
    for d, p in series:
        if d <= sd:
            continue
        n += 1
        a = log_adj(d, n) if log_adj else 0.0
        lp = math.log(p) + a
        trend = a_t * lp + (1.0 - a_t) * trend
        u = (lp - trend - dl) / width
        raw = min(1.0, max(0.0, u))
        smooth = a_s * raw + (1.0 - a_s) * smooth
        st = _state(d, p, trend, raw, smooth, u, dl, width)
        if log_adj is not None:  # express levels in nominal (unadjusted) price terms
            _units(st, a)
        hist.append(st)
    for i, s in enumerate(hist):
        s["delta_4w"] = (s["risk_smooth"] - hist[i - DELTA_SESSIONS]["risk_smooth"]
                         if i >= DELTA_SESSIONS else None)
    return hist


def at(hist: list[dict], date: str) -> dict:
    for s in hist:
        if s["date"] == date:
            return s
    raise Refuse(f"{date} is not a cached session")


def composite(states: dict[str, dict]) -> float:
    return sum(WEIGHTS[k] * states[k]["risk_smooth"] for k in WEIGHTS)


def score(comp: float) -> int:
    return int(math.floor(100.0 * comp + 0.5))


# ---------------------------------------------------------------------------------------
# Full-sample engine (spec formulas verbatim): VIX full history, SPX/NDX modern window
# ---------------------------------------------------------------------------------------

def quantile_linear(xs: list[float], p: float) -> float:
    s = sorted(xs)
    k = (len(s) - 1) * p
    f = math.floor(k)
    c = min(f + 1, len(s) - 1)
    return s[f] + (s[c] - s[f]) * (k - f)


def full_engine(series: list[tuple[str, float]], asof: str, start: str | None = None) -> dict:
    """Spec Risk Engine on the full as-of sample: EMA(logP, 504 obs, adjust=False, init x0),
    dev quantiles 5/95 (linear) over every as-of observation, risk_raw clamp, EMA(raw, 28 obs).
    Returns the state at the last observation <= asof."""
    ser = [(d, v) for d, v in series if d <= asof and (start is None or d >= start)]
    if len(ser) <= DELTA_SESSIONS:
        raise Refuse(f"full-sample engine: only {len(ser)} observations <= {asof}")
    a_t, a_s = alpha(H_TREND), alpha(H_SMOOTH)
    tr, trs, devs = None, [], []
    for _, v in ser:
        lp = math.log(v)
        tr = lp if tr is None else a_t * lp + (1 - a_t) * tr
        trs.append(tr)
        devs.append(lp - tr)
    lo, hi = quantile_linear(devs, 0.05), quantile_linear(devs, 0.95)
    w = hi - lo
    sm, sms, raw = None, [], 0.0
    for (_, v), t in zip(ser, trs):
        u = (math.log(v) - t - lo) / w
        raw = min(1.0, max(0.0, u))
        sm = raw if sm is None else a_s * raw + (1 - a_s) * sm
        sms.append(sm)
    d, p = ser[-1]
    lv = {r: math.exp(trs[-1] + lo + r * w) for r in R_LEVELS}
    return {"date": d, "spot": p, "risk_raw": raw, "risk_smooth": sms[-1],
            "delta_4w": sms[-1] - sms[-1 - DELTA_SESSIONS], "levels": lv,
            "vs": {r: p / lv[r] - 1.0 for r in R_LEVELS}, "dev_low": lo, "dev_high": hi,
            "n": len(ser), "first": ser[0][0]}


def vix_row(fred: dict[str, float] | None, asof: str) -> dict:
    if not fred:
        return {"available": False, "reason": "FRED VIXCLS not supplied (--fred-vix)"}
    first = min(fred)
    if first > VIX_FULL_START_BY:
        return {"available": False,
                "reason": f"FRED VIXCLS file starts {first}; spec VIX_FULL_HISTORY needs 1990 "
                          "onward, so a full-history recomputation is not possible"}
    ser = sorted(fred.items())
    cur = full_engine(ser, asof)
    prior = full_engine(ser, VALIDATION_DATE) if VALIDATION_DATE in fred else None
    ref = full_engine(ser, REANCHOR_DATE) if REANCHOR_DATE in fred else None
    return {"available": True, "st": cur, "prior": prior, "ref": ref,
            "val": vix_validate(ref) if ref else None,
            "method": f"Full-history recomputation, FRED VIXCLS {first}..{cur['date']} "
                      f"({cur['n']} obs): 504-obs EMA, full-sample linear 5/95 quantiles, "
                      "28-obs smoothing; context only, 0% weight"}


def vix_validate(st: dict) -> dict:
    rows, ok = [], True
    for k, pub in VIX_REF_0814.items():
        if k == "spot":
            comp, diff, lim = st["spot"], st["spot"] - pub, VIX_TOL["spot_abs"]
            txt = f"{diff:+.4f}"
        elif k.startswith("r0."):
            comp = st["levels"][float(k[1:])]
            diff, lim = comp / pub - 1.0, VIX_TOL["price_rel"]
            txt = f"{100 * diff:+.3f}%"
        else:
            comp, lim = st[k], VIX_TOL["risk"]
            diff = comp - pub
            txt = f"{diff:+.4f}"
        good = abs(diff) <= lim
        ok &= good
        rows.append({"field": f"VIX_{k}", "published": pub, "computed": comp, "diff": txt,
                     "tol": lim, "ok": good})
    return {"ok": ok, "rows": rows}


def modern_row(sym: str, fred_col: dict[str, float] | None, rh_first: str, asof: str,
               col: str) -> dict:
    start = MODERN_START[sym]
    win = win_name = f"{sym}_MODERN_1999"
    if fred_col is None:
        return {"available": False,
                "reason": f"{win} needs daily {sym} closes from {start}; --fred-idx (FRED "
                          f"{col}) not supplied, Robinhood {sym} cache starts {rh_first}, Stooq "
                          "history not cached (no network); not derived or invented"}
    if not fred_col:
        return {"available": False,
                "reason": f"{win} needs daily {sym} closes from {start}; --fred-idx has no "
                          f"{col} data; Robinhood {sym} cache starts {rh_first}; Stooq history "
                          "not cached (no network); not derived or invented"}
    first = min(fred_col)
    n = len(fred_col)
    if first > start:
        return {"available": False,
                "reason": f"{win} needs daily {sym} closes from {start}; supplied FRED {col} "
                          f"starts {first} ({n} obs), Robinhood {sym} cache starts {rh_first}, "
                          "Stooq history not cached (no network); not derived or invented"}
    win = {d: v for d, v in fred_col.items() if start <= d <= asof}
    gaps = calendar_gaps(sorted(win))
    # Spec: one observation per trading session. FRED carries stale values on some NYSE
    # holidays (e.g. NASDAQ100 2001-01-01, 2019-04-19); those non-session rows are excluded.
    ser = sorted((d, v) for d, v in win.items() if d not in set(gaps["extra"]))
    st = full_engine(ser, asof, start)
    return {"available": True, "st": st, "gaps": gaps,
            "method": f"{win_name}: full recomputation on FRED {col} {start}..{st['date']} "
                      f"({st['n']} session obs), price index (no dividends), fresh full-sample "
                      "bands; window-aligned to the ETF era for comparison only, NOT the "
                      "fixed-band ETF calibration; 0% weight"}


# ---------------------------------------------------------------------------------------
# Dividends: actual (official since 2026-12-12) and assumed (legacy sensitivity)
# ---------------------------------------------------------------------------------------

def _div_discrete(sym: str, series: list[tuple[str, float]], asof: str,
                  events: list[tuple[str, float]] | None = None):
    """Forward total-return adjustment from discrete ex-dates (seed < ex <= asof):
    adj(d) = sum over ex <= d of -ln(1 - amount / close of the cached session before ex).
    events=None uses the assumed DIV_EVENTS (legacy sensitivity); otherwise the dividends
    actually paid (official convention, see actual_div_adjust)."""
    dates = [d for d, _ in series]
    closes = dict(series)
    cum: list[tuple[str, float]] = []
    for ex, amt in (DIV_EVENTS[sym] if events is None else events):
        if SEED_DATE < ex <= asof:
            prev = max(d for d in dates if d < ex)
            cum.append((ex, -math.log(1.0 - amt / closes[prev])))

    def adj(d: str, n: int) -> float:
        return sum(v for ex, v in cum if d >= ex)
    return adj


def _is_iso(s: str) -> bool:
    try:
        return dt.date.fromisoformat(s).isoformat() == s
    except ValueError:
        return False


def load_dividends(path: str, through: str) -> dict:
    """Read and validate a tools/dividends.py CSV (symbol,ex_date,amount,prev_close,factor,source).
    Every row is checked; only SPY/QQQ/IWM rows are used here. `through` is the last session the
    file covers (the last row of the split/all bars it was built from)."""
    if not _is_iso(through or ""):
        raise Refuse(f"--dividends-through must be a YYYY-MM-DD date, got {through!r}")
    try:
        with open(path, "rb") as fh:
            blob = fh.read()
    except OSError as e:
        raise Refuse(f"cannot read {path}: {e}")
    try:
        text = blob.decode("utf-8")
    except UnicodeDecodeError:
        raise Refuse(f"{path}: not UTF-8 text")
    rd = csv.DictReader(io.StringIO(text, newline=""))
    missing = [c for c in DIV_COLUMNS if c not in (rd.fieldnames or [])]
    if missing:
        raise Refuse(f"{path}: missing column(s) {', '.join(missing)}; expected the tools/dividends.py "
                     f"format {','.join(DIV_COLUMNS)}")
    rows: dict[str, list[dict]] = {s: [] for s in ETFS}
    other: dict[str, int] = {}
    seen: set[tuple[str, str]] = set()
    for i, rec in enumerate(rd, start=2):
        sym, ex = (rec.get("symbol") or "").strip(), (rec.get("ex_date") or "").strip()
        where = f"{path} line {i} ({sym or '?'} {ex or '?'})"
        if not sym or not _is_iso(ex):
            raise Refuse(f"{where}: needs a symbol and a YYYY-MM-DD ex_date")
        if (sym, ex) in seen:
            raise Refuse(f"{where}: duplicate symbol/ex_date row")
        seen.add((sym, ex))
        try:
            amt, pc, f = (float(rec.get(k) or "") for k in ("amount", "prev_close", "factor"))
        except ValueError:
            raise Refuse(f"{where}: amount, prev_close and factor must be numbers")
        if not (all(math.isfinite(x) for x in (amt, pc, f)) and 0.0 < amt < pc and 0.0 < f < 1.0):
            raise Refuse(f"{where}: needs 0 < amount < prev_close and 0 < factor < 1")
        if abs(f - (1.0 - amt / pc)) > DIV_FACTOR_TOL:
            raise Refuse(f"{where}: factor {f:.12f} != 1 - amount/prev_close {1.0 - amt / pc:.12f}")
        src = (rec.get("source") or "").strip()
        if not src:
            raise Refuse(f"{where}: empty source; every dividend needs its provenance")
        if ex > through:
            raise Refuse(f"{where}: ex_date after --dividends-through {through}, so the stated "
                         "coverage is wrong; use the last session of the bars the file was built from")
        if sym in rows:
            rows[sym].append({"ex": ex, "amount": amt, "prev_close": pc, "factor": f,
                              "source": src})
        else:
            other[sym] = other.get(sym, 0) + 1
    for s in ETFS:
        rows[s].sort(key=lambda r: r["ex"])
        if not any(r["ex"] <= SEED_DATE for r in rows[s]):
            raise Refuse(f"{path}: no {s} ex-date on or before the {SEED_DATE} seed, so the file does "
                         "not show coverage from before the seed and a post-seed dividend could be "
                         "missing; rebuild it with tools/dividends.py from bars that start before "
                         f"{SEED_DATE} (the price caches start 2025-09-02)")
    return {"path": path, "sha256": hashlib.sha256(blob).hexdigest(), "through": through,
            "rows": rows, "other": other}


def actual_div_adjust(sym: str, series: list[tuple[str, float]], divs: dict, asof: str):
    """The official adjustment for sym: the file's ex-dates with seed < ex <= asof, each checked
    against the cache (ex-date is a cached session; prev_close equals the cached close of the
    session before it, to the cent), applied with the existing _div_discrete arithmetic.
    Returns (log_adj, used)."""
    dates = [d for d, _ in series]
    closes = dict(series)
    pos = {d: i for i, d in enumerate(dates)}
    used = []
    for r in divs["rows"][sym]:
        ex = r["ex"]
        if not (SEED_DATE < ex <= asof):
            continue
        if pos.get(ex, 0) == 0:
            raise Refuse(f"{sym} ex-dividend date {ex} from the dividends file is not a cached session "
                         "with a prior cached session; refusing to adjust around it")
        prev = dates[pos[ex] - 1]
        if abs(r["prev_close"] - closes[prev]) > DIV_PREV_CLOSE_TOL:
            raise Refuse(f"{sym} {ex}: dividends-file prev_close {r['prev_close']:.2f} != cached "
                         f"{prev} close {closes[prev]:.2f}; the file and the price cache disagree "
                         "(different fetch or misdated ex-date)")
        used.append({**r, "prev": prev})
    return _div_discrete(sym, series, asof, [(u["ex"], u["amount"]) for u in used]), used


def adjusted_engines(b: dict, asof: str) -> dict:
    """Official engines (clean fixture seed) on the actual-dividend-adjusted closes, as-of asof."""
    dv = b["divs"]
    if asof > dv["through"]:
        raise Refuse(f"as-of {asof} is after --dividends-through {dv['through']}: an ex-dividend date "
                     "after the file's coverage could be missing; rebuild the dividends file with "
                     "tools/dividends.py through the as-of")
    eng, used, fn = {}, {}, {}
    for s in ETFS:
        fn[s], used[s] = actual_div_adjust(s, b["data"][s], dv, asof)
        eng[s] = run_engine(s, b["data"][s], "clean", fn[s])
    cum = {s: fn[s](asof, 0) for s in ETFS}
    return {"eng": eng, "used": used, "fn": fn, "cum_log": cum,
            "factor": {s: math.exp(cum[s]) for s in ETFS}, "file": dv}


def _confirmed(u: dict) -> bool:
    """tools/dividends.py marks an issuer-confirmed amount with a '<issuer>:confirmed' item."""
    return any(x.strip().endswith(":confirmed") for x in u["source"].split(";"))


def div_provenance(adj: dict) -> str:
    """e.g. 'SPY issuer-confirmed; QQQ, IWM single-source' over the events used."""
    conf = [s for s in ETFS if adj["used"][s] and all(_confirmed(u) for u in adj["used"][s])]
    rest = [s for s in ETFS if s not in conf and adj["used"][s]]
    parts = ([f"{', '.join(conf)} issuer-confirmed"] if conf else []) + \
        ([f"{', '.join(rest)} single-source"] if rest else [])
    return "; ".join(parts) or "no ex-date after the seed"


def _events_txt(adj: dict, s: str) -> str:
    u = adj["used"][s]
    return (", ".join(f"{x['ex']} {x['amount']:.6f}" for x in u) if u else "none") + \
        f" (C {adj['factor'][s]:.6f})"


def _div_accrual(sym: str):
    y = DIV_YIELD[sym]
    return lambda d, n: y * n / 252.0


def dividend_sensitivity(data: dict, asof: str, base: dict) -> dict:
    out = {}
    for name, mk in (("discrete", lambda s: _div_discrete(s, data[s], asof)),
                     ("accrual", lambda s: _div_accrual(s))):
        st = {s: at(run_engine(s, data[s], "clean", mk(s)), asof) for s in ETFS}
        c = composite(st)
        out[name] = {"composite": c, "score": score(c),
                     "r09": {s: st[s]["levels"][0.9] / base[s]["levels"][0.9] - 1.0
                             for s in ETFS}}
    comps = [v["composite"] for v in out.values()]
    spy = [v["r09"]["SPY"] for v in out.values()]
    qqq = [v["r09"]["QQQ"] for v in out.values()]
    return {"variants": out, "comp_lo": min(comps), "comp_hi": max(comps),
            "scores": sorted({v["score"] for v in out.values()}),
            "spy_r09_lo": min(spy), "spy_r09_hi": max(spy),
            "qqq_r09_lo": min(qqq), "qqq_r09_hi": max(qqq),
            "max_shift": max(abs(c - composite(base)) for c in comps)}


def _rng(lo: float, hi: float) -> str:
    """Signed % range ordered smaller-magnitude first, e.g. -0.67%..-0.86%."""
    a, b = sorted((lo, hi), key=abs)
    return f"{100 * a:+.2f}%..{100 * b:+.2f}%"


# ---------------------------------------------------------------------------------------
# Cross-checks: VIX bars, index closes, ETF/index ratio continuity, term structure, staleness
# ---------------------------------------------------------------------------------------

def vix_crosscheck(rh: list[tuple[str, float]], fred: dict[str, float] | None,
                   asof: str, sessions: list[str]) -> dict:
    """Compare Robinhood VIX bars with FRED VIXCLS. A bar whose value equals FRED's NEXT
    date's close (and not its own date's) is misdated. 'missing' counts only equity sessions."""
    if fred is None:
        return {"available": False}
    rhd = dict(rh)
    fd = sorted(d for d in fred if rhd and min(rhd) <= d <= asof)
    agree, misdated, mismatched = 0, [], []
    for d, v in rh:
        if d > asof or d not in fred:
            continue
        if abs(v - fred[d]) < 0.005:
            agree += 1
            continue
        nxt = [x for x in fd if x > d]
        if nxt and abs(v - fred[nxt[0]]) < 0.005:
            misdated.append((d, v, nxt[0], fred[d]))
        else:
            mismatched.append((d, v, fred[d]))
    eq = set(sessions)
    missing = [d for d in fd if d not in rhd and d in eq]
    return {"available": True, "agree": agree, "misdated": misdated,
            "mismatched": mismatched, "missing": missing}


def index_crosscheck(rh: list[tuple[str, float]], fred_col: dict[str, float] | None,
                     asof: str) -> dict:
    if not fred_col:
        return {"available": False}
    common = [(d, v) for d, v in rh if d <= asof and d in fred_col]
    bad = [(d, v, fred_col[d]) for d, v in common if abs(v / fred_col[d] - 1) > 1e-5]
    return {"available": bool(common), "n": len(common), "bad": bad,
            "first": common[0][0] if common else None, "last": common[-1][0] if common else None}


def ratio_continuity(data: dict, asof: str, start: str = VALIDATION_DATE,
                     adj: dict | None = None) -> dict:
    """Post-start ETF/index ratio continuity: |ratio_t/ratio_prev - 1| <= RATIO_JUMP_TOL on every
    session, and <= EXDIV_JUMP_TOL on the (assumed) ex-dividend dates, which are reported. A session
    with no index bar is listed as unchecked and the next session is compared across the gap, so a
    break cannot hide behind a missing bar.
    adj (official actual-dividend mode): the ETF closes are the adjusted closes P x C(t), the
    ex-dividend drop disappears, no session is exempt (every one is held to RATIO_JUMP_TOL), and
    the actual ex-dates are reported with their adjusted and raw-close changes (exdiv_adj)."""
    out = {}
    for etf, ix in (("SPY", "SPX"), ("QQQ", "NDX")):
        e, i = dict(data[etf]), dict(data[ix])
        exd = {ex for ex, _ in DIV_EVENTS[etf]}
        raw, actual, exdiv, prev_raw = e, set(), [], None
        if adj is not None:
            f = adj["fn"][etf]
            e = {d: c * math.exp(f(d, 0)) for d, c in raw.items()}
            exd, actual = set(), {u["ex"] for u in adj["used"][etf]}
        jumps, exempt, unchecked, mx, prev, n = [], [], [], 0.0, None, 0
        for d in [d for d, _ in data[etf] if start <= d <= asof]:
            if d not in i:
                unchecked.append(d)
                continue
            r = e[d] / i[d]
            if prev is not None:
                ch = r / prev - 1.0
                n += 1
                if d in exd:
                    exempt.append((d, ch))
                    if abs(ch) > EXDIV_JUMP_TOL:
                        jumps.append((d, ch))
                else:
                    mx = max(mx, abs(ch))
                    if abs(ch) > RATIO_JUMP_TOL:
                        jumps.append((d, ch))
                if d in actual:
                    exdiv.append((d, ch, (raw[d] / i[d]) / prev_raw - 1.0))
            prev = r
            prev_raw = raw[d] / i[d]
        out[etf] = {"index": ix, "n": n, "max": mx, "jumps": jumps, "exempt": exempt,
                    "unchecked": unchecked, "exdiv_adj": exdiv}
    out["ok"] = all(not out[k]["jumps"] and not out[k]["unchecked"] for k in ("SPY", "QQQ"))
    out["adjusted"] = adj is not None
    return out


def term_structure(vix: dict[str, float] | None, vix3m: dict[str, float] | None,
                   asof: str) -> dict:
    if not vix or not vix3m:
        return {"available": False, "reason": "FRED VIXCLS/VXVCLS not supplied"}
    common = [d for d in vix if d in vix3m and d <= asof]
    if not common:
        return {"available": False, "reason": "no common VIXCLS/VXVCLS date <= as-of"}
    d = max(common)
    prior = VALIDATION_DATE if VALIDATION_DATE in vix and VALIDATION_DATE in vix3m else None
    return {"available": True, "date": d, "vix": vix[d], "vix3m": vix3m[d],
            "ratio": vix[d] / vix3m[d],
            "prior_ratio": vix[prior] / vix3m[prior] if prior else None}


def chicago_now() -> dt.datetime:
    try:
        from zoneinfo import ZoneInfo
        return dt.datetime.now(ZoneInfo("America/Chicago")).replace(tzinfo=None)
    except Exception:  # tzdata missing: fixed CDT offset approximation
        return dt.datetime.now(dt.timezone.utc).replace(tzinfo=None) - dt.timedelta(hours=5)


def missing_sessions(asof: str, now_ct: dt.datetime) -> list[str]:
    """Completed sessions after asof up to the last completed close (America/Chicago)."""
    last = now_ct.date()
    if not (is_session(last) and now_ct.hour >= CLOSE_HOUR_CT):
        last -= dt.timedelta(days=1)
        while not is_session(last):
            last -= dt.timedelta(days=1)
    d, out = dt.date.fromisoformat(asof) + dt.timedelta(days=1), []
    while d <= last:
        if is_session(d):
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


# ---------------------------------------------------------------------------------------
# Build and validation
# ---------------------------------------------------------------------------------------

def build(cache: str, drop_incomplete: bool = False, fred_vix: str | None = None,
          fred_vix3m: str | None = None, now_ct: dt.datetime | None = None,
          allow_gaps: bool = False, fred_idx: str | None = None,
          dividends: str | None = None, dividends_through: str | None = None) -> dict:
    """dividends/dividends_through: the official actual-dividend convention (approved
    2026-12-12); without them the legacy raw-close mode runs."""
    if bool(dividends) != bool(dividends_through):
        raise Refuse("--dividends and --dividends-through go together: give the tools/dividends.py "
                     "CSV and the last session of the bars it was built from")
    divs = load_dividends(dividends, dividends_through) if dividends else None
    now_ct = now_ct or chicago_now()
    data, issues, flags, intraday, gaps = {}, [], [], [], {}
    for s in SERIES:
        rows = load_rows(os.path.join(cache, f"{s}.csv"))
        rows, intr = apply_intraday(s, rows, now_ct)
        intraday += intr
        rows, iss = guard_final(s, rows, drop_incomplete)
        issues += iss
        for r in rows:
            if r["close"] is None or r["close"] <= 0:
                raise Refuse(f"{s}: missing/non-positive close on row {r['date']}")
        flags += interior_flags(s, rows)
        data[s] = [(r["date"], r["close"]) for r in rows]
        gaps[s] = calendar_gaps([d for d, _ in data[s]])
    etf_gaps = {s: gaps[s] for s in ETFS if gaps[s]["missing"] or gaps[s]["extra"]}
    if etf_gaps and not allow_gaps:
        raise Refuse("interior session gap(s) vs the NYSE calendar: " + "; ".join(
            f"{s} missing {len(g['missing'])} ({', '.join(g['missing'][:5])}"
            f"{', ...' if len(g['missing']) > 5 else ''})"
            + (f", non-session rows {', '.join(g['extra'])}" if g["extra"] else "")
            for s, g in etf_gaps.items())
            + ". An EMA must not skip sessions; supply the complete bridge or rerun with "
              "--allow-session-gaps to proceed with disclosure and a confidence deduction.")
    dates = {s: [d for d, _ in data[s]] for s in ETFS}
    if not (dates["SPY"] == dates["QQQ"] == dates["IWM"]):
        raise Refuse("SPY/QQQ/IWM date sets differ")
    eng = {s: run_engine(s, data[s]) for s in ETFS}
    fi = {"path": fred_idx}
    if fred_idx:
        fi["SPX"] = load_fred(fred_idx, "SP500")
        fi["NDX"] = load_fred(fred_idx, "NASDAQ100")
    return {"data": data, "eng": eng, "asof": dates["SPY"][-1], "issues": issues,
            "flags": flags, "intraday": intraday, "gaps": gaps, "etf_gaps": etf_gaps,
            "allow_gaps": allow_gaps, "now_ct": now_ct, "fred_idx": fi,
            "fred_vix": load_fred(fred_vix), "fred_vix3m": load_fred(fred_vix3m), "divs": divs}


def compare(st: dict, ref: dict, tol: dict) -> tuple[list[dict], bool]:
    """Field-by-field comparison of engine states with a published reference."""
    rows, ok = [], True
    for sym in ETFS:
        for k, pub in ref[sym].items():
            s = st[sym]
            if k in ("risk_raw", "risk_smooth", "delta_4w"):
                comp, diff = s[k], s[k] - pub
                lim = tol.get(k, tol.get("risk"))
                dtxt, ctxt = f"{diff:+.4f}", f"{comp:.4f}"
            else:
                comp = s["spot"] if k == "spot" else s["levels"][float(k[1:])]
                diff = comp / pub - 1.0
                lim = tol.get("spot_rel", tol["price_rel"]) if k == "spot" else tol["price_rel"]
                dtxt, ctxt = f"{100 * diff:+.3f}%", f"{comp:.2f}"
            good = abs(diff) <= lim
            rows.append({"field": f"{sym}_{k}", "published": str(pub), "computed": ctxt,
                         "diff": dtxt, "within_tol": good, "tol": lim, "d": diff,
                         "sym": sym, "key": k})
            ok &= good
    c = composite(st)
    good = abs(c - ref["composite"]) <= tol["composite"]
    rows.append({"field": "ETF_composite", "published": str(ref["composite"]),
                 "computed": f"{c:.6f}", "diff": f"{c - ref['composite']:+.6f}",
                 "within_tol": good, "tol": tol["composite"], "d": c - ref["composite"],
                 "sym": None, "key": "composite"})
    ok &= good
    if "score" in ref:
        sc = score(c)
        good = abs(sc - ref["score"]) <= tol["score"]
        rows.append({"field": "SCORE_0_100", "published": str(ref["score"]),
                     "computed": str(sc), "diff": f"{sc - ref['score']:+d}",
                     "within_tol": good, "tol": tol["score"], "d": sc - ref["score"],
                     "sym": None, "key": "score"})
        ok &= good
    return rows, ok


def gap_rows(rows: list[dict]) -> tuple[list[dict], bool]:
    """Check clean-seed diffs against DOCUMENTED_GAP (centre +- band)."""
    out, ok = [], True
    for r in rows:
        k = r["key"]
        if k == "composite":
            c, h = DOCUMENTED_GAP["composite"]
        elif k in ("risk_raw", "risk_smooth"):
            c, h = DOCUMENTED_GAP[k][r["sym"]]
        elif k.startswith("r0."):
            c, h = DOCUMENTED_GAP["price"][r["sym"]]
        else:
            continue
        good = abs(r["d"] - c) <= h
        out.append({**r, "centre": c, "band": h, "within_gap": good})
        ok &= good
    return out, ok


def validation(b: dict) -> dict:
    clean = {s: at(b["eng"][s], VALIDATION_DATE) for s in ETFS}
    re = {s: at(run_engine(s, b["data"][s], "reanchor"), VALIDATION_DATE) for s in ETFS}
    ref_sq = {k: VALIDATION_0917[k] for k in ("SPY", "QQQ", "composite", "score")}
    ref_sq["IWM"] = {}
    lin_rows, lin_tol_ok = compare(clean, VALIDATION_0917, LINEAGE_TOL)
    g_rows, g_ok = gap_rows(lin_rows)
    strict_tol = {"risk": STRICT_TOL["risk"], "price_rel": STRICT_TOL["price_rel"],
                  "spot_rel": LINEAGE_TOL["spot_rel"], "composite": STRICT_TOL["risk"],
                  "score": 0}
    strict_rows, strict_ok = compare(clean, VALIDATION_0917, strict_tol)
    re_rows, re_ok = compare(re, ref_sq, {**REANCHOR_TOL, "spot_rel": LINEAGE_TOL["spot_rel"]})
    gaps = [r for r in strict_rows if not r["within_tol"]]
    failed = ([f"{r['field']} {r['diff']} (tol {r['tol']})" for r in lin_rows
               if not r["within_tol"]]
              + [f"{r['field']} gap {r['diff']} outside documented {r['centre']:+.4f}+-"
                 f"{r['band']:.4f}" for r in g_rows if not r["within_gap"]]
              + [f"re-anchored {r['field']} {r['diff']}" for r in re_rows
                 if not r["within_tol"]])
    lin_ok = lin_tol_ok and g_ok
    return {"clean": clean, "reanchor": re, "lin_rows": lin_rows, "lin_ok": lin_ok,
            "gap_rows": g_rows, "strict_ok": strict_ok, "strict_gaps": gaps,
            "unexpected_strict": [r["field"] for r in gaps
                                  if r["field"] not in KNOWN_STRICT_GAP_FIELDS],
            "re_rows": re_rows, "re_ok": re_ok, "ok": lin_ok and re_ok, "failed": failed,
            "c_clean": composite(clean), "c_re": composite(re)}


# ---------------------------------------------------------------------------------------
# Confidence (computed from run state; data quality and signal clarity, not prediction)
# ---------------------------------------------------------------------------------------

def confidence(rs: dict) -> tuple[int, list[tuple[int, str]]]:
    d: list[tuple[int, str]] = []
    # Structural to this engine: the uploaded full ETF histories are not an input.
    d.append((6, f"ETF dev bands fixed at {SEED_DATE} uploaded-history calibration, not "
                 "recomputed (uploaded histories not supplied)"))
    ad = rs.get("adj")
    if ad is None:  # legacy raw-close mode; the official convention removes this deduction
        dv = rs["div"]
        adj = min(8, 2 + math.ceil(1000 * dv["max_shift"] - 1e-9))
        d.append((adj, f"raw (non-dividend-adjusted) closes on an adjusted base: composite "
                       f"{dv['comp_lo']:.4f}-{dv['comp_hi']:.4f} if adjusted (assumed dividends), "
                       f"SPY r0.9 {_rng(dv['spy_r09_lo'], dv['spy_r09_hi'])}"))
    ix, rc = rs["idxx"], rs["ratio"]
    idx_ok = all(ix[s]["available"] and not ix[s]["bad"] for s in ("SPX", "NDX"))
    if idx_ok and rc["ok"]:
        if ad is None:
            d.append((1, "ETF closes single-provider (Robinhood, no independent ETF close source); "
                         "SPX/NDX closes agree with FRED and post-"
                         f"{VALIDATION_DATE} SPY/SPX, QQQ/NDX ratios are continuous"))
        else:
            d.append((1, "ETF closes and dividend amounts single-provider (Robinhood closes, no "
                         "independent ETF close source; dividends from its split vs split+dividend "
                         f"bars via tools/dividends.py, {div_provenance(ad)}); SPX/NDX closes agree "
                         f"with FRED and post-{VALIDATION_DATE} SPY/SPX, QQQ/NDX ratios on the "
                         "adjusted closes are continuous"))
    else:
        why = []
        for s in ("SPX", "NDX"):
            if not ix[s]["available"]:
                why.append(f"{s} closes not cross-checked (no FRED data)")
            elif ix[s]["bad"]:
                why.append(f"{s} {len(ix[s]['bad'])} close(s) disagree with FRED")
        if not rc["ok"]:
            why.append("ETF/index ratio continuity breaks")
        d.append((2, ("ETF/index closes single-provider (Robinhood): " if ad is None else
                      "ETF/index closes and dividend amounts single-provider (Robinhood; "
                      f"{div_provenance(ad)}): ") + "; ".join(why)))
    vx = rs["vixx"]
    if not vx["available"]:
        d.append((1, "VIX bars not cross-checked against FRED VIXCLS"))
    vr = rs["vix"]
    if not vr["available"]:
        d.append((1, f"VIX risk row N/A ({vr['reason']})"))
    elif vr["val"] is None:
        d.append((1, f"VIX full-history engine not checkable against the {REANCHOR_DATE} "
                     "published VIX state (date absent from FRED file)"))
    elif not vr["val"]["ok"]:
        d.append((2, f"VIX full-history engine does NOT reproduce the {REANCHOR_DATE} published "
                     "VIX state: " + ", ".join(r["field"] for r in vr["val"]["rows"]
                                               if not r["ok"])))
    for s in ("SPX", "NDX"):
        m = rs["modern"][s]
        if not m["available"]:
            d.append((1, f"{s}_MODERN_1999 N/A ({m['reason'].split(';')[1].strip()})"))
        elif m["gaps"]["missing"]:
            d.append((1, f"{s}_MODERN_1999 FRED history misses {len(m['gaps']['missing'])} "
                         "NYSE session(s)"))
    if not rs["ts"]["available"]:
        d.append((1, f"VIX term structure N/A ({rs['ts']['reason']})"))
    ms = rs["missing_sessions"]
    if ms:
        d.append((min(6, 2 * len(ms)), f"cache stale by {len(ms)} completed session(s): "
                                        f"{', '.join(ms)}"))
    if rs["issues"]:
        d.append((len(rs["issues"]), "incomplete final row(s) excluded: " + ", ".join(
            f"{i['sym']} {i['date']}" for i in rs["issues"])))
    eg = rs["etf_gaps"]
    if eg:
        n = len({x for g in eg.values() for x in g["missing"] + g["extra"]})
        d.append((min(20, 2 + n), f"ETF interior session gaps ALLOWED by --allow-session-gaps: "
                                  f"{n} date(s); EMA continued across missing sessions"))
    js = [c for k in ("SPY", "QQQ") for _, c in rc[k]["jumps"]]
    if js:
        mx = max(abs(c) for c in js)
        d.append((min(15, 3 * len(js) + int(100 * mx)),
                  f"{len(js)} ETF/index ratio jump(s) >{100 * RATIO_JUMP_TOL:.1f}% on non-ex-div "
                  f"sessions after {VALIDATION_DATE} (max {100 * mx:.2f}%)"))
    unc = [d_ for k in ("SPY", "QQQ") for d_ in rc[k]["unchecked"]]
    if unc:
        d.append((1, f"ratio continuity unchecked on {len(unc)} session(s) (index bar missing)"))
    if not rs["seam_ok"]:
        d.append((5, f"seam mismatch: cached {SEED_DATE} closes give u " + ", ".join(
            f"{s}={rs['seam'][s]:.6f}" for s in ETFS if round(rs['seam'][s], 6) != SEAM_U[s])
            + " vs fixture " + ", ".join(f"{s}={SEAM_U[s]}" for s in ETFS
                                        if round(rs['seam'][s], 6) != SEAM_U[s])))
    v = rs["val"]
    if not v["ok"]:
        d.append((10, f"{VALIDATION_DATE} lineage validation FAILED: "
                      + "; ".join(v["failed"][:4])
                      + (f"; +{len(v['failed']) - 4} more" if len(v["failed"]) > 4 else "")))
    elif not v["strict_ok"]:
        if v["unexpected_strict"]:
            why = "includes field(s) outside the known gap: " + ", ".join(v["unexpected_strict"])
        else:
            why = "all within the documented, pinned trend-state lineage gap"
        d.append((3, f"{VALIDATION_DATE} agent-of-record match within lineage tolerance only: "
                     f"{len(v['strict_gaps'])} field(s) outside strict tolerance ({why})"))
    return 100 - sum(x for x, _ in d), d


# ---------------------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------------------

def _f(x, nd=4):
    return "N/A" if x is None else f"{x:.{nd}f}"


def _pct(x):
    return "N/A" if x is None else f"{100 * x:+.2f}%"


def validation_banner(rs: dict) -> str | None:
    v = rs["val"]
    if v["ok"]:
        return None
    rel = (" Released with --allow-unvalidated." if rs.get("allow_unvalidated")
           else " Not releasable (exit 3).")
    return (f"WARNING: VALIDATION FAILED - {VALIDATION_DATE} lineage check failed ("
            + "; ".join(v["failed"][:3]) + (", ..." if len(v["failed"]) > 3 else "")
            + "). Do not treat this score as validated." + rel)


def continuity_banner(rs: dict) -> str | None:
    rc = rs["ratio"]
    js = [(k, d, c) for k in ("SPY", "QQQ") for d, c in rc[k]["jumps"]]
    if not js:
        return None
    return ("WARNING: ETF/INDEX RATIO CONTINUITY FAILED - " + ", ".join(
        f"{k}/{rc[k]['index']} {d} {100 * c:+.2f}%" for k, d, c in js[:4])
        + (", ..." if len(js) > 4 else "") + "; check the ETF closes before using this score.")


def packet(rs: dict) -> str:
    st, idx, asof, comp, sc = rs["st"], rs["idx"], rs["asof"], rs["comp"], rs["score"]
    A = f"({asof} close)"
    S, Q, I = st["SPY"], st["QQQ"], st["IWM"]
    conf, _ = confidence(rs)
    dv, ts = rs["div"], rs["ts"]

    def dist(x, r):
        return 100 * (x["levels"][r] / x["spot"] - 1)

    def zone(x):
        return ("in the extreme zone (above r0.9)" if x["vs"][0.9] > 0 else
                "between r0.8 and r0.9" if x["vs"][0.8] > 0 else "below r0.8")

    nearest = min(("SPY", "QQQ"), key=lambda s: st[s]["vs"][0.9])
    iwm_dir = ("small-cap extension narrowing" if (I["delta_4w"] or 0) < -0.01 else
               "small-cap extension broadening" if (I["delta_4w"] or 0) > 0.01 else
               "small-cap extension steady")
    ad = rs.get("adj")

    def eq(x, r):
        """Level text. Official convention: the raw-price equivalent, with the adjusted level."""
        return (f"{x['levels'][r]:.2f}" if ad is None else
                f"{x['levels'][r]:.2f} (raw-price equivalent of {x['levels_adj'][r]:.2f} adjusted)")

    def tp(x, r):
        """Trigger price with the move from spot (and, officially, the adjusted level)."""
        return (f"{x['levels'][r]:.2f} ({dist(x, r):+.2f}%)" if ad is None else
                f"{x['levels'][r]:.2f} ({dist(x, r):+.2f}%; raw-price equivalent of "
                f"{x['levels_adj'][r]:.2f} adjusted)")

    L = ["SUPERVISOR PACKET (COPY/PASTE)"]
    ban = validation_banner(rs)
    if ban:
        L.append(ban)
    cban = continuity_banner(rs)
    if cban:
        L.append(cban)
    L += ["MODULE: QuantRisk", f"ASOF: {asof} close", f"SCORE_0_100: {sc}",
          f"CONFIDENCE_0_100: {conf}", "TOP_3_DRIVERS:"]
    L.append(f"- SPY risk_smooth {S['risk_smooth']:.4f} (d4w {S['delta_4w']:+.4f}), risk_raw "
             f"{S['risk_raw']:.4f}; spot {S['spot']:.2f} is {100 * S['vs'][0.9]:+.2f}% vs r0.9 "
             f"{eq(S, 0.9)}, {zone(S)}; 60% of the score.")
    L.append(f"- QQQ risk_smooth {Q['risk_smooth']:.4f} (d4w {Q['delta_4w']:+.4f}), risk_raw "
             f"{Q['risk_raw']:.4f}; spot {Q['spot']:.2f} {100 * Q['vs'][0.9]:+.2f}% vs r0.9 "
             f"{eq(Q, 0.9)}, {zone(Q)}"
             + ("; nearest canonical asset to initial de-extension." if nearest == "QQQ"
                else "."))
    L.append(f"- IWM (diagnostic, 0% weight) risk_smooth {I['risk_smooth']:.4f} (d4w "
             f"{I['delta_4w']:+.4f}); spot {I['spot']:.2f} {100 * I['vs'][0.9]:+.2f}% vs r0.9 "
             f"{I['levels'][0.9]:.2f}, {100 * I['vs'][0.8]:+.2f}% vs r0.8 "
             f"{I['levels'][0.8]:.2f}"
             + ("" if ad is None else " (raw-price equivalents)") + f"; {iwm_dir}.")
    L.append("CHANGE_MY_MIND (TRIGGERS):")
    if ad is None:
        L.append(f"- Initial de-extension only (not cheap): SPY close below r0.9 {S['levels'][0.9]:.2f} "
                 f"({dist(S, 0.9):+.2f}%; assumed dividend-adjustment offset "
                 f"{_rng(dv['spy_r09_lo'], dv['spy_r09_hi'])} on that level) with SPY risk_smooth "
                 f"<0.95, and QQQ below r0.9 {Q['levels'][0.9]:.2f} ({dist(Q, 0.9):+.2f}%) with QQQ "
                 "risk_smooth <0.90.")
    else:
        L.append(f"- Initial de-extension only (not cheap): SPY close below r0.9 {tp(S, 0.9)} with "
                 f"SPY risk_smooth <0.95, and QQQ below r0.9 {tp(Q, 0.9)} with QQQ risk_smooth "
                 "<0.90.")
    L.append(f"- Toward 0.75x review: SPY near/below r0.8 {tp(S, 0.8)} "
             f"or QQQ near/below r0.8 {tp(Q, 0.8)} with that "
             f"asset's risk_raw <=0.80, risk_smooth falling, composite below 0.95; credit orderly.")
    lead = (f"composite {comp:.4f} is already >=0.95" if comp >= 0.95
            else f"composite {comp:.4f} back at/above 0.95")
    L.append(f"- Toward 0.50x or below: {lead}; escalates if SPY and QQQ both hold above r0.9 "
             f"({'' if ad is None else 'raw-price equivalents '}"
             f"{S['levels'][0.9]:.2f}/{Q['levels'][0.9]:.2f}) with flat/rising risk_smooth, or "
             f"a VIX shock coincides with credit widening (Liquidity module).")
    L.append("KEY_METRICS:")
    L.append(f"- ETF_composite_risk={comp:.4f} {A}")
    for sym, x in (("SPY", S), ("QQQ", Q), ("IWM", I)):
        if ad is None:
            L.append(f"- {sym}_spot={x['spot']:.2f} {A}")
        else:
            L.append(f"- {sym}_spot={x['spot']:.2f} (traded close) {A}")
            L.append(f"- {sym}_spot_adjusted={x['spot_adj']:.2f} (adjusted units: traded close x "
                     f"cumulative dividend factor {ad['factor'][sym]:.6f} since {SEED_DATE}) {A}")
        L.append(f"- {sym}_risk_raw={x['risk_raw']:.4f} {A}")
        L.append(f"- {sym}_risk_smooth={x['risk_smooth']:.4f} {A}")
        for r in R_LEVELS:
            L.append(f"- {sym}_price_at_r{r}={x['levels'][r]:.2f}"
                     + ("" if ad is None else " (raw-price equivalent)") + f" {A}")
        if ad is not None:
            for r in R_LEVELS:
                L.append(f"- {sym}_price_at_r{r}_adjusted={x['levels_adj'][r]:.2f} (adjusted "
                         f"units) {A}")
    for sym in ("SPX", "NDX"):
        i, m = idx[sym], rs["modern"][sym]
        a = f"({i['date']} close)"
        L.append(f"- {sym}_spot={i['spot']:.2f} ({i['src']}) {a}")
        if m["available"]:
            x = m["st"]
            b = f"({x['date']} close)"
            L.append(f"- {sym}_risk_smooth_modern_window={x['risk_smooth']:.4f} (raw "
                     f"{x['risk_raw']:.4f}, d4w {x['delta_4w']:+.4f}; FRED from "
                     f"{MODERN_START[sym]}, fresh bands, not ETF calibration) {b}")
            for r in R_LEVELS:
                L.append(f"- {sym}_price_at_r{r}={x['levels'][r]:.2f} {b}")
        else:
            short = m["reason"].split(";")[1].strip()
            L.append(f"- {sym}_risk_smooth_modern_window=N/A (needs daily closes from "
                     f"{MODERN_START[sym]}; {short}) {a}")
            for r in R_LEVELS:
                L.append(f"- {sym}_price_at_r{r}=N/A {a}")
    i, vr = idx["VIX"], rs["vix"]
    a = f"({i['date']} close)"
    L.append(f"- VIX_spot={i['spot']:.2f} ({i['src']}) {a}")
    if vr["available"]:
        x = vr["st"]
        b = f"({x['date']} close)"
        L.append(f"- VIX_risk_raw={x['risk_raw']:.4f} {b}")
        L.append(f"- VIX_risk_smooth={x['risk_smooth']:.4f} (d4w {x['delta_4w']:+.4f}; full "
                 f"history FRED VIXCLS from {x['first']}; context only, 0% weight) {b}")
        for r in (0.2, 0.5, 0.8, 0.9):
            L.append(f"- VIX_price_at_r{r}={x['levels'][r]:.2f} {b}")
    else:
        L.append(f"- VIX_risk_smooth=N/A ({vr['reason']}) {a}")
        L.append(f"- VIX_price_at_r0.8=N/A {a}")
        L.append(f"- VIX_price_at_r0.9=N/A {a}")
    if ts["available"]:
        b = f"({ts['date']} close)"
        L.append(f"- VIX3M_spot={ts['vix3m']:.2f} (FRED VXVCLS) {b}")
        pr = (f"; {VALIDATION_DATE} {ts['prior_ratio']:.3f}" if ts["prior_ratio"] else "")
        L.append(f"- VIX_term_structure_VIX_over_VIX3M={ts['ratio']:.3f} (FRED VIXCLS/VXVCLS; "
                 f"{'<1 contango' if ts['ratio'] < 1 else '>=1 backwardation'}{pr}) {b}")
    else:
        L.append(f"- VIX_term_structure_VIX_over_VIX3M=N/A ({ts['reason']}) {A}")
    L.append("NOTES:")
    L += [f"- {n}" for n in notes(rs)]
    return "\n".join(L)


GOVERNANCE_NOTE = (
    "Supervisor self-run at Jason's request (2026-10-30: 'it would be much easier going forward if you could simply run them all yourself'; recorded in CLAUDE.md), replacing the external agent; spec supervisor/modules/"
    "quant_risk.yaml via tools/quant_risk.py, methodology unchanged.")


def notes(rs: dict) -> list[str]:
    asof, v, dv, ts, vx = rs["asof"], rs["val"], rs["div"], rs["ts"], rs["vixx"]
    ad = rs.get("adj")
    out = [GOVERNANCE_NOTE if ad is None else GOVERNANCE_NOTE_ADJ]
    if not v["ok"]:
        out.append(f"VALIDATION FAILED vs {VALIDATION_DATE} lineage: " + "; ".join(v["failed"])
                   + (". Released only because --allow-unvalidated was given."
                      if rs.get("allow_unvalidated") else "."))
    if ad is not None:
        fl = ad["file"]
        out.append(
            f"Price convention (official since {DIV_APPROVED}): split-adjusted Robinhood closes after "
            f"the {SEED_DATE} seed adjusted for the dividends actually paid, discrete forward total "
            "return ln P + sum of -ln(1 - D/P(prev)) over ex-dates after the seed through the as-of; "
            f"dividends file {os.path.basename(fl['path'])} (sha256 {fl['sha256'][:12]}, through "
            f"{fl['through']}; tools/dividends.py, Robinhood split vs split+dividend day bars); "
            "ex-dates used: " + "; ".join(f"{s} {_events_txt(ad, s)}" for s in ETFS)
            + f"; {div_provenance(ad)}.")
        out.append(
            "Units: SPY/QQQ/IWM r-levels in the template keys, triggers, CSV and snapshot are "
            "raw-price equivalents (adjusted level / C at the as-of, the same as a series "
            "back-adjusted to the as-of) and compare with traded closes; *_adjusted keys are engine "
            "units; risk values do not depend on the units. From each later ex-dividend date the "
            "raw-price equivalents sit lower by that dividend's factor (about 0.25% for SPY), with "
            "no change in risk.")
    out.append(f"Fixed bands: ETF dev_low/dev_high held at the uploaded-history {SEED_DATE} "
               "fixtures; not recomputed (uploaded histories not supplied to this run). Not a "
               "fresh full-history ETF recomputation.")
    out.append(f"Seed (canonical): clean {SEED_DATE} fixture seed; seam u " + ", ".join(
        f"{s}={rs['seam'][s]:.6f}" for s in ETFS) + " ("
        + ("matches fixtures to 6dp)." if rs["seam_ok"] else
           "DOES NOT match fixtures " + ", ".join(f"{s}={SEAM_U[s]}" for s in ETFS)
           + " to 6dp; cached seed-date close differs from the uploaded history; confidence "
             "deducted)."))
    sg = {r["field"]: r["diff"] for r in v["lin_rows"]}
    if v["lin_ok"]:
        gap = (f"SPY r-levels {sg['SPY_r0.9']}, QQQ {sg['QQQ_r0.9']}, SPY risk_raw "
               f"{sg['SPY_risk_raw']}, within the pinned trend-state lineage gap")
        verdict = "PASS"
    else:
        gap = "failing: " + "; ".join(f for f in v["failed"] if not f.startswith("re-anch"))
        verdict = "FAIL"
    out.append(
        f"Lineage vs {VALIDATION_DATE} agent of record (clean seed"
        + ("" if ad is None else ", raw-close engine: the agent of record's convention; the official "
                                 "engine differs only by the dividend adjustment")
        + f"): composite {v['c_clean']:.6f} vs published {VALIDATION_0917['composite']} "
        f"({v['c_clean'] - VALIDATION_0917['composite']:+.4f}), SCORE "
        f"{score(v['c_clean'])} vs {VALIDATION_0917['score']}; {gap} -> {verdict} "
        f"(composite +-{LINEAGE_TOL['composite']}, r-levels +-{100 * LINEAGE_TOL['price_rel']:.1f}%, "
        f"gap pinned +-{100 * DOCUMENTED_GAP['price']['SPY'][1]:.2f}%).")
    out.append(
        f"Re-anchored lineage engine ({REANCHOR_DATE} published state"
        + ("" if ad is None else ", raw closes") + f"): {VALIDATION_DATE} "
        f"composite {v['c_re']:.6f} ({'reproduces' if v['re_ok'] else 'does NOT reproduce'} "
        f"published {VALIDATION_0917['composite']}); sensitivity only, not official.")
    cr = rs["chg"]
    out.append(
        f"Change since {VALIDATION_DATE} (same engine each, never across engines): "
        + ("clean seed" if ad is None else "official adjusted clean seed")
        + f" composite {cr['clean'][0]:.6f} -> {cr['clean'][1]:.6f} "
        f"({cr['clean'][1] - cr['clean'][0]:+.6f}), SCORE {score(cr['clean'][0])}->"
        f"{score(cr['clean'][1])}; "
        + ("" if ad is None else
           f"raw-close comparator {cr['raw'][0]:.6f} -> {cr['raw'][1]:.6f} "
           f"({cr['raw'][1] - cr['raw'][0]:+.6f}), SCORE {score(cr['raw'][0])}->"
           f"{score(cr['raw'][1])}; ")
        + ("re-anchored" if ad is None else "re-anchored (raw closes)")
        + f" {cr['re'][0]:.6f} -> {cr['re'][1]:.6f} "
        f"({cr['re'][1] - cr['re'][0]:+.6f}), SCORE {score(cr['re'][0])}->{score(cr['re'][1])}"
        + (f"; VIX risk_smooth {cr['vix'][0]:.4f} -> {cr['vix'][1]:.4f} "
           f"({cr['vix'][1] - cr['vix'][0]:+.4f})" if cr["vix"] else "") + ".")
    if ad is None:
        out.append(
            f"Prices: raw split-adjusted, NOT dividend-adjusted ETF closes after {SEED_DATE} on an "
            "adjusted base (disclosed spec failure mode). Approx. dividend adjustment (assumed "
            f"amounts/yields) lifts composite to {dv['comp_lo']:.4f}-{dv['comp_hi']:.4f} "
            f"(+{dv['comp_lo'] - rs['comp']:.4f}..+{dv['comp_hi'] - rs['comp']:.4f}), SCORE "
            f"{'/'.join(map(str, dv['scores']))}.")
        out.append(
            f"Trigger-price offset from adjustedness (assumed dividends): SPY r0.9 "
            f"{rs['st']['SPY']['levels'][0.9]:.2f} {_rng(dv['spy_r09_lo'], dv['spy_r09_hi'])}, QQQ "
            f"r0.9 {rs['st']['QQQ']['levels'][0.9]:.2f} "
            f"{_rng(dv['qqq_r09_lo'], dv['qqq_r09_hi'])} if dividend-adjusted.")
    else:
        rw, sa = rs["st_raw"], rs["st"]
        out.append(
            f"Raw-close comparator (the convention before {DIV_APPROVED}, not official): composite "
            f"{rs['comp_raw']:.6f}, SCORE {score(rs['comp_raw'])}, vs official {rs['comp']:.6f} "
            f"({rs['comp'] - rs['comp_raw']:+.6f}); SPY/QQQ risk_smooth "
            f"{rw['SPY']['risk_smooth']:.4f}/{rw['QQQ']['risk_smooth']:.4f} raw vs "
            f"{sa['SPY']['risk_smooth']:.4f}/{sa['QQQ']['risk_smooth']:.4f} adjusted; r0.9 on raw "
            f"closes SPY {rw['SPY']['levels'][0.9]:.2f}, QQQ {rw['QQQ']['levels'][0.9]:.2f} vs "
            f"raw-price equivalents {sa['SPY']['levels'][0.9]:.2f}, {sa['QQQ']['levels'][0.9]:.2f}.")
    ms = rs["missing_sessions"]
    stale = (f"{len(ms)} completed session(s) not in cache ({', '.join(ms)}) per America/"
             f"Chicago clock {rs['now_ct']:%Y-%m-%d %H:%M}" if ms else
             f"cache current per America/Chicago clock {rs['now_ct']:%Y-%m-%d %H:%M}")
    guard = ("incomplete final row(s) EXCLUDED: " + "; ".join(
        f"{i['sym']} {i['date']} {i['why']}" for i in rs["issues"]) if rs["issues"]
        else "incomplete-row guard: final rows clean")
    if rs["intraday"]:
        guard += "; intraday rule excluded " + ", ".join(
            f"{i['sym']} {i['date']}" for i in rs["intraday"]) + \
            f" (before {CLOSE_HOUR_CT}:00 CT)"
    if rs["flags"]:
        guard += f"; {len(rs['flags'])} interior bar(s) flagged ({rs['flags'][0]['sym']} " \
                 f"{rs['flags'][0]['date']} {rs['flags'][0]['why']})"
    out.append(f"As-of {asof}: {stale}; {guard}; delta_4w = {DELTA_SESSIONS} sessions; "
               "halflives are observation counts.")
    g = rs["gaps"]
    eg = rs["etf_gaps"]
    if eg:
        out.append("ETF session gaps vs NYSE calendar ALLOWED (--allow-session-gaps): " + "; ".join(
            f"{s} missing {len(x['missing'])} ({', '.join(x['missing'][:4])}"
            f"{', ...' if len(x['missing']) > 4 else ''})"
            + (f", non-session {', '.join(x['extra'])}" if x["extra"] else "")
            for s, x in eg.items()) + "; EMA trend/smooth continued across them.")
    else:
        other = [f"{s} missing {', '.join(g[s]['missing'])}" for s in ("SPX", "NDX", "VIX")
                 if g[s]["missing"]]
        out.append(f"Session-calendar guard: SPY/QQQ/IWM complete vs NYSE calendar "
                   f"{rs['data_first']}..{asof}"
                   + (f"; non-score caches: {'; '.join(other)}" if other else "") + ".")
    if vx["available"]:
        parts = [f"Robinhood VIX vs FRED VIXCLS: {vx['agree']} bars agree"]
        for d, val, nd, fv in vx["misdated"]:
            parts.append(f"Robinhood bar dated {d} ({val:.2f}) is misdated, it is the {nd} close "
                         f"(FRED {d} = {fv:.2f})")
        if vx["missing"]:
            parts.append("Robinhood missing equity session(s) " + ", ".join(vx["missing"]))
        for d, val, fv in vx["mismatched"]:
            parts.append(f"{d} mismatch RH {val:.2f} vs FRED {fv:.2f}")
        out.append("; ".join(parts) + "; VIX spot and risk row from FRED VIXCLS.")
    else:
        out.append("VIX bars not cross-checked (FRED VIXCLS not supplied); spot from Robinhood.")
    vr = rs["vix"]
    if vr["available"]:
        vv = vr["val"]
        if vv is None:
            vtxt = f"{REANCHOR_DATE} published VIX state not checkable (date absent)"
        else:
            rr = vr["ref"]
            vtxt = (f"reproduces {REANCHOR_DATE} published VIX state (raw {rr['risk_raw']:.3f}, "
                    f"smooth {rr['risk_smooth']:.3f}, d4w {rr['delta_4w']:+.3f}, r0.8 "
                    f"{rr['levels'][0.8]:.2f} vs published {VIX_REF_0814['r0.8']}, r0.9 "
                    f"{rr['levels'][0.9]:.2f})"
                    if vv["ok"] else
                    f"does NOT reproduce {REANCHOR_DATE} published VIX state: " + ", ".join(
                        f"{r['field']} {r['diff']}" for r in vv["rows"] if not r["ok"]))
        out.append(f"VIX row: {vr['method']}; {vtxt}. Low VIX risk = subdued volatility, not "
                   "low equity risk.")
    else:
        out.append(f"VIX row N/A: {vr['reason']}.")
    ix = rs["idxx"]
    cx = []
    for s, col in (("SPX", "SP500"), ("NDX", "NASDAQ100")):
        x = ix[s]
        if not x["available"]:
            cx.append(f"{s} not cross-checked (no FRED {col} in --fred-idx)"
                      if rs["fred_idx_path"] else f"{s} not cross-checked (--fred-idx not supplied)")
        elif x["bad"]:
            cx.append(f"{s} {len(x['bad'])}/{x['n']} Robinhood closes DISAGREE with FRED {col} "
                      f"(first {x['bad'][0][0]} RH {x['bad'][0][1]:.2f} vs {x['bad'][0][2]:.2f})")
        else:
            cx.append(f"{s} Robinhood closes match FRED {col} on all {x['n']} common dates "
                      f"{x['first']}..{x['last']}")
    out.append("Index cross-check: " + "; ".join(cx) + "; no FRED ETF series exists, so ETF "
               "closes rely on the ratio check below.")
    rc = rs["ratio"]
    rparts = []
    for etf in ("SPY", "QQQ"):
        x = rc[etf]
        if ad is None:
            t = (f"{etf}/{x['index']} {x['n']} sessions, max non-ex-div jump {100 * x['max']:.3f}%")
        else:
            t = (f"{etf}/{x['index']} {x['n']} sessions, max jump {100 * x['max']:.3f}%")
            if x["exdiv_adj"]:
                t += " (actual ex-dates: " + ", ".join(
                    f"{d} {100 * c:+.3f}% adjusted, {100 * cr_:+.3f}% on raw closes"
                    for d, c, cr_ in x["exdiv_adj"]) + ")"
        if x["exempt"]:
            t += " (ex-div, 1.0% bound, assumed dates: " + ", ".join(
                f"{d} {100 * c:+.3f}%" for d, c in x["exempt"]) + ")"
        if x["jumps"]:
            t += "; JUMPS " + ", ".join(f"{d} {100 * c:+.3f}%" for d, c in x["jumps"])
        if x["unchecked"]:
            t += "; unchecked (index bar missing) " + ", ".join(x["unchecked"])
        rparts.append(t)
    if ad is None:
        out.append(f"Ratio continuity after {VALIDATION_DATE} (tol {100 * RATIO_JUMP_TOL:.1f}%/session, "
                   f"Robinhood SPX/NDX caches): " + "; ".join(rparts)
                   + (" -> PASS." if rc["ok"] else " -> FAIL (confidence deducted)."))
    else:
        out.append(f"Ratio continuity after {VALIDATION_DATE} on the actual-dividend-adjusted ETF "
                   f"closes (tol {100 * RATIO_JUMP_TOL:.1f}%/session on every session, ex-dates "
                   "included: the ex-dividend drop is removed, so no session is exempt; Robinhood "
                   "SPX/NDX caches): " + "; ".join(rparts)
                   + (" -> PASS." if rc["ok"] else " -> FAIL (confidence deducted)."))
    if ts["available"]:
        out.append(f"VIX/VIX3M {ts['ratio']:.3f} ({ts['vix']:.2f}/{ts['vix3m']:.2f}, {ts['date']}) "
                   "is context only, not in the score; contango with low VIX is complacency, "
                   "not low risk.")
    md = []
    for s in ("SPX", "NDX"):
        m = rs["modern"][s]
        if m["available"]:
            gp = m["gaps"]["missing"]
            ex = m["gaps"]["extra"]
            md.append(m["method"] + (f"; FRED misses {len(gp)} NYSE session(s) ({', '.join(gp[:3])})"
                                     if gp else "; no missing NYSE sessions")
                      + (f"; {len(ex)} FRED non-session row(s) excluded ({', '.join(ex[:3])})"
                         if ex else ""))
        else:
            md.append(m["reason"])
    out.append("; ".join(md) + ".")
    out.append("SPX/NDX FULL_HISTORY context N/A: Stooq full histories not cached (no network); "
               "never mixed with ETF-era SPY/QQQ calibration; IWM/SPX/NDX/VIX carry 0% weight.")
    idx = rs["idx"]
    chg = {s: (idx[s]["spot"] / idx[s]["prior"] - 1 if idx[s]["prior"] else None)
           for s in ("SPX", "NDX", "VIX")}
    out.append(f"Spot moves since {VALIDATION_DATE} close: SPX {_pct(chg['SPX'])}, NDX "
               f"{_pct(chg['NDX'])}, VIX {_pct(chg['VIX'])}; r-levels drift up as trend rises; "
               "not support/forecasts.")
    return out


def run_state(b: dict, asof: str | None, allow_unvalidated: bool = False) -> dict:
    asof = asof or b["asof"]
    st_raw = {s: at(b["eng"][s], asof) for s in ETFS}
    # Official convention since 2026-12-12: the actual-dividend-adjusted engines. Legacy mode
    # (no --dividends) keeps the raw-close engine and is byte-identical to the earlier tool.
    adj = adjusted_engines(b, asof) if b.get("divs") else None
    st = st_raw if adj is None else {s: at(adj["eng"][s], asof) for s in ETFS}
    comp = composite(st)
    idx = {}
    for s in ("SPX", "NDX", "VIX"):
        dd, src = dict(b["data"][s]), "Robinhood"
        if s == "VIX" and b["fred_vix"]:
            dd, src = b["fred_vix"], "FRED VIXCLS"
        last = max(d for d in dd if d <= asof)
        idx[s] = {"date": last, "spot": dd[last], "prior": dd.get(VALIDATION_DATE), "src": src}
    seam = {s: b["eng"][s][0]["u"] for s in ETFS}
    seam_ok = all(round(seam[s], 6) == SEAM_U[s] for s in ETFS)
    re_hist = {s: run_engine(s, b["data"][s], "reanchor") for s in ETFS}
    re_now = {s: at(re_hist[s], asof) for s in ETFS}
    val = validation(b)
    vix = vix_row(b["fred_vix"], asof)
    fi = b["fred_idx"]
    modern = {s: modern_row(s, fi.get(s) if fi["path"] else None, b["data"][s][0][0], asof,
                            col)
              for s, col in (("SPX", "SP500"), ("NDX", "NASDAQ100"))}
    chg = {"clean": (val["c_clean"], comp), "re": (val["c_re"], composite(re_now)),
           "vix": ((vix["prior"]["risk_smooth"], vix["st"]["risk_smooth"])
                   if vix["available"] and vix["prior"] else None),
           "etf": {s: (val["clean"][s]["risk_smooth"], st[s]["risk_smooth"]) for s in ETFS}}
    if adj is not None:  # same engine per row: the adjusted engine's own 2026-09-17 state
        pri = {s: at(adj["eng"][s], VALIDATION_DATE) for s in ETFS}
        chg["clean"] = (composite(pri), comp)
        chg["etf"] = {s: (pri[s]["risk_smooth"], st[s]["risk_smooth"]) for s in ETFS}
        chg["raw"] = (val["c_clean"], composite(st_raw))
    return {"asof": asof, "st": st, "comp": comp, "score": score(comp), "idx": idx,
            "seam": seam, "seam_ok": seam_ok, "val": val,
            "div": dividend_sensitivity(b["data"], asof, st) if adj is None else None,
            "c_re_now": composite(re_now), "adj": adj, "st_raw": st_raw,
            "comp_raw": composite(st_raw),
            "chg": chg, "vix": vix, "modern": modern,
            "idxx": {s: index_crosscheck(b["data"][s], fi.get(s), asof) for s in ("SPX", "NDX")},
            "fred_idx_path": fi["path"],
            "ratio": ratio_continuity(b["data"], asof, adj=adj),
            "ts": term_structure(b["fred_vix"], b["fred_vix3m"], asof),
            "vixx": vix_crosscheck(b["data"]["VIX"], b["fred_vix"], asof,
                                   [d for d, _ in b["data"]["SPY"]]),
            "missing_sessions": missing_sessions(asof, b["now_ct"]), "now_ct": b["now_ct"],
            "issues": b["issues"], "flags": b["flags"], "intraday": b["intraday"],
            "gaps": b["gaps"], "etf_gaps": b["etf_gaps"], "data_first": b["data"]["SPY"][0][0],
            "allow_unvalidated": allow_unvalidated}


def _row_txt(name, x, method):
    lv = x["levels"]
    return (f"| {name} | {x['date']} | {x['spot']:.2f} | {x['risk_raw']:.4f} | "
            f"{x['risk_smooth']:.4f} | {_f(x['delta_4w'])} | "
            + " | ".join(f"{lv[r]:.2f}" for r in R_LEVELS) + " | "
            + " | ".join(_pct(x['vs'][r]) for r in R_LEVELS) + f" | {method} |")


def report(b: dict, asof_override: str | None = None, extra: tuple[str, dict] | None = None,
           allow_unvalidated: bool = False) -> tuple[str, dict]:
    rs = run_state(b, asof_override, allow_unvalidated)
    st, idx, asof, comp, sc, v = rs["st"], rs["idx"], rs["asof"], rs["comp"], rs["score"], rs["val"]
    ad = rs["adj"]
    out = []
    for ban in (validation_banner(rs), continuity_banner(rs)):
        if ban:
            out += [ban, ""]
    out += [f"QuantRisk - as of {asof} close (last completed session in cache)",
            f"Method: {ETF_METHOD if ad is None else ETF_METHOD_ADJ}"]
    if ad is not None:
        fl = ad["file"]
        out.append(f"Dividends actually paid (official convention since {DIV_APPROVED}): {fl['path']} "
                   f"sha256 {fl['sha256']} through {fl['through']}; ex-dates after {SEED_DATE} "
                   f"through {asof}: " + "; ".join(f"{s} {_events_txt(ad, s)}" for s in ETFS)
                   + f"; {div_provenance(ad)}"
                   + (f"; other symbols in the file ignored here: "
                      + ", ".join(f"{k} {n}" for k, n in sorted(fl["other"].items()))
                      if fl["other"] else "") + ".")
        out.append("ETF rows: Spot = traded close; p@r = raw-price equivalents (adjusted level / C); "
                   "adjusted units in the block below the composite.")
    out += ["",
            "| Asset | As-of | Spot | risk_raw | risk_smooth | delta_4w | p@r0.2 | p@r0.5 | "
            "p@r0.8 | p@r0.9 | Spot vs r0.2 | Spot vs r0.5 | Spot vs r0.8 | Spot vs r0.9 | "
            "History/Method |"]
    for s in ("SPX", "NDX"):
        m = rs["modern"][s]
        if m["available"]:
            out.append(_row_txt(f"{s} (modern 1999)", m["st"], m["method"]))
        else:
            i = idx[s]
            out.append(f"| {s} | {i['date']} | {i['spot']:.2f} | " + " | ".join(["N/A"] * 11)
                       + f" | {m['reason']} |")
    for s in ETFS:
        out.append(_row_txt(s, st[s], "fixed-band continuation (official inputs SPY/QQQ)"
                            if ad is None else
                            "fixed-band continuation on actual-dividend-adjusted closes (official "
                            "inputs SPY/QQQ); p@r raw-price equivalents"))
    vr = rs["vix"]
    if vr["available"]:
        out.append(_row_txt("VIX", vr["st"], vr["method"]))
    else:
        i = idx["VIX"]
        out.append(f"| VIX | {i['date']} | {i['spot']:.2f} | " + " | ".join(["N/A"] * 11)
                   + f" | {vr['reason']} |")
    out.append("")
    out.append(f"ETF_composite_risk = 0.60*{st['SPY']['risk_smooth']:.6f} + "
               f"0.40*{st['QQQ']['risk_smooth']:.6f} = {comp:.6f}  -> SCORE {sc}")
    if ad is not None:
        out.append("")
        out.append(f"Adjusted units (engine; forward total return from {SEED_DATE}, C = cumulative "
                   "dividend factor at the as-of; raw-price equivalent = adjusted / C):")
        out.append("| Asset | C | Spot adjusted | p@r0.2 adj | p@r0.5 adj | p@r0.8 adj | "
                   "p@r0.9 adj | ex-dates used |")
        for s in ETFS:
            x = st[s]
            out.append(f"| {s} | {ad['factor'][s]:.6f} | {x['spot_adj']:.2f} | "
                       + " | ".join(f"{x['levels_adj'][r]:.2f}" for r in R_LEVELS) + " | "
                       + (", ".join(f"{u['ex']} {u['amount']:.6f}" for u in ad["used"][s])
                          or "none") + " |")
    out.append("")
    cr = rs["chg"]
    eng = "clean seed" if ad is None else "clean seed, adjusted"
    out.append(f"Current vs prior ({VALIDATION_DATE}), same engine per row:")
    out.append("| Item | Engine | Prior | Current | Change |")
    out.append(f"| Quant score | {eng} | {score(cr['clean'][0])} | {score(cr['clean'][1])} | "
               f"{score(cr['clean'][1]) - score(cr['clean'][0]):+d} |")
    for s in ETFS:
        p, c = cr["etf"][s]
        out.append(f"| {s} risk_smooth | {eng} | {p:.4f} | {c:.4f} | {c - p:+.4f} |")
    out.append(f"| ETF composite | {eng} | {cr['clean'][0]:.6f} | {cr['clean'][1]:.6f} | "
               f"{cr['clean'][1] - cr['clean'][0]:+.6f} |")
    if ad is not None:
        out.append(f"| ETF composite | clean seed, raw closes (comparator) | {cr['raw'][0]:.6f} | "
                   f"{cr['raw'][1]:.6f} | {cr['raw'][1] - cr['raw'][0]:+.6f} |")
    out.append(f"| ETF composite | re-anchored ({REANCHOR_DATE})"
               + ("" if ad is None else ", raw closes")
               + f" | {cr['re'][0]:.6f} | "
               f"{cr['re'][1]:.6f} | {cr['re'][1] - cr['re'][0]:+.6f} |")
    if cr["vix"]:
        out.append(f"| VIX risk_smooth | full-history | {cr['vix'][0]:.4f} | {cr['vix'][1]:.4f} | "
                   f"{cr['vix'][1] - cr['vix'][0]:+.4f} |")
    else:
        out.append("| VIX risk_smooth | full-history | N/A | N/A | N/A |")
    out.append("Engines are never differenced against each other or against the published "
               "0.9698; the published packet appears only in the validation block.")
    out.append("")
    ts = rs["ts"]
    out.append("VIX/VIX3M: " + (f"{ts['ratio']:.4f} ({ts['date']})" if ts["available"]
                                else f"N/A ({ts['reason']})"))
    if ad is None:
        dvv = rs["div"]["variants"]
        out.append("Dividend sensitivity (assumed): " + "; ".join(
            f"{k} composite {x['composite']:.6f} SCORE {x['score']} SPY r0.9 {100 * x['r09']['SPY']:+.2f}%"
            for k, x in dvv.items()))
    else:
        rw = rs["st_raw"]
        out.append(f"Raw-close comparator (the convention before {DIV_APPROVED}, not official): composite "
                   f"{rs['comp_raw']:.6f} SCORE {score(rs['comp_raw'])} (official adjusted minus raw "
                   f"{comp - rs['comp_raw']:+.6f}); " + "; ".join(
                       f"{s} risk_smooth {rw[s]['risk_smooth']:.4f} raw vs {st[s]['risk_smooth']:.4f}, "
                       f"r0.9 {rw[s]['levels'][0.9]:.2f} raw-close engine vs {st[s]['levels'][0.9]:.2f} "
                       "raw-price equivalent" for s in ETFS))
    out.append("")
    out.append(f"Validation vs {VALIDATION_DATE} agent of record, clean seed, "
               + ("" if ad is None else "raw-close engine (the agent of record's convention), ")
               + f"documented lineage tolerance: {'PASS' if v['lin_ok'] else 'FAIL'}")
    for r in v["lin_rows"]:
        out.append(f"  {r['field']}: published {r['published']} computed {r['computed']} diff "
                   f"{r['diff']} tol {r['tol']} {'ok' if r['within_tol'] else 'FAIL'}")
    out.append(f"Re-anchored lineage seed (SPY/QQQ): {'PASS' if v['re_ok'] else 'FAIL'}")
    for r in v["re_rows"]:
        out.append(f"  {r['field']}: published {r['published']} computed {r['computed']} diff "
                   f"{r['diff']} {'ok' if r['within_tol'] else 'FAIL'}")
    out.append(f"Strict-tolerance gaps (clean seed): {len(v['strict_gaps'])} field(s)")
    if vr["available"] and vr["val"]:
        out.append(f"VIX full-history engine vs {REANCHOR_DATE} published VIX state: "
                   f"{'PASS' if vr['val']['ok'] else 'FAIL'}")
        for r in vr["val"]["rows"]:
            out.append(f"  {r['field']}: published {r['published']} computed {r['computed']:.4f} "
                       f"diff {r['diff']} {'ok' if r['ok'] else 'FAIL'}")
    out.append("")
    if extra:
        ed, ev = extra
        if ad is None:
            xs = {s: run_engine(s, b["data"][s] + [(ed, ev[s])])[-1] for s in ETFS}
            c_x = composite(xs)
            out.append(f"Close-only sensitivity with {ed} closes (SPY {ev['SPY']}, QQQ {ev['QQQ']}): "
                       f"composite {c_x:.4f}, SCORE {score(c_x)}; not official.")
        elif ed > ad["file"]["through"]:
            out.append(f"Close-only sensitivity with {ed} closes (SPY {ev['SPY']}, QQQ {ev['QQQ']}): "
                       f"N/A in the actual-dividend convention, {ed} is after --dividends-through "
                       f"{ad['file']['through']}; not official.")
        else:
            xs = {}
            for s in ETFS:
                ser = b["data"][s] + [(ed, ev[s])]
                fn_x, _ = actual_div_adjust(s, ser, ad["file"], ed)
                xs[s] = run_engine(s, ser, "clean", fn_x)[-1]
            c_x = composite(xs)
            out.append(f"Close-only sensitivity with {ed} closes (SPY {ev['SPY']}, QQQ {ev['QQQ']}): "
                       f"composite {c_x:.4f}, SCORE {score(c_x)}, actual-dividend convention; "
                       "not official.")
        out.append("")
    conf, ded = confidence(rs)
    out.append(f"Confidence {conf} = 100 - " + " - ".join(f"{d} ({why})" for d, why in ded))
    out.append("Risk-band prices are model levels, not forecasts, supports or guarantees; "
               "r0.8/r0.9 are de-extension levels, never 'cheap'.")
    out.append("")
    out.append("```")
    out.append(packet(rs))
    out.append("```")
    out.append("")
    out.append("```csv")
    out.append(csv_block(rs))
    out.append("```")
    out.append("")
    out.append("QUANT_SNAPSHOT")
    out.append(snapshot(rs))
    return "\n".join(out), rs


def _csv_row(name, x, method):
    return (f"{x['date']},{name},{x['spot']:.2f},{x['risk_raw']:.4f},{x['risk_smooth']:.4f},"
            f"{_f(x['delta_4w'])}," + ",".join(f"{x['levels'][r]:.2f}" for r in R_LEVELS) + ","
            + ",".join(f"{x['vs'][r]:.4f}" for r in R_LEVELS) + f",\"{method}\"")


def csv_block(rs: dict) -> str:
    st, idx = rs["st"], rs["idx"]
    lines = ["ASOF,ASSET,SPOT,RISK_RAW,RISK_SMOOTH,DELTA_4W,PRICE_R0.2,PRICE_R0.5,PRICE_R0.8,"
             "PRICE_R0.9,SPOT_VS_R0.2,SPOT_VS_R0.5,SPOT_VS_R0.8,SPOT_VS_R0.9,HISTORY_METHOD"]
    for s in ("SPX", "NDX"):
        m = rs["modern"][s]
        if m["available"]:
            lines.append(_csv_row(s, m["st"], m["method"]))
        else:
            i = idx[s]
            lines.append(f"{i['date']},{s},{i['spot']:.2f}," + ",".join(["N/A"] * 11)
                         + f",\"Spot from {i['src']} cache; {m['reason']}\"")
    ad = rs.get("adj")
    for s in ETFS:
        lines.append(_csv_row(s, st[s], ETF_METHOD if ad is None else
                              f"{ETF_METHOD_ADJ}; SPOT traded close, PRICE_R* raw-price equivalents "
                              f"= adjusted / C, C {ad['factor'][s]:.6f}, adjusted r0.9 "
                              f"{st[s]['levels_adj'][0.9]:.2f}"))
    vr, vx, ts = rs["vix"], rs["vixx"], rs["ts"]
    extra = ""
    if vx["available"] and (vx["misdated"] or vx["missing"]):
        extra = " (Robinhood VIX bars: " + "; ".join(
            [f"{d} misdated = {nd} close" for d, _, nd, _ in vx["misdated"]]
            + [f"{d} missing" for d in vx["missing"]]) + ")"
    tstxt = f"; VIX/VIX3M {ts['ratio']:.3f}" if ts["available"] else ""
    if vr["available"]:
        lines.append(_csv_row("VIX", vr["st"], vr["method"] + extra + tstxt))
    else:
        i = idx["VIX"]
        lines.append(f"{i['date']},VIX,{i['spot']:.2f}," + ",".join(["N/A"] * 11)
                     + f",\"Spot from {i['src']}{extra}{tstxt}; {vr['reason']}\"")
    return "\n".join(lines)


def snapshot(rs: dict) -> str:
    """Compact rows: as-of, spot, raw, smooth, d4w, p@r0.8, p@r0.9, spot distance to r0.9."""
    hdr = "ASSET | ASOF | SPOT | RISK_RAW | RISK_SMOOTH | D4W | P@R0.8 | P@R0.9 | R0.9_VS_SPOT"
    L = [hdr]

    def row(name, x):
        return (f"{name} | {x['date']} | {x['spot']:.2f} | {x['risk_raw']:.4f} | "
                f"{x['risk_smooth']:.4f} | {_f(x['delta_4w'])} | {x['levels'][0.8]:.2f} | "
                f"{x['levels'][0.9]:.2f} | {100 * (x['levels'][0.9] / x['spot'] - 1):+.2f}%")
    for s in ("SPX", "NDX"):
        m, i = rs["modern"][s], rs["idx"][s]
        if m["available"]:
            L.append(row(f"{s} (modern 1999, FRED)", m["st"]))
        else:
            L.append(f"{s} | {i['date']} | {i['spot']:.2f} | N/A | N/A | N/A | N/A | N/A | N/A "
                     f"({m['reason']})")
    for s in ETFS:
        L.append(row(s, rs["st"][s]))
    vr, i = rs["vix"], rs["idx"]["VIX"]
    if vr["available"]:
        L.append(row("VIX (full history, FRED)", vr["st"]))
    else:
        L.append(f"VIX | {i['date']} | {i['spot']:.2f} | N/A | N/A | N/A | N/A | N/A | N/A "
                 f"({vr['reason']})")
    ad = rs.get("adj")
    if ad is not None:
        L.append("NOTE | SPY/QQQ/IWM SPOT = traded close, P@R = raw-price equivalents of the "
                 "actual-dividend-adjusted levels (adjusted level = raw-price equivalent x C; C "
                 + ", ".join(f"{s} {ad['factor'][s]:.6f}" for s in ETFS) + ")")
    return "\n".join(L)


# ---------------------------------------------------------------------------------------
# Self-test gate
# ---------------------------------------------------------------------------------------

def _copy_cache(src: str, dst: str):
    for s in SERIES:
        shutil.copy(os.path.join(src, f"{s}.csv"), os.path.join(dst, f"{s}.csv"))


def _edit_csv(path: str, fn):
    with open(path, newline="") as fh:
        rows = list(csv.DictReader(fh))
    rows = fn(rows)
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["date", "low", "high", "close"])
        w.writeheader()
        w.writerows(rows)


def _run_main(argv: list[str]) -> tuple[int, str]:
    buf, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
        rc = main(argv)
    return rc, buf.getvalue() + err.getvalue()


def _write_div_csv(path: str, rows) -> None:
    with open(path, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(DIV_COLUMNS)
        w.writerows(rows)


def _refuses(fn, *args) -> bool:
    try:
        fn(*args)
    except Refuse:
        return True
    return False


def self_test(cache: str, fred_vix: str | None, fred_idx: str | None,
              fred_vix3m: str | None, dividends: str | None = None,
              dividends_through: str | None = None) -> int:
    fails = 0

    def check(ok: bool, msg: str):
        nonlocal fails
        print(("ok   " if ok else "FAIL ") + msg)
        fails += 0 if ok else 1

    now = dt.datetime(2026, 10, 30, 10, 0)

    # 1. Fixture internal consistency: p@r levels follow from (trend, dev bands).
    for sym, fx in FIXTURES.items():
        w = fx["dev_high"] - fx["dev_low"]
        t = math.log(fx["price_at_r0_5"]) - fx["dev_low"] - 0.5 * w
        worst = max(abs(math.exp(t + fx["dev_low"] + r * w) /
                        fx[f"price_at_r0_{int(r * 10)}"] - 1) for r in (0.2, 0.8, 0.9))
        check(worst < 1e-9, f"fixture {sym} p@r0.2/0.8/0.9 reproduce from p@r0.5 + bands "
                            f"(max rel err {worst:.1e})")

    # 2. Arithmetic: composite weights and round-half-up score; context rows carry no weight.
    check(abs(sum(WEIGHTS.values()) - 1.0) < 1e-12 and set(WEIGHTS) == {"SPY", "QQQ"},
          "composite weights SPY 0.60 + QQQ 0.40 = 1.0; IWM/SPX/NDX/VIX not weighted")
    check(score(0.965) == 97 and score(0.96499) == 96 and score(0.971087) == 97,
          "score() rounds half up: 0.965->97, 0.96499->96, 0.971087->97")

    # 3. NYSE calendar pinned to published closures.
    check(nyse_holidays(2026) == NYSE_HOLIDAYS_2026 and nyse_holidays(2025) == NYSE_HOLIDAYS_2025,
          "NYSE calendar reproduces published 2025 and 2026 full-day closures")
    check(nyse_holidays(2022) >= {"2022-06-20", "2022-12-26"} and "2021-12-31" not in
          nyse_holidays(2021) and "2012-10-29" in nyse_holidays(2012),
          "NYSE calendar: Juneteenth 2022 observed Mon, Sat New Year not observed, Sandy closure")

    # 4. Incomplete-row guard and the drop loop.
    good = {"date": "x", "low": 1.0, "high": 2.0, "close": 1.5}
    cases = [({**good}, None), ({**good, "close": None}, "missing close"),
             ({**good, "low": None, "high": None}, "missing low/high (close-only bar)"),
             ({**good, "low": 1.5, "high": 1.5}, "low==high==close (looks interpolated/synthesized)")]
    check(all(incomplete_reason(r) == want for r, want in cases),
          "guard classifies complete / missing close / close-only / low==high==close bars")
    try:
        guard_final("T", [good, {**good, "date": "y", "low": None, "high": None}], drop=False)
        check(False, "guard refuses an incomplete final row by default")
    except Refuse:
        check(True, "guard refuses an incomplete final row by default")
    kept, iss = guard_final("T", [good, {**good, "date": "y", "close": None}], drop=True)
    check(len(kept) == 1 and len(iss) == 1, "guard drops and flags with --drop-incomplete-final")
    bad1 = {**good, "date": "y", "low": None, "high": None}
    bad2 = {**good, "date": "z", "low": 1.5, "high": 1.5}
    kept, iss = guard_final("T", [good, bad1, bad2], drop=True)
    check(len(kept) == 1 and [i["date"] for i in iss] == ["z", "y"],
          "drop loop re-checks the new final row and drops again until clean")
    try:
        guard_final("T", [good] + [{**bad1, "date": f"d{k}"} for k in range(MAX_DROP_FINAL + 1)],
                    drop=True)
        check(False, f"drop loop refuses beyond {MAX_DROP_FINAL} consecutive incomplete rows")
    except Refuse:
        check(True, f"drop loop refuses beyond {MAX_DROP_FINAL} consecutive incomplete rows")
    try:
        guard_final("T", [bad1, bad2], drop=True)
        check(False, "drop loop refuses when no clean row is left")
    except Refuse:
        check(True, "drop loop refuses when no clean row is left")

    # 5. Intraday rule.
    rows = [{**good, "date": "2026-10-28"}, {**good, "date": "2026-10-30"}]
    k1, x1 = apply_intraday("T", rows, now)
    k2, x2 = apply_intraday("T", rows, dt.datetime(2026, 10, 30, 15, 5))
    check(len(k1) == 1 and len(x1) == 1 and len(k2) == 2 and not x2,
          "intraday rule: today's row excluded at 10:00 CT, kept after the 15:00 CT close")
    try:
        apply_intraday("T", rows + [{**good, "date": "2026-10-31"}], now)
        check(False, "intraday rule refuses a row dated after today (America/Chicago)")
    except Refuse:
        check(True, "intraday rule refuses a row dated after today (America/Chicago)")

    # 6. Seam: cached 2025-12-26 closes reproduce fixture u / risk_raw to 6 dp.
    b = build(cache, now_ct=now, fred_vix=fred_vix, fred_idx=fred_idx, fred_vix3m=fred_vix3m)
    check(not b["etf_gaps"], "interior-gap guard: SPY/QQQ/IWM cache complete vs NYSE calendar")
    for sym in ETFS:
        s0 = b["eng"][sym][0]
        u = round(s0["u"], 6)
        raw_cached = min(1.0, max(0.0, s0["u"]))
        check(u == SEAM_U[sym] and abs(raw_cached - FIXTURES[sym]["risk_raw"]) < 1e-6,
              f"seam {sym} {SEED_DATE} u={s0['u']:.6f} (want {SEAM_U[sym]}) "
              f"risk_raw={raw_cached:.6f} (fixture {FIXTURES[sym]['risk_raw']:.6f})")

    # 7. Lineage gate vs the published 2026-09-17 packet.
    v = validation(b)
    print(f"-- clean fixture seed vs {VALIDATION_DATE} published, documented lineage tolerance "
          f"{LINEAGE_TOL}")
    for r in v["lin_rows"]:
        check(r["within_tol"], f"{r['field']}: published {r['published']} computed "
                               f"{r['computed']} diff {r['diff']} (tol {r['tol']})")
    print("-- clean-seed diffs vs DOCUMENTED_GAP (known lineage gap pinned: centre +- band)")
    for r in v["gap_rows"]:
        unit = "%" if r["key"].startswith("r0.") else ""
        sc = 100 if unit else 1
        check(r["within_gap"], f"{r['field']}: diff {sc * r['d']:+.4f}{unit} vs documented "
                               f"{sc * r['centre']:+.4f}{unit} +- {sc * r['band']:.4f}{unit}")
    print(f"-- re-anchored seed ({REANCHOR_DATE} published state) vs {VALIDATION_DATE}, "
          f"tolerance {REANCHOR_TOL}")
    for r in v["re_rows"]:
        check(r["within_tol"], f"{r['field']}: published {r['published']} computed "
                               f"{r['computed']} diff {r['diff']} (tol {r['tol']})")
    check(not v["unexpected_strict"], "strict-tolerance gaps are exactly the known lineage-gap "
                                      "fields: " + ", ".join(f"{r['field']} {r['diff']}"
                                                             for r in v["strict_gaps"]))

    # 8. VIX full-history engine vs the published 2026-08-14 VIX state.
    vx = vix_row(b["fred_vix"], REANCHOR_DATE)
    if not vx["available"]:
        check(False, f"VIX {REANCHOR_DATE} validation needs --fred-vix full history "
                     f"({vx['reason']})")
    else:
        print(f"-- VIX full-history engine ({vx['st']['first']}..{REANCHOR_DATE}, "
              f"{vx['st']['n']} obs) vs published {REANCHOR_DATE} VIX state, tol {VIX_TOL}")
        for r in vix_validate(vx["st"])["rows"]:
            check(r["ok"], f"{r['field']}: published {r['published']} computed "
                           f"{r['computed']:.4f} diff {r['diff']}")
        check(not any(k in WEIGHTS for k in ("VIX", "SPX", "NDX")),
              "VIX is context only: not in the composite")

    # 9. One-engine change since 2026-09-17 (pinned on this cache at 2026-10-28).
    if "2026-10-28" in dict(b["data"]["SPY"]):
        c28 = composite({s: at(b["eng"][s], "2026-10-28") for s in ETFS})
        r28 = composite({s: at(run_engine(s, b["data"][s], "reanchor"), "2026-10-28")
                         for s in ETFS})
        check(abs(v["c_clean"] - 0.971737) < 5e-7 and abs(c28 - 0.971087) < 5e-7,
              f"clean-seed engine {VALIDATION_DATE} {v['c_clean']:.6f} -> 2026-10-28 {c28:.6f} "
              f"({c28 - v['c_clean']:+.6f})")
        check(abs(v["c_re"] - 0.969782) < 5e-7 and abs(r28 - 0.9672) < 5e-5,
              f"re-anchored engine {VALIDATION_DATE} {v['c_re']:.6f} -> 2026-10-28 {r28:.6f} "
              f"({r28 - v['c_re']:+.6f})")

    # 10. Ratio continuity on the real cache, and a planted jump.
    rc = ratio_continuity(b["data"], b["asof"])
    check(rc["ok"], f"SPY/SPX, QQQ/NDX ratio continuity after {VALIDATION_DATE}: max jump "
                    f"{100 * rc['SPY']['max']:.3f}% / {100 * rc['QQQ']['max']:.3f}%, ex-div "
                    "exempt " + ", ".join(f"{d} {100 * c:+.3f}%" for k in ("SPY", "QQQ")
                                          for d, c in rc[k]["exempt"]))
    dd = dict(b["data"]["SPY"])
    jd = [d for d in dd if d > "2026-10-01"][3]
    planted = {**b["data"], "SPY": [(d, c * (1.01 if d == jd else 1.0))
                                    for d, c in b["data"]["SPY"]]}
    rp = ratio_continuity(planted, b["asof"])
    check(not rp["ok"] and rp["SPY"]["jumps"] and rp["SPY"]["jumps"][0][0] == jd,
          f"ratio continuity flags a planted 1% SPY jump on {jd}")

    # 11. Modern-window index rows (only when --fred-idx is supplied).
    if fred_idx:
        rs = run_state(b, b["asof"])
        nd, sp = rs["modern"]["NDX"], rs["modern"]["SPX"]
        check(nd["available"] and nd["st"]["first"] == MODERN_START["NDX"]
              and nd["st"]["n"] == len(sessions_between(MODERN_START["NDX"], nd["st"]["date"]))
              - len(nd["gaps"]["missing"]),
              "NDX_MODERN_1999 computed from FRED NASDAQ100, one obs per NYSE session"
              + (f" ({nd['st']['first']}..{nd['st']['date']}, {nd['st']['n']} obs, smooth "
                 f"{nd['st']['risk_smooth']:.4f}); FRED non-session rows excluded "
                 f"{nd['gaps']['extra']}, missing sessions {nd['gaps']['missing']} (disclosed)"
                 if nd["available"] else f": {nd.get('reason')}"))
        print(f"info: SPX_MODERN_1999 "
              f"{'computed' if sp['available'] else 'N/A: ' + sp['reason']}")
        check(all(rs["idxx"][s]["available"] and not rs["idxx"][s]["bad"] for s in ("SPX", "NDX")),
              "Robinhood SPX/NDX closes match FRED on every common date")
    else:
        print("info: --fred-idx not supplied; modern-window and index cross-check tests skipped")

    # 12. End-to-end gates on planted caches (exit codes, banners, confidence).
    with tempfile.TemporaryDirectory() as tmp:
        base_args = ["--now", "2026-10-30T10:00", "--asof", "2026-10-28"]
        if fred_vix:
            base_args += ["--fred-vix", fred_vix]

        def mk(name, sym_fn):
            d = os.path.join(tmp, name)
            os.mkdir(d)
            _copy_cache(cache, d)
            for s, fn in sym_fn.items():
                _edit_csv(os.path.join(d, f"{s}.csv"), fn)
            return d

        rc0, out0 = _run_main(["--cache", cache] + base_args)
        check(rc0 == EXIT_OK and "VALIDATION FAILED" not in out0 and "SCORE_0_100: 97" in out0,
              f"clean live run exits 0 with SCORE 97 and no validation banner (exit {rc0})")
        gap_day = "2026-10-14"
        gd = mk("gap", {s: (lambda rows: [r for r in rows if r["date"] != gap_day])
                        for s in ("SPY", "QQQ", "IWM")})
        rc1, out1 = _run_main(["--cache", gd] + base_args)
        check(rc1 == EXIT_REFUSED and "interior session gap" in out1,
              f"interior-gap guard refuses a missing {gap_day} session (exit {rc1})")
        rc2, out2 = _run_main(["--cache", gd, "--allow-session-gaps"] + base_args)
        check(rc2 == EXIT_OK and "ALLOWED by --allow-session-gaps" in out2
              and "ETF session gaps vs NYSE calendar ALLOWED" in out2,
              f"--allow-session-gaps proceeds, discloses and deducts confidence (exit {rc2})")
        intr = mk("intraday", {s: (lambda rows: rows + [{**rows[-1], "date": "2026-10-30"}])
                               for s in SERIES})
        rc3, out3 = _run_main(["--cache", intr, "--now", "2026-10-30T10:00"]
                              + (["--fred-vix", fred_vix] if fred_vix else []))
        check(rc3 == EXIT_OK and "ASOF: 2026-10-28 close" in out3
              and "intraday rule excluded" in out3,
              f"current-day row dated 2026-10-30 excluded at 10:00 CT; as-of 2026-10-28 (exit {rc3})")
        sd = mk("seam", {"SPY": lambda rows: [{**r, "close": f"{float(r['close']) * 1.0001:.6f}"}
                                              if r["date"] == SEED_DATE else r for r in rows]})
        rc4, out4 = _run_main(["--cache", sd] + base_args)
        check(rc4 == EXIT_OK and "seam mismatch" in out4 and "DOES NOT match" in out4,
              f"seam mismatch alone costs confidence and is disclosed (exit {rc4})")
        vd = mk("val", {"SPY": lambda rows: [{**r, "close": f"{float(r['close']) * 1.01:.6f}",
                                              "high": f"{float(r['high']) * 1.01:.6f}"}
                                             if r["date"] == VALIDATION_DATE else r
                                             for r in rows]})
        rc5, out5 = _run_main(["--cache", vd] + base_args)
        pk = out5.split("SUPERVISOR PACKET (COPY/PASTE)\n", 1)[-1].splitlines()
        check(rc5 == EXIT_UNVALIDATED and pk and pk[0].startswith("WARNING: VALIDATION FAILED"),
              f"failed {VALIDATION_DATE} lineage: packet header warns and run exits 3 (exit {rc5})")
        rc6, out6 = _run_main(["--cache", vd, "--allow-unvalidated"] + base_args)
        check(rc6 == EXIT_OK and "WARNING: VALIDATION FAILED" in out6
              and "--allow-unvalidated" in out6,
              f"--allow-unvalidated releases with the warning kept (exit {rc6})")
        jd2 = "2026-10-07"
        jp = mk("jump", {"QQQ": lambda rows: [{**r, "close": f"{float(r['close']) * 0.99:.6f}",
                                               "low": f"{float(r['low']) * 0.99:.6f}"}
                                              if r["date"] == jd2 else r for r in rows]})
        rc9, out9 = _run_main(["--cache", jp] + base_args)
        pk9 = out9.split("SUPERVISOR PACKET (COPY/PASTE)\n", 1)[-1].splitlines()
        check(rc9 == EXIT_OK and pk9[0].startswith("WARNING: ETF/INDEX RATIO CONTINUITY FAILED")
              and "ratio jump(s)" in out9,
              f"planted 1% QQQ/NDX break on {jd2}: packet header warns, confidence deducted")
        dr = mk("drop", {s: (lambda rows: rows + [
            {"date": "2026-10-29", "low": rows[-1]["close"], "high": rows[-1]["close"],
             "close": rows[-1]["close"]}]) for s in SERIES})
        rc7, _ = _run_main(["--cache", dr, "--now", "2026-10-30T10:00"])
        rc8, out8 = _run_main(["--cache", dr, "--now", "2026-10-30T10:00",
                               "--drop-incomplete-final"]
                              + (["--fred-vix", fred_vix] if fred_vix else []))
        check(rc7 == EXIT_REFUSED and rc8 == EXIT_OK and "EXCLUDED" in out8,
              f"synthesized final row refused by default (exit {rc7}), dropped with flag "
              f"(exit {rc8})")

    # 13. Actual-dividend convention (official since 2026-12-12). Sections 1-12 above are the
    # legacy raw-close gates and are unchanged.
    print(f"-- actual-dividend price convention (official since {DIV_APPROVED})")
    # 13a. Synthetic unit test: a raw path built from a known total-return path by paying two
    # dividends must be mapped back onto that path exactly, and the engine on raw + adjustment
    # must equal the engine on the total-return path.
    days = sessions_between(SEED_DATE, "2026-03-31")[:30]
    trp = [700.0 * math.exp(0.0012 * k + 0.004 * math.sin(k)) for k in range(len(days))]
    k1, k2, d1, d2 = 10, 20, 2.5, 1.75
    rawp: list[float] = []
    f1 = f2 = 1.0
    for k, p in enumerate(trp):
        if k == k1:
            f1 = 1.0 - d1 / rawp[k - 1]
        if k == k2:
            f2 = 1.0 - d2 / rawp[k - 1]
        rawp.append(p * (f1 if k >= k1 else 1.0) * (f2 if k >= k2 else 1.0))
    ser_raw, ser_tr = list(zip(days, rawp)), list(zip(days, trp))
    evs = [(days[k1], d1), (days[k2], d2)]
    fn = _div_discrete("SPY", ser_raw, days[-1], evs)
    check(fn(days[k1 - 1], 0) == 0.0 and abs(fn(days[k1], 0) + math.log(f1)) < 1e-15
          and abs(fn(days[k2 - 1], 0) + math.log(f1)) < 1e-15
          and abs(fn(days[-1], 0) + math.log(f1) + math.log(f2)) < 1e-15,
          "synthetic: adjustment is 0 before the first ex-date, -ln(1 - D/P(prev)) from it, and "
          "compounds at the second")
    worst = max(abs(p * math.exp(fn(d, 0)) / t - 1.0) for (d, p), t in zip(ser_raw, trp))
    check(worst < 1e-12, f"synthetic: adjusted raw path reproduces the total-return path (max rel "
                         f"err {worst:.1e})")
    ha = run_engine("SPY", ser_raw, "clean", fn)
    ht = run_engine("SPY", ser_tr, "clean")
    cf = [1.0 / ((f1 if k >= k1 else 1.0) * (f2 if k >= k2 else 1.0)) for k in range(len(days))]
    e_risk = max(max(abs(a["risk_raw"] - t["risk_raw"]), abs(a["risk_smooth"] - t["risk_smooth"]))
                 for a, t in zip(ha, ht))
    e_lv = max(max(abs(a["levels_adj"][r] / t["levels"][r] - 1.0),
                   abs(a["levels"][r] * c / t["levels"][r] - 1.0),
                   abs(a["spot_adj"] / t["spot"] - 1.0), abs(a["vs"][r] - t["vs"][r]))
               for a, t, c in zip(ha, ht, cf) for r in R_LEVELS)
    check(len(ha) == len(ht) == len(days) and e_risk < 1e-12 and e_lv < 1e-12,
          f"synthetic: engine on raw closes + adjustment equals the engine on the total-return path "
          f"(risk err {e_risk:.1e}); adjusted levels match, raw-price equivalent = adjusted / C, "
          f"vs unchanged (rel err {e_lv:.1e})")
    fw = _div_discrete("SPY", ser_raw, days[15], [(SEED_DATE, 9.0), ("2025-12-19", 9.0)] + evs)
    check(abs(fw(days[-1], 0) + math.log(f1)) < 1e-15,
          "synthetic: ex-dates on/before the seed and after the as-of are not applied")
    # 13b. Dividends-file guards (synthetic rows; every case refuses with exit 2 in a run).
    pre = [("SPY", "2025-12-19", "1.000000", "700.00", f"{1 - 1 / 700:.12f}", "synthetic"),
           ("QQQ", "2025-12-22", "0.500000", "600.00", f"{1 - 0.5 / 600:.12f}", "synthetic"),
           ("IWM", "2025-12-16", "0.500000", "250.00", f"{1 - 0.5 / 250:.12f}", "synthetic")]
    pcs = [round(rawp[k1 - 1], 2), round(rawp[k2 - 1], 2)]
    good_rows = pre + [("SPY", days[k], f"{dd:.6f}", f"{pc:.2f}", f"{1 - dd / pc:.12f}", "synthetic")
                       for k, dd, pc in ((k1, d1, pcs[0]), (k2, d2, pcs[1]))]
    thr = days[-1]
    with tempfile.TemporaryDirectory() as tmp:
        def dfile(name, rows):
            p = os.path.join(tmp, name)
            _write_div_csv(p, rows)
            return p

        dv = load_dividends(dfile("good.csv", good_rows), thr)
        syn = {s: ser_raw for s in ETFS}
        fn_g, used_g = actual_div_adjust("SPY", ser_raw, dv, thr)
        check([u["ex"] for u in used_g] == [days[k1], days[k2]]
              and abs(fn_g(thr, 0) - fn(thr, 0)) < 1e-15,
              "dividends file: loads, keeps the two post-seed SPY rows, same adjustment as above")
        bad_pc = [r if r[1] != days[k2] else r[:3] + (f"{pcs[1] + 0.01:.2f}",
                                                         f"{1 - d2 / (pcs[1] + 0.01):.12f}", r[5])
                  for r in good_rows]
        sat = next(d for d in (dt.date.fromisoformat(days[5]) + dt.timedelta(n) for n in range(7))
                   if d.weekday() == 5).isoformat()
        cases = [
            ("prev_close off by a cent", lambda: actual_div_adjust(
                "SPY", ser_raw, load_dividends(dfile("pc.csv", bad_pc), thr), thr)),
            ("ex-date not a cached session", lambda: actual_div_adjust(
                "SPY", ser_raw, load_dividends(dfile("sat.csv", good_rows + [
                    ("SPY", sat, "1.000000", "700.00", f"{1 - 1 / 700:.12f}", "synthetic")]), thr),
                thr)),
            ("factor != 1 - amount/prev_close", lambda: load_dividends(dfile("f.csv", [
                r if r[1] != days[k1] else r[:4] + (f"{float(r[4]) + 1e-9:.12f}", r[5])
                for r in good_rows]), thr)),
            ("duplicate row", lambda: load_dividends(dfile("dup.csv", good_rows + good_rows[-1:]),
                                                     thr)),
            ("no pre-seed row for QQQ", lambda: load_dividends(dfile("cov.csv", [
                r for r in good_rows if r[0] != "QQQ"]), thr)),
            ("row after --dividends-through", lambda: load_dividends(dfile("thr.csv", good_rows),
                                                                    days[k2 - 1])),
            ("malformed ex_date", lambda: load_dividends(dfile("iso.csv", good_rows + [
                ("SPY", days[3].replace("-", "/"), "1.0", "700.00", f"{1 - 1 / 700:.12f}", "x")]),
                thr)),
            ("empty source", lambda: load_dividends(dfile("src.csv", [
                r if r[1] != days[k1] else r[:5] + ("",) for r in good_rows]), thr)),
            ("as-of after --dividends-through", lambda: adjusted_engines(
                {"divs": load_dividends(dfile("asof.csv", pre), days[k1]), "data": syn}, thr)),
        ]
        for name, fn_c in cases:
            check(_refuses(fn_c), f"dividends guard refuses: {name}")

    # 13c. Regression on the self-test cache cut at 2026-10-28 with the dividends actually paid
    # (DIV_FIXTURE) and 13d end-to-end gates.
    if "2026-10-28" in dict(b["data"]["SPY"]) and DIV_PIN is None:
        check(False, "actual-dividend regression pins (DIV_PIN) are not set")
    elif "2026-10-28" in dict(b["data"]["SPY"]):
        with tempfile.TemporaryDirectory() as tmp:
            fx = os.path.join(tmp, "dividends_fixture.csv")
            _write_div_csv(fx, DIV_FIXTURE)
            bd = build(cache, now_ct=now, fred_vix=fred_vix, fred_idx=fred_idx,
                       fred_vix3m=fred_vix3m, dividends=fx, dividends_through=DIV_FIXTURE_THROUGH)
            ad = adjusted_engines(bd, "2026-10-28")
            sa = {s: at(ad["eng"][s], "2026-10-28") for s in ETFS}
            ca = composite(sa)
            c17 = composite({s: at(ad["eng"][s], VALIDATION_DATE) for s in ETFS})
            check(abs(c17 - DIV_PIN["c0917"]) < 5e-7 and abs(ca - DIV_PIN["c1028"]) < 5e-7
                  and score(ca) == DIV_PIN["score"],
                  f"actual dividends: adjusted clean-seed engine {VALIDATION_DATE} {c17:.6f} -> "
                  f"2026-10-28 {ca:.6f}, SCORE {score(ca)} (pinned {DIV_PIN['c0917']:.6f} -> "
                  f"{DIV_PIN['c1028']:.6f}, {DIV_PIN['score']})")
            check(all(abs(sa[s]["risk_smooth"] - DIV_PIN["smooth"][s]) < 5e-7
                      and abs(ad["factor"][s] - DIV_PIN["C"][s]) < 1e-9 for s in ETFS)
                  and [u["ex"] for s in ETFS for u in ad["used"][s]] == DIV_PIN["ex"],
                  "actual dividends at 2026-10-28: " + ", ".join(
                      f"{s} smooth {sa[s]['risk_smooth']:.6f} C {ad['factor'][s]:.9f}" for s in ETFS)
                  + f"; {len(DIV_PIN['ex'])} post-seed ex-dates applied")
            rca = ratio_continuity(bd["data"], "2026-10-28", adj=ad)
            fx_f = {(s, u["ex"]): 1.0 - u["amount"] / dict(bd["data"][s])[u["prev"]]
                    for s in ("SPY", "QQQ") for u in ad["used"][s]}
            ident = [abs((1 + c) * fx_f[(k, d)] - (1 + c_r)) for k in ("SPY", "QQQ")
                     for d, c, c_r in rca[k]["exdiv_adj"]]
            check(rca["ok"] and not rca["SPY"]["exempt"] and not rca["QQQ"]["exempt"]
                  and len(ident) == 2 and max(ident) < 1e-12,
                  "ratio continuity on adjusted closes: no ex-date exemption, every session within "
                  f"{100 * RATIO_JUMP_TOL:.1f}%, ex-date change = raw change / f (" + ", ".join(
                      f"{k} {d} {100 * c:+.3f}% vs raw {100 * c_r:+.3f}%" for k in ("SPY", "QQQ")
                      for d, c, c_r in rca[k]["exdiv_adj"]) + ")")
            conf_r, ded_r = confidence(run_state(b, "2026-10-28"))
            conf_a, ded_a = confidence(run_state(bd, "2026-10-28"))
            legacy_div = [x for x, why in ded_r if why.startswith("raw (non-dividend-adjusted)")]
            check(len(legacy_div) == 1 and conf_a == conf_r + legacy_div[0]
                  and not any(w.startswith("raw (non-dividend-adjusted)") for _, w in ded_a)
                  and any("dividend amounts single-provider" in w for _, w in ded_a),
                  f"confidence: the raw-close deduction ({legacy_div[0] if legacy_div else '?'}) is "
                  f"dropped and nothing new added ({conf_r} legacy -> {conf_a})")
            ea = (["--cache", cache, "--dividends", fx, "--dividends-through",
                   DIV_FIXTURE_THROUGH] + base_args
                  + (["--fred-idx", fred_idx] if fred_idx else [])
                  + (["--fred-vix3m", fred_vix3m] if fred_vix3m else []))
            rcA, outA = _run_main(ea)
            pkA = outA.split("SUPERVISOR PACKET (COPY/PASTE)\n", 1)[-1]
            keys = [f"- {s}_price_at_r{r}_adjusted=" for s in ETFS for r in R_LEVELS]
            check(rcA == EXIT_OK and f"SCORE_0_100: {DIV_PIN['score']}" in pkA
                  and f"CONFIDENCE_0_100: {conf_a}" in pkA
                  and all(k in pkA for k in keys) and "(raw-price equivalent)" in pkA
                  and "Raw-close comparator" in pkA and "Raw-close comparator" in outA.split(
                      "SUPERVISOR PACKET")[0]
                  and "Dividend sensitivity (assumed)" not in outA
                  and "assumed dividend-adjustment offset" not in outA,
                  f"official run with --dividends exits 0: SCORE {DIV_PIN['score']}, confidence "
                  f"{conf_a}, adjusted and raw-price-equivalent r-levels labelled, raw-close "
                  f"comparator replaces the assumed-dividend lines (exit {rcA})")
            rcB, _ = _run_main(["--cache", cache, "--dividends", fx, "--dividends-through",
                                "2026-10-27"] + base_args)
            rcC, _ = _run_main(["--cache", cache, "--dividends", fx] + base_args)
            tam = os.path.join(tmp, "tampered.csv")
            _write_div_csv(tam, [r if r[:2] != ("SPY", "2026-09-18") else
                                 r[:3] + ("762.61", f"{1 - float(r[2]) / 762.61:.12f}", r[5])
                                 for r in DIV_FIXTURE])
            rcD, outD = _run_main(["--cache", cache, "--dividends", tam, "--dividends-through",
                                   DIV_FIXTURE_THROUGH] + base_args)
            check(rcB == EXIT_REFUSED and rcC == EXIT_REFUSED and rcD == EXIT_REFUSED
                  and "prev_close" in outD,
                  f"refused: as-of after --dividends-through (exit {rcB}), --dividends without "
                  f"--dividends-through (exit {rcC}), prev_close one cent off the cache (exit {rcD})")
            rcE, outE = _run_main(ea + ["--extra-close", "2026-10-29:SPY=770,QQQ=700,IWM=250"])
            check(rcE == EXIT_OK and "N/A in the actual-dividend convention" in outE,
                  f"close-only sensitivity after --dividends-through is N/A, not unadjusted (exit {rcE})")
    if dividends:
        dvs = load_dividends(dividends, dividends_through)
        got = {(s, r["ex"]): r["amount"] for s in ETFS for r in dvs["rows"][s]
               if r["ex"] <= DIV_FIXTURE_THROUGH}
        want = {(s, ex): float(a) for s, ex, a, *_ in DIV_FIXTURE}
        check(got.keys() == want.keys() and all(abs(got[k] - want[k]) < 1e-9 for k in want),
              f"--dividends {os.path.basename(dividends)}: its SPY/QQQ/IWM rows through "
              f"{DIV_FIXTURE_THROUGH} equal the pinned fixture ({len(got)} vs {len(want)} rows)")

    print("SELF-TEST PASSED" if fails == 0 else f"SELF-TEST FAILED ({fails})")
    return EXIT_OK if fails == 0 else EXIT_SELFTEST_FAIL


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--cache", required=True, help="directory with SPY/QQQ/IWM/SPX/NDX/VIX.csv")
    ap.add_argument("--asof", help="override as-of date (must be a cached session)")
    ap.add_argument("--fred-vix", help="FRED VIXCLS csv (observation_date,VIXCLS)")
    ap.add_argument("--fred-vix3m", help="FRED VXVCLS csv (observation_date,VXVCLS)")
    ap.add_argument("--fred-idx", help="FRED csv with observation_date,SP500,NASDAQ100 columns")
    ap.add_argument("--drop-incomplete-final", action="store_true",
                    help="drop (and flag) incomplete final rows until the final row is clean")
    ap.add_argument("--allow-session-gaps", action="store_true",
                    help="proceed despite ETF interior NYSE-session gaps (disclosed, deducted)")
    ap.add_argument("--allow-unvalidated", action="store_true",
                    help="exit 0 even if the 2026-09-17 lineage validation fails (banner kept)")
    ap.add_argument("--now", help="America/Chicago wall clock YYYY-MM-DDTHH:MM")
    ap.add_argument("--extra-close", help="sensitivity only: DATE:SPY=x,QQQ=y,IWM=z close-only row")
    ap.add_argument("--dividends",
                    help="tools/dividends.py CSV of the dividends actually paid (symbol,ex_date,"
                         "amount,prev_close,factor,source): the OFFICIAL price convention since "
                         "2026-12-12; without it the legacy raw-close mode runs")
    ap.add_argument("--dividends-through",
                    help="last session covered by --dividends (the last row of the bars it was "
                         "built from); required with --dividends")
    ap.add_argument("--self-test", action="store_true")
    a = ap.parse_args(argv)
    try:
        if bool(a.dividends) != bool(a.dividends_through):
            raise Refuse("--dividends and --dividends-through go together: give the tools/"
                         "dividends.py CSV and the last session of the bars it was built from")
        if a.self_test:
            return self_test(a.cache, a.fred_vix, a.fred_idx, a.fred_vix3m, a.dividends,
                             a.dividends_through)
        extra = None
        if a.extra_close:
            d, kv = a.extra_close.split(":", 1)
            extra = (d, {k: float(v) for k, v in (p.split("=") for p in kv.split(","))})
        now = dt.datetime.fromisoformat(a.now) if a.now else None
        b = build(a.cache, a.drop_incomplete_final, a.fred_vix, a.fred_vix3m, now,
                  a.allow_session_gaps, a.fred_idx, a.dividends, a.dividends_through)
        text, rs = report(b, a.asof, extra, a.allow_unvalidated)
    except Refuse as e:
        print(f"STOP: {e}", file=sys.stderr)
        return EXIT_REFUSED
    print(text)
    if not rs["val"]["ok"] and not a.allow_unvalidated:
        print(f"STOP: {VALIDATION_DATE} lineage validation FAILED; packet is not releasable. "
              "Rerun with --allow-unvalidated to release it with the warning.", file=sys.stderr)
        return EXIT_UNVALIDATED
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
