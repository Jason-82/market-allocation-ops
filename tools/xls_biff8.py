#!/usr/bin/env python3
"""Minimal, strict, stdlib-only reader for legacy Excel 97-2003 (.xls, BIFF8 in OLE2) files.

Built for Robert Shiller's ie_data.xls (supervisor/plans/2026-12-12-valuation-shiller.md):
it returns the cell values of one worksheet as {(row, col): value}, where value is a float,
a str, a bool, or ("error", code). Formats, styles, dates-as-serials and formulas are not
interpreted: a FORMULA cell yields its cached result.

OLE2 compound file: header, DIFAT (incl. extra DIFAT sectors), FAT, mini-FAT, directory and
the mini stream; every sector chain is bounds- and loop-checked.
BIFF8 records handled: BOF, EOF, BOUNDSHEET, SST (+CONTINUE), LABELSST, LABEL, NUMBER, RK,
MULRK, FORMULA (cached number, bool, error, empty string, or string via the following STRING
record, +CONTINUE), BOOLERR, BLANK, MULBLANK. Every other record is skipped.

Usage:  python3 -I tools/xls_biff8.py FILE.xls [SHEET]      (prints sheet names / a cell dump)
        python3 tools/xls_biff8.py --self-test              (synthetic-file unit tests)
Decision support only; not financial advice.
"""

from __future__ import annotations

import struct
import sys

OLE_MAGIC = bytes.fromhex("D0CF11E0A1B11AE1")
ENDOFCHAIN, FREESECT, FATSECT, DIFSECT = 0xFFFFFFFE, 0xFFFFFFFF, 0xFFFFFFFD, 0xFFFFFFFC
MAXREGSECT = 0xFFFFFFFA
NOSTREAM = 0xFFFFFFFF


class XlsError(ValueError):
    pass


