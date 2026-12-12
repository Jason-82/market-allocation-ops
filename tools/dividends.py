#!/usr/bin/env python3
"""Actual-dividend events from split-adjusted and split+dividend-adjusted daily bars.

Reads caches of the same symbols in the repo's price-cache format (DIR/<SYM>.csv, header
date,low,high,close), all built from one Robinhood fetch:

  --split DIR   adjustment_type 'split' bars (split-adjusted, NOT dividend-adjusted): S(t)
  --all DIR     adjustment_type 'all' bars (split + dividend adjusted):                A(t)
  --none DIR    optional: adjustment_type 'none' bars (unadjusted):                    N(t)
  --issuer CSV  optional: the issuers' distributions as paid (symbol,ex_date,amount,source)

and derives every ex-dividend event inside the window, one CSV row each:

  symbol,ex_date,amount,prev_close,factor,source

  ex_date     the first session on which the provider no longer adjusts for the dividend (the
              first row of the new segment, see Method)
  amount      the dividend D per CURRENT (split-adjusted) share
  prev_close  S(e-1), the split-adjusted close of the row (session) before ex_date
  factor      f = 1 - D / S(e-1): the multiplicative total-return factor for closes before
              ex_date (CRSP convention). A forward total-return series adds -ln(f) at ex_date.
  source      ';'-joined provenance: '<label>:<convention>-step' for the provider amount, plus
              '<issuer>:confirmed' when the issuer's amount agrees, or, when the provider did not
              split-adjust a pre-split dividend, '<issuer>:as-paid-<X>/<k>-split' first (the
              amount is then the issuer's as-paid X divided by the split factor k).

Method
------
A provider can apply dividends to history in two ways. The tool tests both on every symbol.

  ratio  (multiplicative)  A(t) = S(t) * prod_{e > t} f_e. The ratio r(t) = A(t)/S(t) is constant
                           between events and steps up (towards 1) at each ex-date:
                               f = r(e-1) / r(e),   D = S(e-1) * (1 - f).
  offset (additive)        A(t) = S(t) - sum_{e > t} D_e, the same offset on low, high and close.
                           The gap g(t) = S(t) - A(t) is constant between events and steps down
                           (towards 0) at each ex-date:
                               D = g(e-1) - g(e),   f = 1 - D / S(e-1).

Robinhood uses the OFFSET convention. Checked 2026-12-12 on SPY QQQ IWM RSP XLY XLP SPHB SPLV over
2025-09-02..2026-12-11: g(t) is identical to the last published decimal on every row between two
events and is the same on open, low, high and close, while r(t) drifts with the price between
events. On offset data the ratio step r(e-1)/r(e) equals 1 - D/S(e-1) only for the LAST event in
the window, where r(e) = 1. For earlier events the later dividends still inside r bias it, so the
tool never takes amounts from the ratio step when the data follow the offset convention.

For each convention the rows are cut into segments on which the model reproduces A from S within
TOL price units (default 0.000002, two units in the sixth decimal: Robinhood publishes adjusted
prices to six decimals). A step to a new segment is an event. A convention FITS when every step is
a positive dividend (going forward in time, r steps up and g steps down) and low and high carry
the same adjustment as close on every row. If exactly one convention fits, the tool uses it. If
both fit with the same events, the amounts must agree within 2*TOL. Anything else is an anomaly.

Splits (--none). q(t) = N(t)/S(t) is the cumulative split factor after t: constant between splits,
1 on the last row. Each change is a split effective on the later row. In the one split of the
2026-12-12 sample, Robinhood's 'all' series subtracted a pre-split dividend AS PAID (per pre-split
share) from split-adjusted prices: XLY split 2-for-1 effective 2025-12-05, and its 2025-09-22 step
is 0.425455, the as-paid amount (SSGA), not 0.2127275 per current share. The provider step of any
event before a split in the window is
therefore refused unless the issuer's as-paid amount resolves it: provider = as-paid / k means the
provider adjusted (confirmed); provider = as-paid with k != 1 means it did not (the row uses
as-paid / k); anything else is an anomaly. Without --none, splits are not checked (noted), and
--issuer is refused, because as-paid amounts cannot be converted to current shares without k.

Issuer (--issuer). Every issuer row strictly inside the window must match a provider event on the
same ex-date, with amount = as-paid / q(e) within TOL, and every provider event between the
symbol's first and last issuer ex-date must have an issuer row. Amounts as paid are the full
per-share distribution (income plus capital gains).

Checks. Any failure is an ANOMALY: the tool reports it, writes no CSV and exits 2. It never
guesses.
  * The caches hold the same dates, and every value is positive.
  * The adjustment is constant between events within TOL, every step is a positive dividend, and
    low and high match close. A step that the model cannot fit is never smoothed over.
  * The final segment carries no adjustment (r = 1, g = 0). A residual means a dividend whose
    ex-date falls after the last cached row, and these data cannot date it.
  * The row before each ex-date is the immediately preceding NYSE session. A missing session next
    to a step makes the ex-date ambiguous.
  * No two events of one symbol fall within MIN_GAP sessions (default 5). The 2026-12-12 task set
    this for quarterly payers. It is applied to monthly payers too, whose ex-dates are about 21
    sessions apart. A symbol may also step on at most max(4, rows/15) rows, so an adjustment that
    drifts a little every day is refused as drift rather than read as hundreds of dividends.
  * D / S(e-1) <= MAX_EVENT_YIELD (default 5%) for every event.
  * With --none: splits are simple factors, the last row has factor 1, no split falls on an
    ex-date, and every pre-split event is resolved by an issuer row.
  * With --issuer: the two sources agree as described above.
Notes (reported, not refused): a symbol present in only one directory; calendar gaps away from
events; splits found; symbols without issuer rows; and, for a symbol whose payment frequency is
known (FREQUENCY, --frequency), a spacing longer than 1.5x the nominal interval, which may mean a
missed distribution. This includes the stretch from the window start to the first event and from
the last event to the window end.

Limits
------
  * Rounding. Robinhood publishes adjusted prices to six decimals. Offset-convention amounts are
    exact to that precision, being the difference of two published offsets. Ratio-convention
    amounts carry about +/-2e-6 per share. Factors are printed to 12 decimals.
  * Single provider. Without --issuer, amounts and ex-dates are what Robinhood applied, and a
    provider error that keeps the series self-consistent (a wrong amount, a wrong ex-date, a
    missed distribution, an unadjusted pre-split dividend when --none is absent) passes every
    check; only a missed distribution can show, as a frequency note. Robinhood does not say which
    distribution types (income, capital gains, return of capital) it adjusts for.
  * Window. An ex-date on the first cached row is invisible, because there is no prior close. One
    after the last cached row shows up only as a residual, which is refused. Start the caches at
    least one session before the earliest ex-date needed.
  * One fetch. The 'all' history is re-based each time a new dividend goes ex, so the caches must
    come from one fetch window with no ex-date in between. A mismatch shows up as a residual or a
    non-constant adjustment and is refused.
  * The latest daily bar may not carry the official close (confirm with get_equity_quotes). It
    affects an event only when it is the ex-date or the session before it.

Usage
    python3 tools/dividends.py --split DIR --all DIR [--none DIR] [--issuer CSV]
        [--symbols SPY,QQQ] [--out CSV] [--report JSON] [--source-label TEXT]
        [--frequency SYM=quarterly|monthly|semiannual|annual|unknown ...]
        [--tol 0.000002] [--min-gap 5] [--max-event-yield 0.05]
    python3 tools/dividends.py --self-test

Exit codes: 0 events derived (and written with --out); self-test passed. 1 self-test failed.
2 refused: anomalies, unreadable input, or a usage error.

Stdlib only. Decision support only; not financial advice.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import random
import sys
import tempfile
from decimal import Decimal, InvalidOperation, getcontext
from fractions import Fraction

getcontext().prec = 40

OUT_HEADER = ["symbol", "ex_date", "amount", "prev_close", "factor", "source"]
CACHE_HEADER = ["date", "low", "high", "close"]
ISSUER_HEADER = ["symbol", "ex_date", "amount", "source"]
TOL = Decimal("0.000002")
MIN_GAP = 5
MAX_EVENT_YIELD = Decimal("0.05")
AMOUNT_MIN_DP = 6
CORRECTED_DP = 12
FACTOR_DP = 12
DEFAULT_SOURCE = "robinhood-split-vs-all"
MODELS = ("offset", "ratio")
MODEL_LABEL = {"offset": "offset-step", "ratio": "ratio-step"}

# Distribution frequency as the issuers state it (checked 2026-12-12 against the 2025-09..2026-12
# Robinhood data: 5 events for each quarterly payer, 15 for SPLV). Used only for notes.
FREQUENCY = {"SPY": "quarterly", "QQQ": "quarterly", "IWM": "quarterly", "RSP": "quarterly",
             "XLY": "quarterly", "XLP": "quarterly", "SPHB": "quarterly", "SPLV": "monthly"}
NOMINAL_SESSIONS = {"monthly": 21, "quarterly": 63, "semiannual": 126, "annual": 252}
LONG_SPACING_MULT = Decimal("1.5")

EXIT_OK, EXIT_SELFTEST_FAIL, EXIT_REFUSED = 0, 1, 2


class Refuse(Exception):
    """Unreadable input or a usage error (exit 2)."""


# ---------------------------------------------------------------------------------------
# NYSE session calendar (same rules and special closures as tools/quant_risk.py)
# ---------------------------------------------------------------------------------------

NYSE_SPECIAL_CLOSURES = {"2001-09-11", "2001-09-12", "2001-09-13", "2001-09-14", "2004-06-11",
                         "2007-01-02", "2012-10-29", "2012-10-30", "2018-12-05", "2025-01-09"}
# Published full-day closures, pinned by the self-test.
NYSE_HOLIDAYS_2025 = {"2025-01-01", "2025-01-09", "2025-01-20", "2025-02-17", "2025-04-18",
                      "2025-05-26", "2025-06-19", "2025-07-04", "2025-09-01", "2025-11-27",
                      "2025-12-25"}
NYSE_HOLIDAYS_2026 = {"2026-01-01", "2026-01-19", "2026-02-16", "2026-04-03", "2026-05-25",
                      "2026-06-19", "2026-07-03", "2026-09-07", "2026-11-26", "2026-12-25"}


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
    """NYSE sessions in [a, b], inclusive."""
    d, end, out = dt.date.fromisoformat(a), dt.date.fromisoformat(b), []
    while d <= end:
        if is_session(d):
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


# ---------------------------------------------------------------------------------------
# Input
# ---------------------------------------------------------------------------------------

def _decimals(s: str) -> int:
    return len(s.split(".", 1)[1]) if "." in s else 0


def read_cache(path: str) -> list[tuple[str, Decimal, Decimal, Decimal, str]]:
    """Rows (date, low, high, close, close_text) in date order. Refuses a malformed file."""
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            rd = csv.reader(fh)
            hdr = next(rd, None)
            if hdr != CACHE_HEADER:
                raise Refuse(f"{path}: header {hdr!r}, expected {','.join(CACHE_HEADER)}")
            rows, last = [], ""
            for ln, r in enumerate(rd, 2):
                if not r:
                    continue
                if len(r) != 4:
                    raise Refuse(f"{path}:{ln}: expected 4 fields, got {len(r)}")
                d = r[0].strip()
                try:
                    dt.date.fromisoformat(d)
                    lo, hi, c = (Decimal(x.strip()) for x in r[1:4])
                except (ValueError, InvalidOperation):
                    raise Refuse(f"{path}:{ln}: unparseable row {r!r}") from None
                if d <= last:
                    raise Refuse(f"{path}:{ln}: date {d} not after {last}")
                if not (lo.is_finite() and hi.is_finite() and c.is_finite()) or min(lo, hi, c) <= 0:
                    raise Refuse(f"{path}:{ln}: non-positive or non-finite value {r!r}")
                rows.append((d, lo, hi, c, r[3].strip()))
                last = d
    except OSError as e:
        raise Refuse(f"{path}: {e}") from None
    if len(rows) < 2:
        raise Refuse(f"{path}: fewer than 2 rows")
    return rows


def read_issuer(path: str) -> dict[str, list[tuple[str, Decimal, str]]]:
    """Issuer distributions as paid: {symbol: [(ex_date, amount, source), ...]}."""
    out: dict[str, list[tuple[str, Decimal, str]]] = {}
    seen = set()
    try:
        with open(path, newline="", encoding="utf-8") as fh:
            rd = csv.reader(fh)
            hdr = next(rd, None)
            if hdr != ISSUER_HEADER:
                raise Refuse(f"{path}: header {hdr!r}, expected {','.join(ISSUER_HEADER)}")
            for ln, r in enumerate(rd, 2):
                if not r:
                    continue
                if len(r) != 4:
                    raise Refuse(f"{path}:{ln}: expected 4 fields, got {len(r)}")
                sym, ex, amt, src = (x.strip() for x in r)
                try:
                    dt.date.fromisoformat(ex)
                    a = Decimal(amt)
                except (ValueError, InvalidOperation):
                    raise Refuse(f"{path}:{ln}: unparseable row {r!r}") from None
                if not a.is_finite() or a <= 0 or not sym or not src or ";" in src:
                    raise Refuse(f"{path}:{ln}: need a positive amount and a source without ';' {r!r}")
                if (sym.upper(), ex) in seen:
                    raise Refuse(f"{path}:{ln}: duplicate {sym} {ex}")
                seen.add((sym.upper(), ex))
                out.setdefault(sym.upper(), []).append((ex, a, src))
    except OSError as e:
        raise Refuse(f"{path}: {e}") from None
    return {k: sorted(v) for k, v in out.items()}


# ---------------------------------------------------------------------------------------
# Derivation
# ---------------------------------------------------------------------------------------

def _q6(d) -> str:
    """Display form for messages (6 dp); never used for output values."""
    return format(Decimal(d).quantize(Decimal("0.000001")), "f")


def _param(model: str, s: Decimal, a: Decimal) -> Decimal:
    return s - a if model == "offset" else a / s


def _pred(model: str, s: Decimal, p: Decimal) -> Decimal:
    return s - p if model == "offset" else s * p


def fit(model: str, rs: list, ra: list, tol: Decimal) -> dict:
    """Segment the rows under one convention and derive its events (no plausibility checks)."""
    n = len(rs)
    S = [r[3] for r in rs]
    A = [r[3] for r in ra]
    segs, start, p = [], 0, _param(model, S[0], A[0])
    for i in range(1, n):
        if abs(A[i] - _pred(model, S[i], p)) > tol:
            segs.append((start, i - 1, p))
            start, p = i, _param(model, S[i], A[i])
    segs.append((start, n - 1, p))
    seg_info = []
    for a_, b_, p_ in segs:
        dev = max(abs(A[i] - _pred(model, S[i], p_)) for i in range(a_, b_ + 1))
        seg_info.append({"first": rs[a_][0], "last": rs[b_][0], "rows": b_ - a_ + 1,
                         "param": p_, "max_dev": dev})
    events, bad_steps = [], []
    for a_, _, _ in segs[1:]:
        e, q = a_, a_ - 1
        g_q, g_e = S[q] - A[q], S[e] - A[e]
        r_q, r_e = A[q] / S[q], A[e] / S[e]
        if model == "offset":
            amount = g_q - g_e
            factor = 1 - amount / S[q]
        else:
            factor = r_q / r_e
            amount = S[q] * (1 - factor)
        ratio_f = r_q / r_e
        ev = {"i": e, "ex_date": rs[e][0], "prev_date": rs[q][0], "prev_close": S[q],
              "prev_close_text": rs[q][4], "amount": amount, "factor": factor,
              "diag_offset_amount": g_q - g_e, "diag_ratio_factor": ratio_f,
              "diag_ratio_amount": S[q] * (1 - ratio_f)}
        events.append(ev)
        if not amount > 0 or not (0 < factor < 1):
            bad_steps.append(ev)
    lh_bad = []
    for i in range(n):
        p_i = _param(model, S[i], A[i])
        for k, name in ((1, "low"), (2, "high")):
            if abs(ra[i][k] - _pred(model, rs[i][k], p_i)) > tol:
                lh_bad.append((rs[i][0], name, rs[i][k], ra[i][k], p_i))
    last = segs[-1][2]
    residual = last if model == "offset" else (1 - last) * S[-1]
    return {"model": model, "segments": seg_info, "events": events, "bad_steps": bad_steps,
            "low_high_mismatch": lh_bad, "residual": residual,
            "fits": not bad_steps and not lh_bad}


def _same_events(f1: dict, f2: dict, tol: Decimal) -> bool:
    e1, e2 = f1["events"], f2["events"]
    return len(e1) == len(e2) and all(
        x["ex_date"] == y["ex_date"] and abs(x["amount"] - y["amount"]) <= 2 * tol
        for x, y in zip(e1, e2))


def derive(sym: str, rs: list, ra: list, *, tol: Decimal = TOL, min_gap: int = MIN_GAP,
           max_yield: Decimal = MAX_EVENT_YIELD, frequency: str | None = None) -> dict:
    """Derive one symbol's provider events. Returns {'events', 'model', 'anomalies', 'notes', ...}."""
    res: dict = {"symbol": sym, "rows": len(rs), "first": rs[0][0], "last": rs[-1][0],
                 "frequency": frequency or "unknown", "anomalies": [], "notes": [], "events": [],
                 "model": None, "fits": {}, "splits": None}
    an, nt = res["anomalies"], res["notes"]
    ds, da = [r[0] for r in rs], [r[0] for r in ra]
    if ds != da:
        only_s, only_a = sorted(set(ds) - set(da)), sorted(set(da) - set(ds))
        an.append(f"split and all caches hold different dates (only split: {only_s[:8]}"
                  f"{'...' if len(only_s) > 8 else ''}; only all: {only_a[:8]}"
                  f"{'...' if len(only_a) > 8 else ''}); cannot pair rows")
        return res
    res["provider_dp"] = max(_decimals(r[4]) for r in ra)
    fits = {m: fit(m, rs, ra, tol) for m in MODELS}
    res["fits"] = fits
    ok = [m for m in MODELS if fits[m]["fits"]]
    if len(ok) == 2 and not _same_events(fits["offset"], fits["ratio"], tol):
        an.append("both conventions fit but give different events "
                  f"(offset {[(e['ex_date'], _q6(e['amount'])) for e in fits['offset']['events']]}, "
                  f"ratio {[(e['ex_date'], _q6(e['amount'])) for e in fits['ratio']['events']]}); "
                  "convention ambiguous")
        return res
    if not ok:
        for m in MODELS:
            f = fits[m]
            bs = [(e["ex_date"], _q6(e["amount"])) for e in f["bad_steps"][:4]]
            lh = [(d, k) for d, k, *_ in f["low_high_mismatch"][:4]]
            an.append(f"{m} convention does not fit: {len(f['events'])} steps, {len(f['bad_steps'])} "
                      f"non-positive (first {bs}), {len(f['low_high_mismatch'])} low/high mismatches "
                      f"(first {lh})")
        an.append("no adjustment convention fits: the adjustment is not constant between "
                  "positive dividend steps")
        return res
    model = "offset" if "offset" in ok else "ratio"
    if len(ok) == 2:
        nt.append("both conventions fit with identical events (no events, or no price movement "
                  "inside the segments); offset amounts used")
    f = fits[model]
    res["model"] = model
    res["segments"] = f["segments"]
    if abs(f["residual"]) > tol:
        an.append(f"final segment ({f['segments'][-1]['first']}..{f['segments'][-1]['last']}) still "
                  f"carries an adjustment of {_q6(f['residual'])} per share: a dividend with an ex-date "
                  "after the last cached row; it cannot be dated from these data")
    events = f["events"]
    if len(events) > max(4, len(rs) // 15):
        an.append(f"the adjustment steps on {len(events)} of {len(rs)} rows: more steps than discrete "
                  "dividends paid monthly or less often can explain (drift or provider noise)")
    # Calendar: the row before each ex-date must be the immediately preceding NYSE session.
    cal = sessions_between(ds[0], ds[-1])
    cal_set, have = set(cal), set(ds)
    missing = [d for d in cal if d not in have]
    extra = [d for d in ds if d not in cal_set]
    flagged = set()
    for ev in events:
        between = sessions_between(ev["prev_date"], ev["ex_date"])
        if between != [ev["prev_date"], ev["ex_date"]]:
            gap = [d for d in between if d not in (ev["prev_date"], ev["ex_date"])]
            an.append(f"ex-date {ev['ex_date']} ambiguous: the row before it is {ev['prev_date']}"
                      + (f", sessions missing in between {gap}" if gap else "")
                      + ("" if ev["prev_date"] in cal_set else ", which is not an NYSE session"))
            flagged |= set(gap) | {ev["prev_date"]}
        if ev["ex_date"] not in cal_set:
            an.append(f"ex-date {ev['ex_date']} is not an NYSE session")
            flagged.add(ev["ex_date"])
        y = ev["amount"] / ev["prev_close"]
        ev["yield"] = y
        if y > max_yield:
            an.append(f"ex-date {ev['ex_date']}: amount {_q6(ev['amount'])} is {y:.4%} of the prior "
                      f"close (> {max_yield:.2%}); implausible for a cash dividend")
    rest_m, rest_x = [d for d in missing if d not in flagged], [d for d in extra if d not in flagged]
    if rest_m or rest_x:
        nt.append(f"calendar gaps away from events: missing sessions {rest_m[:10]}"
                  f"{'...' if len(rest_m) > 10 else ''}; non-session rows {rest_x[:10]}")
    # Spacing between events, in NYSE sessions.
    close_pairs = []
    for a, b in zip(events, events[1:]):
        k = len(sessions_between(a["ex_date"], b["ex_date"])) - 1
        b["sessions_since_prev_event"] = k
        if k <= min_gap:
            close_pairs.append((a["ex_date"], b["ex_date"], k))
    if 0 < len(close_pairs) <= 3:
        for a, b, k in close_pairs:
            an.append(f"events {a} and {b} are {k} sessions apart (<= {min_gap}): two distributions "
                      f"this close are not a normal {res['frequency']} pattern")
    elif close_pairs:
        an.append(f"{len(close_pairs)} pairs of events within {min_gap} sessions of each other "
                  f"(first {close_pairs[:3]}): not a normal {res['frequency']} pattern")
    # Completeness notes for a known frequency.
    nom = NOMINAL_SESSIONS.get(res["frequency"])
    if nom is None:
        nt.append(f"payment frequency unknown for {sym}: completeness not checked")
    else:
        lim = int(LONG_SPACING_MULT * nom)
        points = [("window start", ds[0])] + [(e["ex_date"], e["ex_date"]) for e in events] \
            + [("window end", ds[-1])]
        for (la, a), (lb, b) in zip(points, points[1:]):
            k = len(sessions_between(a, b)) - 1
            if k > lim:
                nt.append(f"{k} sessions between {la} and {lb} (> {lim} for a {res['frequency']} "
                          "payer): possible missed distribution")
    if not events:
        nt.append("no dividend events in the window")
    for ev in events:
        ev.update({"final_amount": ev["amount"], "final_factor": ev["factor"], "status": "provider",
                   "split_factor": None, "issuer_source": None, "as_paid": None})
    res["events"] = events
    return res


def detect_splits(rs: list, rn: list, tol: Decimal) -> dict:
    """Splits inside the window from unadjusted (rn) and split-adjusted (rs) rows."""
    out: dict = {"splits": [], "runs": [], "q": None, "anomalies": []}
    if [r[0] for r in rs] != [r[0] for r in rn]:
        out["anomalies"].append("split and unadjusted caches hold different dates; splits not checkable")
        return out
    n = len(rs)
    runs, start, q = [], 0, rn[0][3] / rs[0][3]
    for i in range(1, n):
        if abs(rn[i][3] - rs[i][3] * q) > tol * max(Decimal(1), q):
            runs.append((start, i - 1, q))
            start, q = i, rn[i][3] / rs[i][3]
    runs.append((start, n - 1, q))
    qs: list = [None] * n
    for a, b, q in runs:
        fr = Fraction(q).limit_denominator(1000)
        qd = Decimal(fr.numerator) / Decimal(fr.denominator)
        bad = sorted({rs[i][0] for i in range(a, b + 1) for k in (1, 2, 3)
                      if abs(rn[i][k] - rs[i][k] * qd) > tol * max(Decimal(1), qd)})
        if bad:
            out["anomalies"].append(f"unadjusted/split ratio on {rs[a][0]}..{rs[b][0]} is not a simple "
                                    f"split factor (about {_q6(q)}); rows off: {bad[:4]}")
        out["runs"].append({"first": rs[a][0], "last": rs[b][0], "rows": b - a + 1, "factor": str(fr)})
        for i in range(a, b + 1):
            qs[i] = fr
    if qs[-1] != 1:
        out["anomalies"].append(f"unadjusted and split caches differ on the last row (factor {qs[-1]}): "
                                "a split after the window or caches from different fetches")
    for (_, b1, _), (a2, _, _) in zip(runs, runs[1:]):
        out["splits"].append({"effective": rs[a2][0], "ratio": str(qs[b1] / qs[a2])})
    out["q"] = qs
    return out


def apply_splits(res: dict, info: dict) -> None:
    """Attach split factors to the events; refuse pre-split events until an issuer row resolves them."""
    res["splits"] = {k: v for k, v in info.items() if k != "q"}
    res["anomalies"].extend(info["anomalies"])
    if info["q"] is None:
        return
    res["split_checked"] = True
    for s in info["splits"]:
        res["notes"].append(f"split {s['ratio']}-for-1 effective {s['effective']} "
                            "(unadjusted vs split-adjusted bars)")
    for ev in res["events"]:
        qe, qp = info["q"][ev["i"]], info["q"][ev["i"] - 1]
        ev["split_factor"] = qe
        if qe != qp:
            res["anomalies"].append(f"ex-date {ev['ex_date']} is also a split date: per-share units of "
                                    "the dividend are ambiguous")
        elif qe != 1:
            ev["status"] = "pre-split-unresolved"


def reconcile_issuer(res: dict, rows: list[tuple[str, Decimal, str]] | None, tol: Decimal) -> None:
    """Check provider events against the issuer's as-paid distributions (see module docstring)."""
    an, nt = res["anomalies"], res["notes"]
    events = res["events"]
    if rows is None:
        pass
    elif not rows:
        nt.append("no issuer rows for this symbol: amounts are single-provider")
    elif not res.get("split_checked"):
        an.append("issuer rows supplied but splits were not checked for this symbol (no usable "
                  "unadjusted cache): as-paid amounts cannot be converted to current shares")
    else:
        inside = [r for r in rows if res["first"] < r[0] <= res["last"]]
        if len(inside) < len(rows):
            nt.append(f"{len(rows) - len(inside)} issuer rows outside the window "
                      f"({res['first']} exclusive .. {res['last']}) ignored")
        by_date = {ev["ex_date"]: ev for ev in events}
        cmp_tol = tol if res["model"] == "offset" else 2 * tol
        for ex, paid, src in inside:
            ev = by_date.get(ex)
            if ev is None:
                near = [e["ex_date"] for e in events
                        if len(sessions_between(min(e["ex_date"], ex), max(e["ex_date"], ex))) <= 6]
                an.append(f"issuer distribution {ex} {paid} ({src}) has no provider step on that date"
                          + (f"; provider events nearby {near}" if near else ""))
                continue
            k = ev["split_factor"] if ev["split_factor"] is not None else Fraction(1)
            expected = paid * Decimal(k.denominator) / Decimal(k.numerator)
            ev["as_paid"], ev["issuer_source"] = paid, src
            if abs(ev["amount"] - expected) <= cmp_tol:
                ev["status"] = "confirmed"
            elif k != 1 and abs(ev["amount"] - paid) <= cmp_tol:
                ev["status"] = "corrected"
                ev["final_amount"] = expected
                ev["final_factor"] = 1 - expected / ev["prev_close"]
            else:
                an.append(f"ex-date {ev['ex_date']}: provider amount {_q6(ev['amount'])} differs from the "
                          f"issuer's {_q6(expected)} per current share (as paid {paid}, split factor {k}; "
                          f"{src})")
        lo, hi = rows[0][0], rows[-1][0]
        paid_dates = {r[0] for r in rows}
        for ev in events:
            if lo <= ev["ex_date"] <= hi and ev["ex_date"] not in paid_dates:
                an.append(f"provider event {ev['ex_date']} {_q6(ev['amount'])} has no issuer row "
                          f"(issuer rows {lo}..{hi})")
    for ev in events:
        if ev["status"] == "pre-split-unresolved":
            an.append(f"ex-date {ev['ex_date']} precedes a split in the window (factor {ev['split_factor']}): "
                      f"the provider step {_q6(ev['amount'])} is per current share only if the provider "
                      "split-adjusted the dividend, which these data cannot show (Robinhood did not for "
                      "XLY 2025-09-22); supply the issuer's as-paid amount with --issuer")


# ---------------------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------------------

def fmt_amount(d: Decimal, model: str, provider_dp: int, corrected: bool = False) -> str:
    """Offset amounts are exact (kept to at least 6 dp, never rounded); ratio amounts are
    rounded to the provider's published precision (at least 6 dp); split-corrected amounts are
    as-paid / k, exact up to 12 dp."""
    places = max(AMOUNT_MIN_DP, provider_dp)
    if corrected:
        d = d.quantize(Decimal(1).scaleb(-CORRECTED_DP))
    if model == "offset" or corrected:
        t = d.normalize()
        if -t.as_tuple().exponent < places:
            t = t.quantize(Decimal(1).scaleb(-places))
        return format(t, "f")
    return format(d.quantize(Decimal(1).scaleb(-places)), "f")


def fmt_factor(f: Decimal) -> str:
    return format(f.quantize(Decimal(1).scaleb(-FACTOR_DP)), "f")


def source_text(ev: dict, model: str, label: str) -> str:
    base = f"{label}:{MODEL_LABEL[model]}"
    if ev["status"] == "confirmed":
        return f"{base};{ev['issuer_source']}:confirmed"
    if ev["status"] == "corrected":
        return (f"{ev['issuer_source']}:as-paid-{ev['as_paid']}/{ev['split_factor']}-split;"
                f"{base}-not-split-adjusted")
    return base


def csv_rows(results: list[dict], source_label: str) -> list[list[str]]:
    out = []
    for r in results:
        for ev in r["events"]:
            out.append([r["symbol"], ev["ex_date"],
                        fmt_amount(ev["final_amount"], r["model"], r["provider_dp"],
                                   ev["status"] == "corrected"),
                        ev["prev_close_text"], fmt_factor(ev["final_factor"]),
                        source_text(ev, r["model"], source_label)])
    return out


def write_csv(path: str, rows: list[list[str]]) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, lineterminator="\n")
        w.writerow(OUT_HEADER)
        w.writerows(rows)


