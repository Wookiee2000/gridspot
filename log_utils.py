"""
log_utils.py — pure-Python log matching for GridSpot (no QGIS imports).

  • normalise_call / base_call — callsign comparison rules
  • LogIndex                   — "worked before" look-ups over the whole log
  • find_dupes / dupe_of       — contest dupe rules since a start time (to an end)
  • filter_rows / sort_rows    — the Log tab's search, filters and sorting
  • next_serial                — contest serial number to send next

Design choices (also in README.md):
  • "Worked before" compares the base call: G4ABC, G4ABC/P, G4ABC/M and
    F/G4ABC are the same station.
  • Contest dupes compare the call exactly as logged (trimmed, upper case),
    because many contests count G4ABC/P as a different station from G4ABC.
  • Times are the log's ISO strings ("YYYY-MM-DDTHH:MM:SSZ"), which sort and
    compare correctly as text.  QSOs without a time never count as dupes.
"""

import fnmatch
import re
from collections import namedtuple

QsoRecord = namedtuple(
    "QsoRecord",
    "fid utc call band mode freq rst_sent rst_rcvd grid comment lon lat "
    "exch_sent exch_rcvd tx",
    # contest exchange (v0.2.9) and transmitter number (v0.3.3, "" = none);
    # older code passes 12 or 14 values
    defaults=("", "", ""),
)


def tx_text(value):
    """A transmitter number as the log shows it: "0"-"9", or "" for none
    (None, NULL, blank, or anything that is not a whole number 0-9)."""
    s = str(value if value is not None else "").strip()
    if s.endswith(".0"):                 # an integer field read as a float
        s = s[:-2]
    return s if s.isdigit() and len(s) == 1 else ""

RULE_BAND = "band"
RULE_BAND_MODE = "band_mode"
RULE_ONCE = "once"
DUPE_RULES = [   # (key, label) in the order shown in the dock
    (RULE_BAND, "Callsign per band"),
    (RULE_BAND_MODE, "Callsign per band and mode"),
    (RULE_ONCE, "Callsign once only"),
]
DUPE_RULE_KEYS = [k for k, _ in DUPE_RULES]

# Worked-before status of a spot
SPOT_NEW = "new"            # never worked
SPOT_NEW_BAND = "new_band"  # worked, but not on this band
SPOT_WORKED = "worked"      # worked on this band already


def normalise_call(call):
    """Callsign as compared for contest dupes: trimmed, upper case."""
    return str(call or "").strip().upper()


def _looks_like_call(part):
    return (len(part) >= 3 and any(c.isdigit() for c in part)
            and any(c.isalpha() for c in part))


def base_call(call):
    """The station's home call without portable prefixes/suffixes.

    G4ABC/P, G4ABC/M, G4ABC/QRP, F/G4ABC and EA8/G4ABC/P all give G4ABC.
    The longest '/'-separated part that has both letters and digits wins
    (ties: the first one); a call without '/' is returned as is.
    """
    s = normalise_call(call)
    if "/" not in s:
        return s
    parts = [p for p in s.split("/") if p]
    if not parts:
        return ""
    candidates = [p for p in parts if _looks_like_call(p)] or parts
    best = candidates[0]
    for p in candidates[1:]:
        if len(p) > len(best):
            best = p
    return best


def _band(b):
    return str(b or "").strip().lower()


def _mode(m):
    return str(m or "").strip().upper()


def format_utc(utc):
    """'2026-12-18T14:02:33Z' → '2026-12-18 14:02Z' (unknown formats as given)."""
    s = str(utc or "")
    if len(s) >= 16 and s[10] == "T":
        return f"{s[:10]} {s[11:16]}Z"
    return s