# ----------------------------------------------------------------------------------------
# OLE2 compound file
# ----------------------------------------------------------------------------------------
class OleFile:
    def __init__(self, data: bytes):
        if len(data) < 512 or data[:8] != OLE_MAGIC:
            raise XlsError("not an OLE2 compound file (bad signature)")
        self.data = data
        (minor, major, byte_order, sec_shift, mini_shift) = struct.unpack_from("<HHHHH", data, 0x18)
        if byte_order != 0xFFFE:
            raise XlsError(f"bad OLE byte-order mark {byte_order:#x}")
        if (major, sec_shift) not in ((3, 9), (4, 12)):
            raise XlsError(f"unsupported OLE version/sector shift {major}/{sec_shift}")
        if mini_shift != 6:
            raise XlsError(f"unsupported mini sector shift {mini_shift}")
        self.ss = 1 << sec_shift
        self.mss = 1 << mini_shift
        (n_dir, n_fat, dir_start, _tx, self.mini_cutoff, mfat_start, n_mfat, difat_start,
         n_difat) = struct.unpack_from("<IIIIIIIII", data, 0x28)
        if self.mini_cutoff != 4096:
            raise XlsError(f"unexpected mini stream cutoff {self.mini_cutoff}")
        self.n_sectors = (len(data) - self.ss + self.ss - 1) // self.ss
        # DIFAT: 109 header entries, then a chain of DIFAT sectors.
        difat = list(struct.unpack_from("<109I", data, 0x4C))
        sec, seen = difat_start, set()
        for _ in range(n_difat):
            if sec in seen or sec > MAXREGSECT:
                raise XlsError("bad DIFAT chain")
            seen.add(sec)
            ent = struct.unpack_from(f"<{self.ss // 4}I", self._sector(sec))
            difat.extend(ent[:-1])
            sec = ent[-1]
        fat_secs = [s for s in difat if s != FREESECT]
        if len(fat_secs) != n_fat:
            raise XlsError(f"FAT sector count {len(fat_secs)} != header {n_fat}")
        fat = []
        for s in fat_secs:
            fat.extend(struct.unpack_from(f"<{self.ss // 4}I", self._sector(s)))
        self.fat = fat
        dir_bytes = self._chain_bytes(dir_start, self.fat, self._sector)
        self.entries = []
        for off in range(0, len(dir_bytes) - 127, 128):
            e = dir_bytes[off:off + 128]
            nlen = struct.unpack_from("<H", e, 64)[0]
            etype = e[66]
            if etype == 0:
                self.entries.append(None)
                continue
            if nlen > 64 or nlen % 2:
                raise XlsError("bad directory entry name length")
            name = e[:max(nlen - 2, 0)].decode("utf-16-le")
            start, size = struct.unpack_from("<IQ", e, 116)
            if major == 3:
                size &= 0xFFFFFFFF
            self.entries.append({"name": name, "type": etype, "start": start, "size": size})
        if not self.entries or not self.entries[0] or self.entries[0]["type"] != 5:
            raise XlsError("first directory entry is not the root storage")
        root = self.entries[0]
        self.minifat = []
        if n_mfat:
            mf = self._chain_bytes(mfat_start, self.fat, self._sector)
            self.minifat = list(struct.unpack(f"<{len(mf) // 4}I", mf))
        self.ministream = (self._chain_bytes(root["start"], self.fat, self._sector)[:root["size"]]
                           if root["start"] != ENDOFCHAIN and root["size"] else b"")

    def _sector(self, n):
        if n > MAXREGSECT:
            raise XlsError(f"sector id {n:#x} is a special value")
        off = (n + 1) * self.ss
        if off >= len(self.data):
            raise XlsError(f"sector {n} beyond end of file")
        blk = self.data[off:off + self.ss]
        if len(blk) < self.ss:  # tolerate a short final sector (some writers truncate)
            blk = blk + b"\0" * (self.ss - len(blk))
        return blk

    def _minisector(self, n):
        off = n * self.mss
        if off + self.mss > len(self.ministream):
            raise XlsError(f"mini sector {n} beyond the mini stream")
        return self.ministream[off:off + self.mss]

    @staticmethod
    def _chain_bytes(start, table, getter):
        out, sec, seen = [], start, set()
        while sec != ENDOFCHAIN:
            if sec in seen:
                raise XlsError("sector chain loop")
            if sec >= len(table):
                raise XlsError(f"sector {sec} outside the allocation table")
            seen.add(sec)
            out.append(getter(sec))
            sec = table[sec]
            if sec in (FREESECT, FATSECT, DIFSECT):
                raise XlsError("chain runs into a free/FAT/DIFAT sector")
        return b"".join(out)

    def stream_names(self):
        return [e["name"] for e in self.entries if e and e["type"] == 2]

    def read_stream(self, name):
        hits = [e for e in self.entries if e and e["type"] == 2 and e["name"] == name]
        if len(hits) != 1:
            raise XlsError(f"stream {name!r} found {len(hits)} times")
        e = hits[0]
        if e["size"] < self.mini_cutoff:
            raw = self._chain_bytes(e["start"], self.minifat, self._minisector)
        else:
            raw = self._chain_bytes(e["start"], self.fat, self._sector)
        if len(raw) < e["size"]:
            raise XlsError(f"stream {name!r} shorter ({len(raw)}) than its size {e['size']}")
        return raw[:e["size"]]


# ----------------------------------------------------------------------------------------
# BIFF8
# ----------------------------------------------------------------------------------------
R_BOF, R_EOF, R_BOUNDSHEET, R_SST, R_CONTINUE = 0x0809, 0x000A, 0x0085, 0x00FC, 0x003C
R_LABELSST, R_LABEL, R_NUMBER, R_RK, R_MULRK = 0x00FD, 0x0204, 0x0203, 0x027E, 0x00BD
R_FORMULA, R_STRING, R_BOOLERR, R_BLANK, R_MULBLANK = 0x0006, 0x0207, 0x0205, 0x0201, 0x00BE


def iter_records(wb, start=0):
    pos = start
    n = len(wb)
    while pos + 4 <= n:
        rtype, rlen = struct.unpack_from("<HH", wb, pos)
        if pos + 4 + rlen > n:
            raise XlsError(f"record {rtype:#06x} at {pos} overruns the stream")
        yield pos, rtype, wb[pos + 4:pos + 4 + rlen]
        pos += 4 + rlen


def decode_rk(rk):
    if rk & 2:
        v = rk >> 2
        if v & 0x20000000:
            v -= 0x40000000
        v = float(v)
    else:
        v = struct.unpack("<d", struct.pack("<Q", (rk & 0xFFFFFFFC) << 32))[0]
    return v / 100.0 if rk & 1 else v