def read_events(path: str) -> list[dict]:
    """Read a dividends CSV written by this tool (for consumers and the self-test)."""
    with open(path, newline="", encoding="utf-8") as fh:
        rd = csv.reader(fh)
        if next(rd, None) != OUT_HEADER:
            raise Refuse(f"{path}: header is not {','.join(OUT_HEADER)}")
        return [{"symbol": r[0], "ex_date": r[1], "amount": Decimal(r[2]),
                 "prev_close": Decimal(r[3]), "factor": Decimal(r[4]), "source": r[5]}
                for r in rd if r]


def _jsonable(x):
    if isinstance(x, (Decimal, Fraction)):
        return str(x)
    if isinstance(x, dict):
        return {k: _jsonable(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_jsonable(v) for v in x]
    return x


def report_dict(results: list[dict], params: dict, extra_notes: list[str]) -> dict:
    out = {"params": params, "notes": extra_notes, "symbols": {}}
    for r in results:
        rr = {k: v for k, v in r.items() if k not in ("fits", "events")}
        rr["fits"] = {m: {"fits": f["fits"], "steps": len(f["events"]),
                          "non_positive_steps": [(e["ex_date"], e["amount"]) for e in f["bad_steps"]],
                          "low_high_mismatches": len(f["low_high_mismatch"]),
                          "residual": f["residual"], "segments": len(f["segments"])}
                      for m, f in r.get("fits", {}).items()}
        rr["events"] = [{k: v for k, v in ev.items() if k != "i"} for ev in r["events"]]
        out["symbols"][r["symbol"]] = rr
    out["anomalies_total"] = sum(len(r["anomalies"]) for r in results)
    return _jsonable(out)


def summary_lines(results: list[dict]) -> list[str]:
    out = []
    for r in results:
        head = (f"{r['symbol']:5s} {r['first']}..{r['last']} rows {r['rows']} | convention "
                f"{r['model'] or 'NONE'} | {len(r['events'])} events | frequency {r['frequency']}")
        if r.get("fits"):
            head += " | fit offset=" + ("yes" if r["fits"]["offset"]["fits"] else "no") + \
                    " ratio=" + ("yes" if r["fits"]["ratio"]["fits"] else "no")
        out.append(head)
        for ev in r["events"]:
            sp = ev.get("sessions_since_prev_event")
            amt = fmt_amount(ev["final_amount"], r["model"], r["provider_dp"], ev["status"] == "corrected")
            extra = "" if ev["status"] != "corrected" else f" (provider step {_q6(ev['amount'])})"
            out.append(f"      {ev['ex_date']}  amount {amt:>10s}  prev_close {ev['prev_close_text']:>10s}"
                       f" ({ev['prev_date']})  factor {fmt_factor(ev['final_factor'])}  {ev['status']}"
                       + extra + (f"  +{sp} sessions" if sp is not None else ""))
        for a in r["anomalies"]:
            out.append(f"      ANOMALY: {a}")
        for n in r["notes"]:
            out.append(f"      note: {n}")
    return out


# ---------------------------------------------------------------------------------------
# Driver
# ---------------------------------------------------------------------------------------

def run(split_dir: str, all_dir: str, symbols: list[str] | None = None, *, none_dir: str | None = None,
        issuer: dict[str, list] | None = None, tol: Decimal = TOL, min_gap: int = MIN_GAP,
        max_yield: Decimal = MAX_EVENT_YIELD,
        frequency: dict[str, str] | None = None) -> tuple[list[dict], list[str]]:
    freq = dict(FREQUENCY)
    freq.update(frequency or {})
    notes = []
    if issuer is not None and none_dir is None:
        raise Refuse("--issuer needs --none: as-paid amounts are converted to current shares with the "
                     "split factor from the unadjusted cache")
    if symbols is None:
        try:
            fs = {f[:-4] for f in os.listdir(split_dir) if f.endswith(".csv")}
            fa = {f[:-4] for f in os.listdir(all_dir) if f.endswith(".csv")}
        except OSError as e:
            raise Refuse(str(e)) from None
        symbols = sorted(fs & fa)
        if fs ^ fa:
            notes.append(f"skipped, cache in one directory only: split-only {sorted(fs - fa)}, "
                         f"all-only {sorted(fa - fs)}")
        if not symbols:
            raise Refuse(f"no symbol has a cache in both {split_dir} and {all_dir}")
    if none_dir is None:
        notes.append("no unadjusted caches (--none): splits inside the window not checked; a "
                     "pre-split event would carry the provider's as-paid amount")
    if issuer is None:
        notes.append("no issuer file (--issuer): every amount is single-provider (Robinhood)")
    else:
        unknown = sorted(set(issuer) - set(symbols))
        if unknown:
            notes.append(f"issuer rows for symbols not processed: {unknown}")
    results = []
    for s in symbols:
        rs = read_cache(os.path.join(split_dir, f"{s}.csv"))
        ra = read_cache(os.path.join(all_dir, f"{s}.csv"))
        res = derive(s, rs, ra, tol=tol, min_gap=min_gap, max_yield=max_yield, frequency=freq.get(s))
        if res["model"] is not None:
            if none_dir is not None:
                p = os.path.join(none_dir, f"{s}.csv")
                if os.path.exists(p):
                    apply_splits(res, detect_splits(rs, read_cache(p), tol))
                else:
                    res["notes"].append("no unadjusted cache for this symbol: splits not checked")
            reconcile_issuer(res, None if issuer is None else issuer.get(s, []), tol)
        results.append(res)
    return results, notes


def _parse_frequency(items: list[str]) -> dict[str, str]:
    out = {}
    for it in items or []:
        for part in it.split(","):
            if not part.strip():
                continue
            sym, _, f = part.partition("=")
            f = f.strip().lower()
            if not sym.strip() or f not in NOMINAL_SESSIONS and f != "unknown":
                raise argparse.ArgumentTypeError(f"--frequency {part!r}: use SYM=" +
                                                 "|".join(list(NOMINAL_SESSIONS) + ["unknown"]))
            out[sym.strip().upper()] = f
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--split", help="directory of split-adjusted caches (SYM.csv)")
    ap.add_argument("--all", dest="all_dir", help="directory of split+dividend-adjusted caches (SYM.csv)")
    ap.add_argument("--none", dest="none_dir", help="directory of unadjusted caches (SYM.csv), for splits")
    ap.add_argument("--issuer", help="issuer distributions as paid: CSV symbol,ex_date,amount,source")
    ap.add_argument("--symbols", help="comma-separated symbols (default: every SYM.csv in both directories)")
    ap.add_argument("--out", help="dividends CSV to write (only when no anomaly is found)")
    ap.add_argument("--report", help="JSON report to write (always, anomalies included)")
    ap.add_argument("--source-label", default=DEFAULT_SOURCE,
                    help=f"provenance label for the source column (default {DEFAULT_SOURCE})")
    ap.add_argument("--frequency", action="append", default=[],
                    help="payment frequency override SYM=quarterly|monthly|semiannual|annual|unknown")
    ap.add_argument("--tol", default=str(TOL), help=f"price tolerance per share (default {TOL})")
    ap.add_argument("--min-gap", type=int, default=MIN_GAP,
                    help=f"refuse two events within this many sessions (default {MIN_GAP})")
    ap.add_argument("--max-event-yield", default=str(MAX_EVENT_YIELD),
                    help=f"refuse an event larger than this fraction of the prior close (default {MAX_EVENT_YIELD})")
    ap.add_argument("--self-test", action="store_true", help="run the synthetic self-test and exit")
    try:
        a = ap.parse_args(argv)
    except SystemExit as e:
        return EXIT_REFUSED if e.code else EXIT_OK
    if a.self_test:
        return self_test()
    try:
        if not a.split or not a.all_dir:
            raise Refuse("--split and --all are required (or --self-test)")
        if any(ch in a.source_label for ch in ",;\n") or not a.source_label.strip():
            raise Refuse("--source-label must be non-empty without commas, semicolons or newlines")
        try:
            tol, mx = Decimal(a.tol), Decimal(a.max_event_yield)
        except InvalidOperation:
            raise Refuse("--tol and --max-event-yield must be decimal numbers") from None
        if not (tol > 0 and mx > 0) or a.min_gap < 0:
            raise Refuse("--tol and --max-event-yield must be positive and --min-gap >= 0")
        try:
            freq = _parse_frequency(a.frequency)
        except argparse.ArgumentTypeError as e:
            raise Refuse(str(e)) from None
        syms = [s.strip().upper() for s in a.symbols.split(",") if s.strip()] if a.symbols else None
        issuer = read_issuer(a.issuer) if a.issuer else None
        results, notes = run(a.split, a.all_dir, syms, none_dir=a.none_dir, issuer=issuer, tol=tol,
                             min_gap=a.min_gap, max_yield=mx, frequency=freq)
    except Refuse as e:
        print(f"REFUSED: {e}", file=sys.stderr)
        return EXIT_REFUSED
    params = {"split": a.split, "all": a.all_dir, "none": a.none_dir, "issuer": a.issuer,
              "tol": str(tol), "min_gap": a.min_gap, "max_event_yield": str(mx),
              "source_label": a.source_label, "frequency": {**FREQUENCY, **freq}}
    for ln in summary_lines(results):
        print(ln)
    for n in notes:
        print(f"note: {n}")
    n_an = sum(len(r["anomalies"]) for r in results)
    if a.report:
        with open(a.report, "w", encoding="utf-8") as fh:
            json.dump(report_dict(results, params, notes), fh, indent=1)
        print(f"report written: {a.report}")
    if n_an:
        print(f"REFUSED: {n_an} anomal{'y' if n_an == 1 else 'ies'}; no dividends CSV written")
        return EXIT_REFUSED
    rows = csv_rows(results, a.source_label)
    if a.out:
        write_csv(a.out, rows)
        print(f"wrote {a.out}: {len(rows)} events, {len(results)} symbols")
    else:
        print(f"{len(rows)} events, {len(results)} symbols (no --out given; nothing written)")
    return EXIT_OK


# ---------------------------------------------------------------------------------------
# Self-test (synthetic data only)
# ---------------------------------------------------------------------------------------

def _cache_text(x: Decimal) -> str:
    t = format(x.normalize(), "f")
    if "." not in t:
        return t + ".00"
    return t + "0" * max(0, 2 - len(t.split(".")[1]))


def _synth_split(seed: int, start: str = "2025-09-02", end: str = "2026-12-11",
                 base: str = "100.00") -> list[tuple[str, Decimal, Decimal, Decimal]]:
    rnd = random.Random(seed)
    px, rows = Decimal(base), []
    for d in sessions_between(start, end):
        px = max(Decimal("20.00"), px + Decimal(rnd.randint(-150, 150)) / 100)
        rows.append((d, px - Decimal(rnd.randint(0, 80)) / 100, px + Decimal(rnd.randint(0, 80)) / 100, px))
    return rows


def _synth_all(split: list, events: list[tuple[str, Decimal]], model: str) -> list:
    closes = {d: c for d, _, _, c in split}
    dates = [d for d, *_ in split]
    out = []
    for d, lo, hi, c in split:
        later = [(e, x) for e, x in events if e > d]
        if model == "offset":
            off = sum((x for _, x in later), Decimal(0))
            out.append((d, lo - off, hi - off, c - off))
        else:
            fac = Decimal(1)
            for e, x in later:
                prev = max(q for q in dates if q < e)
                fac *= 1 - x / closes[prev]
            q6 = Decimal("0.000001")
            out.append((d, (lo * fac).quantize(q6), (hi * fac).quantize(q6), (c * fac).quantize(q6)))
    return out


def _synth_none(split: list, split_date: str, k: int) -> list:
    """Unadjusted bars: k times the split-adjusted bar before the split date."""
    return [(d, lo * k, hi * k, c * k) if d < split_date else (d, lo, hi, c) for d, lo, hi, c in split]


def _write_cache(path: str, rows: list) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(",".join(CACHE_HEADER) + "\n")
        for d, lo, hi, c in rows:
            fh.write(f"{d},{_cache_text(lo)},{_cache_text(hi)},{_cache_text(c)}\n")


def self_test() -> int:
    fails: list[str] = []

    def check(cond: bool, label: str) -> None:
        print(f"[{'PASS' if cond else 'FAIL'}] {label}")
        if not cond:
            fails.append(label)

    check(nyse_holidays(2025) == NYSE_HOLIDAYS_2025, "NYSE calendar reproduces the published 2025 closures")
    check(nyse_holidays(2026) == NYSE_HOLIDAYS_2026, "NYSE calendar reproduces the published 2026 closures")
    check(len(sessions_between("2025-09-02", "2026-12-11")) == 323,
          "323 NYSE sessions 2025-09-02..2026-12-11 (the Robinhood day-bar count)")

    D = Decimal
    q_ev = [("2025-09-19", D("1.831114")), ("2025-12-19", D("1.993368")), ("2026-03-20", D("1.796999")),
            ("2026-06-18", D("1.903516")), ("2026-09-18", D("1.888834"))]
    m_ev = [(d, D("0.13") + D(i) / 1000) for i, d in enumerate(
        ["2025-09-22", "2025-10-20", "2025-11-24", "2025-12-22", "2026-01-20", "2026-02-23",
         "2026-03-23", "2026-04-20", "2026-05-18", "2026-06-22", "2026-07-20", "2026-08-24",
         "2026-09-21", "2026-10-19", "2026-11-23"])]
    with tempfile.TemporaryDirectory() as tmp:
        def case(name: str, split: list, alll: list, freq: str = "quarterly", none: list | None = None,
                 issuer: list | None = None, **kw) -> dict:
            ds, da = os.path.join(tmp, name, "split"), os.path.join(tmp, name, "all")
            os.makedirs(ds)
            os.makedirs(da)
            _write_cache(os.path.join(ds, "TST.csv"), split)
            _write_cache(os.path.join(da, "TST.csv"), alll)
            dn = None
            if none is not None:
                dn = os.path.join(tmp, name, "none")
                os.makedirs(dn)
                _write_cache(os.path.join(dn, "TST.csv"), none)
            iss = None if issuer is None else {"TST": [(d, x, "issuer-x") for d, x in issuer]}
            res, _ = run(ds, da, ["TST"], none_dir=dn, issuer=iss, frequency={"TST": freq}, **kw)
            return res[0]

        def truth_factor(split: list, e: str, x: Decimal) -> Decimal:
            prev = max(r for r in split if r[0] < e)
            return 1 - x / prev[3]

        # 1. Offset (Robinhood) convention, quarterly payer: exact amounts, CRSP factors.
        sp = _synth_split(1)
        r = case("offset_q", sp, _synth_all(sp, q_ev, "offset"))
        check(r["model"] == "offset" and not r["anomalies"], "offset convention detected, no anomaly")
        check(not r["fits"]["ratio"]["fits"], "ratio convention rejected on offset data")
        check([(e["ex_date"], e["amount"]) for e in r["events"]] == q_ev,
              "offset: every ex-date and amount recovered exactly")
        check(all(e["factor"] == truth_factor(sp, d, x) for e, (d, x) in zip(r["events"], q_ev)),
              "offset: factor = 1 - D/S(e-1) exactly")
        ev = r["events"]
        check(abs(ev[-1]["diag_ratio_amount"] - ev[-1]["amount"]) < D("1e-20"),
              "offset: ratio step equals the true amount for the LAST event (r(e)=1)")
        check(all(abs(e["diag_ratio_amount"] - e["amount"]) > D("0.0001") for e in ev[:-1]),
              "offset: ratio step is biased for every earlier event (never used on offset data)")
        out = os.path.join(tmp, "div.csv")
        write_csv(out, csv_rows([r], "synthetic"))
        with open(out, encoding="utf-8") as fh:
            first = fh.readline().strip()
        back = read_events(out)
        check(first == ",".join(OUT_HEADER), "CSV header is symbol,ex_date,amount,prev_close,factor,source")
        check([(b["ex_date"], b["amount"]) for b in back] == q_ev and
              all(b["source"] == "synthetic:offset-step" for b in back), "CSV round trip")

        # 2. Ratio convention: amounts within provider rounding.
        sp = _synth_split(2)
        r = case("ratio_q", sp, _synth_all(sp, q_ev, "ratio"))
        check(r["model"] == "ratio" and not r["anomalies"], "ratio convention detected, no anomaly")
        check(not r["fits"]["offset"]["fits"], "offset convention rejected on ratio data")
        check(len(r["events"]) == 5 and all(
            e["ex_date"] == d and abs(e["amount"] - x) <= D("0.000003") and
            abs(e["factor"] - truth_factor(sp, d, x)) * e["prev_close"] <= D("0.000003")
            for e, (d, x) in zip(r["events"], q_ev)),
            "ratio: dates exact, amounts and factor*close within 3e-6")

        # 3. Monthly payer (15 events), offset convention.
        sp = _synth_split(3, base="70.00")
        r = case("offset_m", sp, _synth_all(sp, m_ev, "offset"), freq="monthly")
        check(r["model"] == "offset" and not r["anomalies"] and len(r["events"]) == 15,
              "monthly payer: 15 events, no anomaly")

        # 4. A negative step (adjustment grows forward in time) fits neither convention.
        sp = _synth_split(4)
        r = case("negative", sp, _synth_all(sp, q_ev[:2] + [("2026-03-20", D("-0.50"))] + q_ev[3:], "offset"))
        check(r["model"] is None and any("no adjustment convention fits" in a for a in r["anomalies"]),
              "negative dividend step refused")

        # 5. Two events within 5 sessions of each other.
        sp = _synth_split(5)
        r = case("close", sp, _synth_all(sp, q_ev + [("2026-09-23", D("0.25"))], "offset"))
        check(any("sessions apart" in a for a in r["anomalies"]), "two events 3 sessions apart refused")

        # 6. Accrual-style drift (not piecewise constant) and noise are refused.
        sp = _synth_split(6)
        dr = [(d, lo - D(n) * D("0.000123"), hi - D(n) * D("0.000123"), c - D(n) * D("0.000123"))
              for n, (d, lo, hi, c) in enumerate(reversed(sp))][::-1]
        r = case("drift", sp, dr)
        check(any("more steps than discrete dividends" in a for a in r["anomalies"]) and
              len(r["anomalies"]) <= 3, "daily accrual drift refused as drift (no silent smoothing)")
        noisy = [(d, lo, hi, c - D(i % 7) * D("0.00001")) for i, (d, lo, hi, c) in enumerate(sp)]
        r = case("noise", sp, noisy)
        check(r["model"] is None, "random noise in the all series fits no convention")

        # 7. Residual adjustment on the last row (ex-date after the window).
        sp = _synth_split(7)
        r = case("residual", sp, _synth_all(sp, q_ev + [("2026-12-18", D("2.00"))], "offset"))
        check(any("after the last cached row" in a for a in r["anomalies"]), "residual on the final row refused")

        # 8. Date sets differ.
        sp = _synth_split(8)
        al = _synth_all(sp, q_ev, "offset")
        r = case("dates", sp, al[:100] + al[101:])
        check(any("different dates" in a for a in r["anomalies"]), "split/all date mismatch refused")

        # 9. A session missing next to a step: ex-date ambiguous.
        sp = _synth_split(9)
        al = _synth_all(sp, q_ev, "offset")
        drop = [i for i, row in enumerate(sp) if row[0] == "2026-03-19"][0]
        r = case("gap", sp[:drop] + sp[drop + 1:], al[:drop] + al[drop + 1:])
        check(any("ambiguous" in a for a in r["anomalies"]), "missing session before an ex-date refused")
        drop = [i for i, row in enumerate(sp) if row[0] == "2026-05-05"][0]
        r = case("gap_far", sp[:drop] + sp[drop + 1:], al[:drop] + al[drop + 1:])
        check(not r["anomalies"] and any("2026-05-05" in n for n in r["notes"]),
              "missing session away from events is a note, not a refusal")

        # 10. Low adjusted differently from close.
        sp = _synth_split(10)
        al = _synth_all(sp, q_ev, "offset")
        k = 50
        al[k] = (al[k][0], al[k][1] - D("0.01"), al[k][2], al[k][3])
        r = case("lowhigh", sp, al)
        check(r["model"] is None, "low adjusted differently from close refused")

        # 11. Implausibly large distribution.
        sp = _synth_split(11)
        big = (max(row for row in sp if row[0] < "2026-09-18")[3] * D("0.08")).quantize(D("0.000001"))
        r = case("large", sp, _synth_all(sp, q_ev[:4] + [("2026-09-18", big)], "offset"))
        check(any("implausible" in a for a in r["anomalies"]), "distribution above 5% of the close refused")

        # 12. Long gap for a quarterly payer is a note (possible missed distribution).
        sp = _synth_split(12)
        r = case("missed", sp, _synth_all(sp, q_ev[:2] + q_ev[3:], "offset"))
        check(not r["anomalies"] and any("possible missed distribution" in n for n in r["notes"]),
              "a skipped quarter is reported as a note")

        # 13. No dividends at all.
        sp = _synth_split(13)
        r = case("none", sp, list(sp))
        check(not r["anomalies"] and not r["events"] and r["model"] == "offset", "no events, no anomaly")

        # 14. Splits (XLY-like 2-for-1 effective 2025-12-05) and issuer reconciliation.
        sp = _synth_split(16)
        nn = _synth_none(sp, "2025-12-05", 2)
        paid = [("2025-09-19", D("0.425455"))] + q_ev[1:]           # as paid; 09-19 is pre-split
        rh_like = [("2025-09-19", D("0.425455"))] + q_ev[1:]        # provider: as-paid, NOT halved
        right = [("2025-09-19", D("0.2127275"))] + q_ev[1:]         # provider: split-adjusted
        r = case("split_noissuer", sp, _synth_all(sp, rh_like, "offset"), none=nn)
        check(r["splits"]["splits"] == [{"effective": "2025-12-05", "ratio": "2"}],
              "split detected: 2-for-1 effective 2025-12-05")
        check(any("precedes a split" in a for a in r["anomalies"]),
              "pre-split event without an issuer amount refused")
        r = case("split_corrected", sp, _synth_all(sp, rh_like, "offset"), none=nn, issuer=paid)
        e0 = r["events"][0]
        check(not r["anomalies"] and e0["status"] == "corrected" and e0["final_amount"] == D("0.2127275")
              and e0["final_factor"] == 1 - D("0.2127275") / e0["prev_close"]
              and all(e["status"] == "confirmed" for e in r["events"][1:]),
              "provider's unadjusted pre-split amount corrected to as-paid/2; later events confirmed")
        rows = csv_rows([r], "synthetic")
        check(rows[0][2] == "0.2127275" and rows[0][5] ==
              "issuer-x:as-paid-0.425455/2-split;synthetic:offset-step-not-split-adjusted"
              and rows[1][5] == "synthetic:offset-step;issuer-x:confirmed", "corrected and confirmed source text")
        r = case("split_right", sp, _synth_all(sp, right, "offset"), none=nn, issuer=paid)
        check(not r["anomalies"] and all(e["status"] == "confirmed" for e in r["events"]),
              "provider that split-adjusts the pre-split dividend is confirmed")
        r = case("issuer_mismatch", sp, _synth_all(sp, q_ev, "offset"), none=list(sp),
                 issuer=q_ev[:2] + [("2026-03-20", D("1.700000"))] + q_ev[3:] + [("2026-11-20", D("1.5"))])
        check(any("differs from the issuer" in a for a in r["anomalies"]) and
              any("no provider step" in a for a in r["anomalies"]), "issuer amount mismatch and missing provider step refused")
        r = case("issuer_missing_row", sp, _synth_all(sp, q_ev, "offset"), none=list(sp), issuer=q_ev[:2] + q_ev[3:])
        check(any("has no issuer row" in a for a in r["anomalies"]), "provider event without an issuer row refused")
        r = case("none_lastrow", sp, _synth_all(sp, q_ev, "offset"), none=_synth_none(sp, "2027-01-04", 2))
        check(any("differ on the last row" in a for a in r["anomalies"]), "unadjusted cache not 1:1 on the last row refused")
        try:
            case("issuer_without_none", sp, _synth_all(sp, rh_like, "offset"), issuer=paid)
            refused = False
        except Refuse:
            refused = True
        check(refused, "--issuer without --none refused (as-paid amounts need the split factor)")
        r = case("issuer_none_missing_sym", sp, _synth_all(sp, rh_like, "offset"), none=nn, issuer=paid)
        os.remove(os.path.join(tmp, "issuer_none_missing_sym", "none", "TST.csv"))
        res2, _ = run(os.path.join(tmp, "issuer_none_missing_sym", "split"),
                      os.path.join(tmp, "issuer_none_missing_sym", "all"), ["TST"],
                      none_dir=os.path.join(tmp, "issuer_none_missing_sym", "none"),
                      issuer={"TST": [(d, x, "issuer-x") for d, x in paid]}, frequency={"TST": "quarterly"})
        check(any("splits were not checked" in a for a in res2[0]["anomalies"]) and
              not any(e["status"] == "confirmed" for e in res2[0]["events"]),
              "issuer rows for a symbol without an unadjusted cache refused, nothing marked confirmed")

        # 15. CLI: refusal writes no CSV; a clean run writes one; exit codes.
        sp = _synth_split(14)
        base = os.path.join(tmp, "cli")
        for sub, rows_ in (("split", sp), ("all", _synth_all(sp, q_ev + [("2026-12-18", D("2.0"))], "offset"))):
            os.makedirs(os.path.join(base, sub))
            _write_cache(os.path.join(base, sub, "TST.csv"), rows_)
        out2 = os.path.join(tmp, "cli.csv")
        with open(os.devnull, "w") as dn_:
            so, sys.stdout = sys.stdout, dn_
            try:
                rc = main(["--split", os.path.join(base, "split"), "--all", os.path.join(base, "all"),
                           "--out", out2, "--frequency", "TST=quarterly"])
                wrote_on_refusal = os.path.exists(out2)
                _write_cache(os.path.join(base, "all", "TST.csv"), _synth_all(sp, q_ev, "offset"))
                rc2 = main(["--split", os.path.join(base, "split"), "--all", os.path.join(base, "all"),
                            "--out", out2, "--frequency", "TST=quarterly"])
            finally:
                sys.stdout = so
        check(rc == EXIT_REFUSED and not wrote_on_refusal, "CLI exits 2 on an anomaly and writes no CSV")
        check(rc2 == EXIT_OK and len(read_events(out2)) == 5, "CLI exits 0 and writes 5 events when clean")

    print(f"self-test: {'PASS' if not fails else 'FAIL'} ({len(fails)} failed)")
    return EXIT_OK if not fails else EXIT_SELFTEST_FAIL


if __name__ == "__main__":
    sys.exit(main())