class WorkedInfo(namedtuple("WorkedInfo",
                            "count last band_count slot_count mode_count")):
    """Summary of earlier QSOs with one station.

    count       — QSOs with the base call (all bands/modes)
    last        — the most recent of them (QsoRecord) or None
    band_count  — of those, on the band asked about
    slot_count  — on that band and mode
    mode_count  — on that mode (any band)
    """

    @property
    def is_new(self):
        return self.count == 0

    def text(self, band="", mode=""):
        """One-line indicator for the Quick Log form."""
        if self.count == 0:
            return "New call"
        times = "once" if self.count == 1 else f"{self.count} times"
        last = self.last
        msg = (f"Worked {times} — last {format_utc(last.utc) or 'date unknown'} "
               f"on {last.band or '?'} {last.mode or '?'}")
        if base_call(last.call) != last.call:
            msg += f" as {last.call}"
        if band:
            if self.band_count == 0:
                msg += f" · new band ({band})"
            elif mode and self.slot_count == 0:
                msg += f" · new mode on {band} ({mode})"
            elif mode:
                msg += f" · worked on {band} {mode} before"
        return msg


class LogIndex:
    """Look-ups over every QSO in the log, keyed by base call."""

    def __init__(self, records=()):
        self.by_base = {}
        self.count = 0
        for r in records:
            self.add(r)

    def add(self, rec):
        self.by_base.setdefault(base_call(rec.call), []).append(rec)
        self.count += 1

    def records_for(self, call):
        return self.by_base.get(base_call(call), [])

    def worked(self, call, band="", mode=""):
        recs = self.records_for(call)
        if not recs:
            return WorkedInfo(0, None, 0, 0, 0)
        b, m = _band(band), _mode(mode)
        last = max(reversed(recs), key=lambda r: r.utc or "")   # ties: latest logged
        band_n = sum(1 for r in recs if _band(r.band) == b) if b else 0
        slot_n = sum(1 for r in recs if _band(r.band) == b and _mode(r.mode) == m) \
            if b and m else 0
        mode_n = sum(1 for r in recs if _mode(r.mode) == m) if m else 0
        return WorkedInfo(len(recs), last, band_n, slot_n, mode_n)

    def records_since(self, call, since_utc=None, end_utc=None):
        """QSOs with the base call of *call* at or after *since_utc* (all of
        them if *since_utc* is empty) and, with *end_utc* (v0.3.2), up to
        and including the end minute.  Times compared to the minute."""
        recs = self.records_for(call)
        if not since_utc and not end_utc:
            return recs
        return [r for r in recs if in_period(r.utc, since_utc, end_utc)]

    def spot_status(self, call, band, since_utc=None, end_utc=None):
        """SPOT_NEW, SPOT_NEW_BAND or SPOT_WORKED for a spotted station.
        With *since_utc* (contest mode) only QSOs since then count, and with
        *end_utc* only those up to the contest end."""
        recs = self.records_since(call, since_utc, end_utc)
        if not recs:
            return SPOT_NEW
        b = _band(band)
        if b and not any(_band(r.band) == b for r in recs):
            return SPOT_NEW_BAND
        return SPOT_WORKED

    def dupe_of(self, call, band, mode, rule, start_utc, end_utc=None):
        """Latest earlier QSO that makes *call* a dupe, or None.  With
        *end_utc* (v0.3.2) QSOs after the contest end are not counted."""
        exact = normalise_call(call)
        key = dupe_key(exact, band, mode, rule)
        best = None
        for r in self.records_for(exact):
            if not r.utc or (start_utc and r.utc < start_utc):
                continue
            if end_utc and not in_period(r.utc, None, end_utc):
                continue
            if dupe_key(r.call, r.band, r.mode, rule) != key:
                continue
            if best is None or r.utc >= best.utc:
                best = r
        return best


def dupe_key(call, band, mode, rule):
    """What must match for two QSOs to be dupes under *rule*."""
    c = normalise_call(call)
    if rule == RULE_ONCE:
        return (c,)
    if rule == RULE_BAND_MODE:
        return (c, _band(band), _mode(mode))
    return (c, _band(band))


def in_period(utc, start_utc, end_utc):
    """True if *utc* is in the inclusive period start_utc..end_utc, compared
    to the minute (no start / no end = open at that side).  A QSO with no
    time is never in.  (Also cabrillo.in_period.)"""
    u = str(utc or "")
    lo = (start_utc or "")[:16]
    hi = (end_utc or "")[:16]
    return bool(u) and u[:16] >= lo and (not hi or u[:16] <= hi)