class _Blocks:
    """Reader over a record body plus its CONTINUE bodies (for SST and STRING)."""

    def __init__(self, blocks):
        self.blocks = [b for b in blocks]
        self.i = 0
        self.p = 0

    def _need_block(self):
        while self.p >= len(self.blocks[self.i]):
            self.i += 1
            self.p = 0
            if self.i >= len(self.blocks):
                raise XlsError("string data runs past the last CONTINUE")

    def take(self, n):
        """n raw bytes that must not straddle a CONTINUE boundary."""
        self._need_block()
        b = self.blocks[self.i]
        if self.p + n > len(b):
            raise XlsError("string header straddles a CONTINUE boundary")
        out = b[self.p:self.p + n]
        self.p += n
        return out

    def skip(self, n):
        """n raw bytes that may span CONTINUE boundaries (rich runs, ExtRst)."""
        while n > 0:
            self._need_block()
            k = min(n, len(self.blocks[self.i]) - self.p)
            self.p += k
            n -= k

    def chars(self, cch, high):
        parts = []
        while cch > 0:
            if self.p >= len(self.blocks[self.i]):
                self.i += 1
                self.p = 0
                if self.i >= len(self.blocks):
                    raise XlsError("string characters run past the last CONTINUE")
                high = self.blocks[self.i][0] & 1  # a CONTINUE mid-string restates the width
                self.p = 1
            b = self.blocks[self.i]
            bpc = 2 if high else 1
            k = min(cch, (len(b) - self.p) // bpc)
            if k == 0:
                raise XlsError("character split across a CONTINUE boundary")
            seg = b[self.p:self.p + k * bpc]
            parts.append(seg.decode("utf-16-le") if high else seg.decode("latin-1"))
            self.p += k * bpc
            cch -= k
        return "".join(parts)

    def unicode_string(self, cch_bytes=2):
        cch = struct.unpack("<H" if cch_bytes == 2 else "<B", self.take(cch_bytes))[0]
        flags = self.take(1)[0]
        high, ext, rich = flags & 1, flags & 4, flags & 8
        n_run = struct.unpack("<H", self.take(2))[0] if rich else 0
        n_ext = struct.unpack("<i", self.take(4))[0] if ext else 0
        s = self.chars(cch, high)
        self.skip(4 * n_run)
        self.skip(n_ext)
        return s


def _short_string(data, off):
    cch, flags = data[off], data[off + 1]
    if flags & 1:
        return data[off + 2:off + 2 + 2 * cch].decode("utf-16-le")
    return data[off + 2:off + 2 + cch].decode("latin-1")


def _with_continues(recs, idx):
    """Body of recs[idx] plus the bodies of any CONTINUE records right after it."""
    blocks = [recs[idx][2]]
    j = idx + 1
    while j < len(recs) and recs[j][1] == R_CONTINUE:
        blocks.append(recs[j][2])
        j += 1
    return blocks


class Workbook:
    def __init__(self, data: bytes):
        ole = OleFile(data)
        names = ole.stream_names()
        if "Workbook" not in names:
            raise XlsError(f"no BIFF8 'Workbook' stream (streams: {names}); BIFF5 'Book' is not supported")
        self.wb = ole.read_stream("Workbook")
        recs = list(iter_records(self.wb))
        if not recs or recs[0][1] != R_BOF:
            raise XlsError("Workbook stream does not start with BOF")
        vers, dt_ = struct.unpack_from("<HH", recs[0][2], 0)
        if vers != 0x0600 or dt_ != 0x0005:
            raise XlsError(f"globals BOF is not BIFF8 workbook globals (version {vers:#x}, type {dt_:#x})")
        self.sheets = []  # (name, offset, hidden_state, type)
        self.sst = []
        for i, (pos, rt, body) in enumerate(recs):
            if rt == R_EOF:
                break
            if rt == R_BOUNDSHEET:
                off, hs, st = struct.unpack_from("<IBB", body, 0)
                self.sheets.append((_short_string(body, 6), off, hs, st))
            elif rt == R_SST:
                blocks = _with_continues(recs, i)
                total, unique = struct.unpack_from("<II", blocks[0], 0)
                rd = _Blocks([blocks[0][8:]] + blocks[1:])
                self.sst = [rd.unicode_string() for _ in range(unique)]
        else:
            raise XlsError("workbook globals have no EOF")

    def sheet_names(self):
        return [s[0] for s in self.sheets]

    def sheet(self, name):
        hits = [s for s in self.sheets if s[0] == name]
        if len(hits) != 1:
            raise XlsError(f"sheet {name!r} found {len(hits)} times (sheets: {self.sheet_names()})")
        _n, off, _hs, st = hits[0]
        if st != 0:
            raise XlsError(f"sheet {name!r} is not a worksheet (type {st})")
        recs, level = [], 0
        for rec in iter_records(self.wb, off):  # stop at the EOF matching the sheet BOF
            recs.append(rec)
            if rec[1] == R_BOF:
                level += 1
            elif rec[1] == R_EOF:
                level -= 1
                if level == 0:
                    break
        else:
            raise XlsError(f"sheet {name!r} has no EOF")
        if recs[0][1] != R_BOF:
            raise XlsError(f"sheet {name!r} offset does not point at a BOF")
        vers, dt_ = struct.unpack_from("<HH", recs[0][2], 0)
        if vers != 0x0600 or dt_ != 0x0010:
            raise XlsError(f"sheet {name!r} BOF is not a BIFF8 worksheet ({vers:#x}/{dt_:#x})")
        cells = {}

        def put(r, c, v):
            if (r, c) in cells:
                raise XlsError(f"duplicate cell R{r}C{c} in sheet {name!r}")
            cells[(r, c)] = v

        pending = None  # formula cell awaiting its STRING record
        depth = 0
        for i, (pos, rt, b) in enumerate(recs):
            if rt == R_BOF:
                depth += 1  # embedded chart/object substreams are skipped
                continue
            if rt == R_EOF:
                depth -= 1
                continue
            if depth != 1:
                continue
            if pending is not None and rt not in (R_STRING, 0x04BC, 0x0221, 0x0236, R_CONTINUE):
                raise XlsError(f"FORMULA string result at R{pending[0]}C{pending[1]} has no STRING record")
            if rt == R_NUMBER:
                r, c, _xf, v = struct.unpack_from("<HHHd", b, 0)
                put(r, c, v)
            elif rt == R_RK:
                r, c, _xf, rk = struct.unpack_from("<HHHI", b, 0)
                put(r, c, decode_rk(rk))
            elif rt == R_MULRK:
                r, c0 = struct.unpack_from("<HH", b, 0)
                c1 = struct.unpack_from("<H", b, len(b) - 2)[0]
                n = (len(b) - 6) // 6
                if c1 - c0 + 1 != n:
                    raise XlsError("MULRK column count mismatch")
                for k in range(n):
                    _xf, rk = struct.unpack_from("<HI", b, 4 + 6 * k)
                    put(r, c0 + k, decode_rk(rk))
            elif rt == R_LABELSST:
                r, c, _xf, isst = struct.unpack_from("<HHHI", b, 0)
                if isst >= len(self.sst):
                    raise XlsError(f"LABELSST index {isst} outside SST ({len(self.sst)})")
                put(r, c, self.sst[isst])
            elif rt == R_LABEL:
                r, c, _xf = struct.unpack_from("<HHH", b, 0)
                put(r, c, _Blocks([b[6:]]).unicode_string())
            elif rt == R_BOOLERR:
                r, c, _xf, val, is_err = struct.unpack_from("<HHHBB", b, 0)
                put(r, c, ("error", val) if is_err else bool(val))
            elif rt == R_FORMULA:
                r, c, _xf = struct.unpack_from("<HHH", b, 0)
                res = b[6:14]
                if res[6:8] == b"\xff\xff":
                    kind = res[0]
                    if kind == 0:
                        pending = (r, c)
                    elif kind == 1:
                        put(r, c, bool(res[2]))
                    elif kind == 2:
                        put(r, c, ("error", res[2]))
                    elif kind == 3:
                        put(r, c, "")
                    else:
                        raise XlsError(f"unknown FORMULA result type {kind}")
                else:
                    put(r, c, struct.unpack("<d", res)[0])
            elif rt == R_STRING:
                if pending is None:
                    raise XlsError("STRING record without a preceding string FORMULA")
                put(pending[0], pending[1], _Blocks(_with_continues(recs, i)).unicode_string())
                pending = None
            elif rt in (R_BLANK, R_MULBLANK):
                continue  # formatting-only cells carry no value
        return cells


def read_sheet(path, sheet):
    with open(path, "rb") as fh:
        return Workbook(fh.read()).sheet(sheet)


# ----------------------------------------------------------------------------------------
# Synthetic writer (tests only): builds a valid OLE2 container around a BIFF8 stream.
# ----------------------------------------------------------------------------------------
def _rec(rt, body):
    return struct.pack("<HH", rt, len(body)) + body


def build_test_xls(sheet_name="Data", force_mini=False, version=3, extra_streams=()):
    """Return bytes of a small .xls exercising every handled record type."""
    def bof(dt_):
        return _rec(R_BOF, struct.pack("<HHHHII", 0x0600, dt_, 0x0DBB, 0x07CC, 0, 0x06))

    long_s = "Earnings" * 2000 + "é" + "x" * 50  # forces SST CONTINUE mid-string
    sst_strings = ["Date", "P", long_s, "Rich€"]
    # SST: Date (compressed), P, long_s split across CONTINUE with flag byte, rich+ext string.
    def sst_entry(s, rich=0, ext=b""):
        high = any(ord(ch) > 255 for ch in s)
        flags = (1 if high else 0) | (8 if rich else 0) | (4 if ext else 0)
        hdr = struct.pack("<HB", len(s), flags)
        if rich:
            hdr += struct.pack("<H", rich)
        if ext:
            hdr += struct.pack("<i", len(ext))
        body = s.encode("utf-16-le") if high else s.encode("latin-1")
        return hdr, body, (b"\x00\x00\x01\x00" * rich) + ext
    head = struct.pack("<II", 10, len(sst_strings))
    e0 = b"".join(sst_entry("Date")[:2])
    e1 = b"".join(sst_entry("P")[:2])
    h2, b2, _ = sst_entry(long_s)  # compressed? contains \xe9 (latin-1) so 1 byte per char
    split = 6000
    first = head + e0 + e1 + h2 + b2[:split]
    rest_chars = long_s[split:]
    cont1 = b"\x01" + rest_chars.encode("utf-16-le")  # switch to UTF-16 after the boundary
    h3, b3, tail3 = sst_entry("Rich€", rich=2, ext=b"\x01\x02\x03")
    cont1 += h3 + b3 + tail3[:5]
    cont2 = tail3[5:]  # rich runs / ExtRst continue without a flag byte
    sst = _rec(R_SST, first) + _rec(R_CONTINUE, cont1) + _rec(R_CONTINUE, cont2)

    sheet_body = [bof(0x0010)]
    sheet_body.append(_rec(R_LABELSST, struct.pack("<HHHI", 0, 0, 15, 0)))           # A1 Date
    sheet_body.append(_rec(R_LABELSST, struct.pack("<HHHI", 0, 1, 15, 1)))           # B1 P
    sheet_body.append(_rec(R_LABELSST, struct.pack("<HHHI", 0, 2, 15, 2)))           # C1 long
    sheet_body.append(_rec(R_LABELSST, struct.pack("<HHHI", 0, 3, 15, 3)))           # D1 rich
    sheet_body.append(_rec(R_NUMBER, struct.pack("<HHHd", 1, 0, 15, 1871.01)))      # A2
    rk_int = (1234 << 2) | 2
    sheet_body.append(_rec(R_RK, struct.pack("<HHHI", 1, 1, 15, rk_int)))             # B2 1234
    rk_x100 = (456 << 2) | 3
    rk_dbl = struct.unpack("<Q", struct.pack("<d", 2.5))[0] >> 32
    sheet_body.append(_rec(R_MULRK, struct.pack("<HH", 1, 2) + struct.pack("<HI", 15, rk_x100)
                           + struct.pack("<HI", 15, rk_dbl) + struct.pack("<H", 3)))  # C2 4.56, D2 2.5
    neg = ((-7 & 0x3FFFFFFF) << 2) | 2
    sheet_body.append(_rec(R_RK, struct.pack("<HHHI", 1, 4, 15, neg)))               # E2 -7
    sheet_body.append(_rec(R_LABEL, struct.pack("<HHHHB", 2, 0, 15, 3, 0) + b"abc"))  # A3 abc
    sheet_body.append(_rec(R_FORMULA, struct.pack("<HHHd", 2, 1, 15, 3.25) + b"\0" * 8))  # B3 3.25
    sheet_body.append(_rec(R_FORMULA, struct.pack("<HHH", 2, 2, 15) + bytes([0, 0, 0, 0, 0, 0, 0xFF, 0xFF])
                           + b"\0" * 8))
    sheet_body.append(_rec(R_STRING, struct.pack("<HB", 4, 1) + "Σabc".encode("utf-16-le")[:4]))
    sheet_body.append(_rec(R_CONTINUE, b"\x01" + "Σabc".encode("utf-16-le")[4:]))  # C3 Σabc
    sheet_body.append(_rec(R_FORMULA, struct.pack("<HHH", 2, 3, 15) + bytes([1, 0, 1, 0, 0, 0, 0xFF, 0xFF])
                           + b"\0" * 8))                                               # D3 True
    sheet_body.append(_rec(R_FORMULA, struct.pack("<HHH", 2, 4, 15) + bytes([2, 0, 0x07, 0, 0, 0, 0xFF, 0xFF])
                           + b"\0" * 8))                                               # E3 #DIV/0!
    sheet_body.append(_rec(R_FORMULA, struct.pack("<HHH", 2, 5, 15) + bytes([3, 0, 0, 0, 0, 0, 0xFF, 0xFF])
                           + b"\0" * 8))                                               # F3 ""
    sheet_body.append(_rec(R_BOOLERR, struct.pack("<HHHBB", 3, 0, 15, 0x2A, 1)))      # A4 #N/A
    sheet_body.append(_rec(R_BOOLERR, struct.pack("<HHHBB", 3, 1, 15, 0, 0)))         # B4 False
    sheet_body.append(_rec(R_BLANK, struct.pack("<HHH", 3, 2, 15)))
    sheet_body.append(_rec(R_MULBLANK, struct.pack("<HHHHH", 3, 3, 15, 15, 4)))
    sheet_body.append(_rec(R_EOF, b""))
    sheet_bytes = b"".join(sheet_body)

    def boundsheet(name, off):
        nm = name.encode("latin-1")
        return _rec(R_BOUNDSHEET, struct.pack("<IBBBB", off, 0, 0, len(nm), 0) + nm)

    glob_pre = bof(0x0005)
    names = [sheet_name, "Other"]
    bs_len = sum(4 + 8 + len(n) for n in names)
    glob_len = len(glob_pre) + bs_len + len(sst) + 4
    other = bof(0x0010) + _rec(R_NUMBER, struct.pack("<HHHd", 0, 0, 15, 9.0)) + _rec(R_EOF, b"")
    offs = [glob_len, glob_len + len(sheet_bytes)]
    glob = glob_pre + b"".join(boundsheet(n, o) for n, o in zip(names, offs)) + sst + _rec(R_EOF, b"")
    assert len(glob) == glob_len
    stream = glob + sheet_bytes + other
    if force_mini:
        if len(stream) >= 4096:
            raise AssertionError("test stream too large for the mini stream")
    elif len(stream) < 4096:
        stream += _rec(0x00EF, b"\0" * (4096 - len(stream)))  # pad so it lives in the FAT
    return _ole_wrap([("Workbook", stream)] + list(extra_streams), version)


def _ole_wrap(streams, version=3):
    ss = 512 if version == 3 else 4096
    per = ss // 4
    sectors = []  # list of bytes, index = sector id
    fat = {}

    def alloc(blob):
        n = max(1, (len(blob) + ss - 1) // ss)
        ids = list(range(len(sectors), len(sectors) + n))
        for k, sid in enumerate(ids):
            sectors.append(blob[k * ss:(k + 1) * ss].ljust(ss, b"\0"))
            fat[sid] = ids[k + 1] if k + 1 < n else ENDOFCHAIN
        return ids[0]

    big, small = [], []
    for name, blob in streams:
        (small if len(blob) < 4096 else big).append((name, blob))
    entries = [None]  # root placeholder
    mini_blob, minifat = b"", []
    for name, blob in small:
        start = len(mini_blob) // 64
        n = max(1, (len(blob) + 63) // 64)
        for k in range(n):
            minifat.append(start + k + 1 if k + 1 < n else ENDOFCHAIN)
        mini_blob += blob.ljust(n * 64, b"\0")
        entries.append((name, 2, start, len(blob)))
    for name, blob in big:
        entries.append((name, 2, alloc(blob), len(blob)))
    mini_start = alloc(mini_blob) if mini_blob else ENDOFCHAIN
    mfat_start = alloc(struct.pack(f"<{len(minifat)}I", *minifat)) if minifat else ENDOFCHAIN
    n_mfat = (len(minifat) * 4 + ss - 1) // ss if minifat else 0
    entries[0] = ("Root Entry", 5, mini_start, len(mini_blob))

    def dirent(name, etype, start, size, right=NOSTREAM, child=NOSTREAM):
        nm = name.encode("utf-16-le") + b"\0\0"
        e = nm.ljust(64, b"\0") + struct.pack("<HBB", len(nm), etype, 1)
        e += struct.pack("<III", NOSTREAM, right, child) + b"\0" * 16 + struct.pack("<I", 0) + b"\0" * 16
        e += struct.pack("<IQ", start, size)
        assert len(e) == 128
        return e
    # Flat sibling chain: root -> child 1, each entry's right sibling is the next.
    d = b""
    for i, (name, etype, start, size) in enumerate(entries):
        if i == 0:
            d += dirent(name, etype, start, size, child=1 if len(entries) > 1 else NOSTREAM)
        else:
            d += dirent(name, etype, start, size, right=i + 1 if i + 1 < len(entries) else NOSTREAM)
    dir_start = alloc(d)
    # FAT sectors (may need several; may need DIFAT sectors beyond 109 - not for tests).
    n_data = len(sectors)
    n_fat = 1
    while n_fat * per < n_data + n_fat:
        n_fat += 1
    fat_ids = list(range(n_data, n_data + n_fat))
    for sid in fat_ids:
        fat[sid] = FATSECT
    table = [fat.get(i, FREESECT) for i in range(n_fat * per)]
    fat_bytes = struct.pack(f"<{len(table)}I", *table)
    for k in range(n_fat):
        sectors.append(fat_bytes[k * ss:(k + 1) * ss])
    difat = fat_ids + [FREESECT] * (109 - n_fat)
    hdr = OLE_MAGIC + b"\0" * 16 + struct.pack("<HHHHH", 0x3E, version, 0xFFFE, 9 if version == 3 else 12, 6)
    hdr += b"\0" * 6
    hdr += struct.pack("<IIIIIIIII", 0 if version == 3 else (len(d) + ss - 1) // ss, n_fat, dir_start, 0,
                       4096, mfat_start, n_mfat, ENDOFCHAIN, 0)
    hdr += struct.pack("<109I", *difat)
    hdr = hdr.ljust(ss, b"\0")
    return hdr + b"".join(sectors)


def self_test():
    n = 0
    for force_mini in (False, True):
        for version in (3, 4):
            if force_mini:
                continue  # the full fixture exceeds 4096 bytes; mini path tested below
            wb = Workbook(build_test_xls(force_mini=force_mini, version=version))
            assert wb.sheet_names() == ["Data", "Other"], wb.sheet_names()
            c = wb.sheet("Data")
            exp_long = "Earnings" * 2000 + "é" + "x" * 50
            assert c[(0, 0)] == "Date" and c[(0, 1)] == "P" and c[(0, 2)] == exp_long
            assert c[(0, 3)] == "Rich€"
            assert c[(1, 0)] == 1871.01 and c[(1, 1)] == 1234.0 and abs(c[(1, 2)] - 4.56) < 1e-12
            assert c[(1, 3)] == 2.5 and c[(1, 4)] == -7.0
            assert c[(2, 0)] == "abc" and c[(2, 1)] == 3.25 and c[(2, 2)] == "Σabc"
            assert c[(2, 3)] is True and c[(2, 4)] == ("error", 7) and c[(2, 5)] == ""
            assert c[(3, 0)] == ("error", 0x2A) and c[(3, 1)] is False
            assert (3, 2) not in c and (3, 3) not in c
            assert wb.sheet("Other") == {(0, 0): 9.0}
            n += 1
    # Mini-stream path: a small Workbook stream (no SST) under the 4096-byte cutoff.
    def small_stream():
        def bof(dt_):
            return _rec(R_BOF, struct.pack("<HHHHII", 0x0600, dt_, 0, 0, 0, 6))
        sheet = bof(0x10) + _rec(R_NUMBER, struct.pack("<HHHd", 5, 6, 15, 42.0)) + _rec(R_EOF, b"")
        nm = b"Data"
        bs = _rec(R_BOUNDSHEET, struct.pack("<IBBBB", 0, 0, 0, len(nm), 0) + nm)
        glob_len = len(bof(5)) + len(bs) + 4
        bs = _rec(R_BOUNDSHEET, struct.pack("<IBBBB", glob_len, 0, 0, len(nm), 0) + nm)
        return bof(5) + bs + _rec(R_EOF, b"") + sheet
    data = _ole_wrap([("Workbook", small_stream()), ("\x05SummaryInformation", b"x" * 100)])
    assert Workbook(data).sheet("Data") == {(5, 6): 42.0}
    n += 1
    # Rejections
    for bad, msg in ((b"not an xls" * 100, "signature"),
                     (_ole_wrap([("Book", small_stream())]), "Workbook")):
        try:
            Workbook(bad)
        except XlsError as exc:
            assert msg in str(exc), exc
        else:
            raise AssertionError("bad file accepted")
        n += 1
    try:
        Workbook(build_test_xls()).sheet("Missing")
    except XlsError as exc:
        assert "found 0 times" in str(exc)
        n += 1
    # A sector-chain loop is detected.
    good = bytearray(build_test_xls())
    ole = OleFile(bytes(good))
    wb_entry = [e for e in ole.entries if e and e["name"] == "Workbook"][0]
    s0 = wb_entry["start"]
    fat_sector = struct.unpack_from("<I", good, 0x4C)[0]
    struct.pack_into("<I", good, (fat_sector + 1) * 512 + 4 * s0, s0)
    try:
        OleFile(bytes(good)).read_stream("Workbook")
    except XlsError as exc:
        assert "loop" in str(exc)
        n += 1
    # An embedded substream (chart BOF/EOF) inside a sheet does not end the sheet early.
    def nested_stream():
        def bof(dt_):
            return _rec(R_BOF, struct.pack("<HHHHII", 0x0600, dt_, 0, 0, 0, 6))
        sheet = (bof(0x10) + _rec(R_NUMBER, struct.pack("<HHHd", 0, 0, 15, 1.0))
                 + bof(0x20) + _rec(R_NUMBER, struct.pack("<HHHd", 9, 9, 15, 99.0)) + _rec(R_EOF, b"")
                 + _rec(R_NUMBER, struct.pack("<HHHd", 1, 0, 15, 2.0)) + _rec(R_EOF, b""))
        nm = b"Data"
        glob_len = len(bof(5)) + 4 + 8 + len(nm) + 4
        bs = _rec(R_BOUNDSHEET, struct.pack("<IBBBB", glob_len, 0, 0, len(nm), 0) + nm)
        return bof(5) + bs + _rec(R_EOF, b"") + sheet
    assert Workbook(_ole_wrap([("Workbook", nested_stream())])).sheet("Data") == {(0, 0): 1.0, (1, 0): 2.0}
    n += 1
    # RK decoding
    assert decode_rk((1234 << 2) | 2) == 1234.0
    assert decode_rk((1234 << 2) | 3) == 12.34
    assert decode_rk(((-5 & 0x3FFFFFFF) << 2) | 2) == -5.0
    assert decode_rk(struct.unpack("<Q", struct.pack("<d", 1871.0))[0] >> 32) == 1871.0
    n += 1
    print(f"xls_biff8 self-test: {n} groups PASS")
    return True


def main(argv):
    if argv[:1] == ["--self-test"]:
        return 0 if self_test() else 1
    if not argv:
        print(__doc__)
        return 2
    with open(argv[0], "rb") as fh:
        wb = Workbook(fh.read())
    if len(argv) == 1:
        print("sheets:", wb.sheet_names())
        return 0
    cells = wb.sheet(argv[1])
    rows = sorted({r for r, _c in cells})
    for r in rows[:int(argv[2]) if len(argv) > 2 else 20]:
        print(r, [cells.get((r, c)) for c in range(0, 1 + max(c for rr, c in cells if rr == r))])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