def find_dupes(records, rule, start_utc, end_utc=None):
    """fids of the QSOs that are dupes under *rule* since *start_utc*.

    In time order, the first QSO for each key counts; every later one with
    the same key is a dupe.  QSOs before the start or without a time are
    ignored, and with *end_utc* (v0.3.2) so are QSOs after the end minute:
    they are neither dupes nor make contest QSOs dupes.
    """
    period = [r for r in records if r.utc and (not start_utc or r.utc >= start_utc)
              and (not end_utc or in_period(r.utc, None, end_utc))]
    period.sort(key=lambda r: (r.utc, r.fid if r.fid is not None else -1))
    seen, dupes = set(), set()
    for r in period:
        k = dupe_key(r.call, r.band, r.mode, rule)
        if k in seen:
            dupes.add(r.fid)
        else:
            seen.add(k)
    return dupes


def call_matcher(text):
    """Predicate on an upper-case callsign for the Log tab search box.

    Plain text is a case-insensitive substring; '*' and '?' make it a
    wildcard pattern over the whole call (e.g. 'G4*', '*/P').  Empty → None.
    """
    t = normalise_call(text)
    if not t:
        return None
    if "*" in t or "?" in t:
        rx = re.compile(fnmatch.translate(t))
        return lambda call: rx.match(call) is not None
    return lambda call: t in call


def filter_rows(records, order, text="", band="", mode="", only=None):
    """Indices from *order* (into *records*) that pass the filters.

    band/mode "" mean all; *only* is an optional set of fids (dupes only).
    """
    match = call_matcher(text)
    b, m = _band(band), _mode(mode)
    out = order
    if only is not None:
        out = [i for i in out if records[i].fid in only]
    if b:
        out = [i for i in out if _band(records[i].band) == b]
    if m:
        out = [i for i in out if _mode(records[i].mode) == m]
    if match is not None:
        out = [i for i in out if match(records[i].call)]
    return list(out)


def _freq_key(r):
    try:
        return (0, float(r.freq))
    except (TypeError, ValueError):
        return (1, 0.0)


SORT_KEYS = {
    "utc": lambda r: r.utc or "",
    "call": lambda r: r.call,
    "band": lambda r: r.band or "",
    "mode": lambda r: r.mode or "",
    "freq": _freq_key,
    "rst_sent": lambda r: r.rst_sent or "",
    "rst_rcvd": lambda r: r.rst_rcvd or "",
    "grid": lambda r: r.grid or "",
    "comment": lambda r: r.comment or "",
    "exch_sent": lambda r: r.exch_sent or "",
    "exch_rcvd": lambda r: r.exch_rcvd or "",
    "tx": lambda r: r.tx or "",
}


def sort_rows(records, field, descending=False):
    """Indices into *records* sorted by *field* (ties: by time, then fid)."""
    key = SORT_KEYS[field]
    idx = list(range(len(records)))
    # stable two-pass sort: secondary key first
    idx.sort(key=lambda i: (records[i].utc or "", records[i].fid or 0), reverse=descending)
    if field != "utc":
        idx.sort(key=lambda i: key(records[i]), reverse=descending)
    return idx


def next_serial(records, start_utc="", width=3, leading=False):
    """Serial number to send next in a contest: one more than the highest
    all-digit 'Exch sent' since *start_utc*, zero-padded to *width*
    ('001' for the first QSO; '1000' after '999').  With *leading* only the
    first field of 'Exch sent' counts ('012 NL' → 12), for exchanges that
    are a serial plus a fixed part."""
    top = 0
    for r in records:
        sent = str(r.exch_sent or "").strip()
        if leading:
            sent = (sent.split() or [""])[0]
        if sent.isdigit() and r.utc and (not start_utc or r.utc >= start_utc):
            top = max(top, int(sent))
    return str(top + 1).zfill(width)
