"""
cabrillo.py — Cabrillo 3.0 contest log writer and dupe sheet (no QGIS imports).

Follows the WWROF Cabrillo specification v3 (https://wwrof.org/cabrillo/):
header tags, then one QSO: line per contact in time order, between
START-OF-LOG: 3.0 and END-OF-LOG:.  QSO lines use the spec's
contest-independent template:

                              --------info sent------- -------info rcvd--------
    QSO: freq  mo date       time call          rst exch   call          rst exch
    QSO: ***** ** yyyy-mm-dd nnnn ************* nnn ****** ************* nnn ******

Choices (also in README.md):
  • freq: actual frequency in kHz below 30 MHz (from freq_khz); if missing,
    the band designator (7000 for 40m).  50 MHz and up always use the band
    designator (50, 70, 144, 222, 432, 1.2G, ...), as the spec requires.
  • mode: CW→CW; SSB/USB/LSB/AM→PH; FM→FM; RTTY→RY; FT8/FT4/PSK/other
    data modes→DG.
  • Lines end CR LF and the file is plain ASCII: accented letters in header
    text are transliterated (Siân → Sian) and reported as warnings.
  • Dupes are written (organisers remove them) unless leave_out_dupes.
  • If no QSO in the period has an RST, or none has an exchange, those
    columns are left out of every line; a QSO missing one that others have
    gets "-" so the columns stay aligned, with a warning.
  • Transmitter ID (v0.3.3): the spec's last QSO column "t" (0 or 1) is
    written only for multi-operator one- or two-transmitter entries
    (CATEGORY-OPERATOR: MULTI-OP with CATEGORY-TRANSMITTER: ONE or TWO, i.e.
    M/S and M/2).  Single-op and multi-multi logs never get it.  A QSO with
    no transmitter number gets "?" and a warning.
"""

import re
import unicodedata
from collections import Counter, OrderedDict, namedtuple
from datetime import datetime, timedelta, timezone

try:                     # inside the plugin package
    from . import log_utils as lu
except ImportError:      # loaded on its own (unit tests)
    import log_utils as lu

VERSION = "3.0"
EOL = "\r\n"

# Header choices (spec "Common Tags").  "" = tag not written.
CATEGORY_CHOICES = OrderedDict([
    ("CATEGORY-OPERATOR", ["SINGLE-OP", "MULTI-OP", "CHECKLOG"]),
    ("CATEGORY-ASSISTED", ["NON-ASSISTED", "ASSISTED"]),
    ("CATEGORY-BAND", ["ALL", "160M", "80M", "40M", "20M", "15M", "10M", "6M", "4M",
                       "2M", "222", "432", "902", "1.2G", "2.3G", "3.4G", "5.7G",
                       "10G", "24G", "47G", "75G", "122G", "134G", "241G", "LIGHT",
                       "VHF-3-BAND", "VHF-FM-ONLY"]),
    ("CATEGORY-MODE", ["MIXED", "CW", "SSB", "DIGI", "RTTY", "FM"]),
    ("CATEGORY-POWER", ["LOW", "HIGH", "QRP"]),
    ("CATEGORY-STATION", ["FIXED", "PORTABLE", "MOBILE", "DISTRIBUTED", "ROVER",
                          "ROVER-LIMITED", "ROVER-UNLIMITED", "EXPEDITION", "HQ",
                          "SCHOOL", "EXPLORER"]),
    ("CATEGORY-TRANSMITTER", ["ONE", "TWO", "LIMITED", "UNLIMITED", "SWL", ""]),
])
CATEGORY_DEFAULTS = {k: v[0] for k, v in CATEGORY_CHOICES.items()}

# Transmitter number (v0.3.3).  WWROF QSO data page: "t" identifies the
# RUN/MULT or RUN1/RUN2 station in one- or two-transmitter categories (M/2,
# CQ WW M/S); it is 0 or 1 and is not used for single-op or multi-multi.
TX_ID_TRANSMITTERS = ("ONE", "TWO")          # with MULTI-OP: column required
TX_ID_VALUES = ("0", "1")
MULTI_TRANSMITTERS = ("ONE", "TWO", "LIMITED", "UNLIMITED")   # Quick Log Tx box
TX_MAX = 9                                   # stored range when no column is written


def _cat(header, tag):
    return str((header or {}).get(tag, "") or "").strip().upper()


def tx_id_required(header):
    """True if the Cabrillo QSO lines need the transmitter ID column."""
    return (_cat(header, "CATEGORY-OPERATOR") == "MULTI-OP"
            and _cat(header, "CATEGORY-TRANSMITTER") in TX_ID_TRANSMITTERS)


def multi_transmitter(header):
    """True for a multi-operator entry with a transmitter category: the
    Quick Log offers a transmitter number for each QSO."""
    return (_cat(header, "CATEGORY-OPERATOR") == "MULTI-OP"
            and _cat(header, "CATEGORY-TRANSMITTER") in MULTI_TRANSMITTERS)


def tx_range(header):
    """(lowest, highest) transmitter number for the category: 0-1 where the
    Cabrillo column is written, else 0-9 (kept in the log and ADIF only)."""
    return (0, 1) if tx_id_required(header) else (0, TX_MAX)


def missing_tx(records):
    """QSOs (from *records*) with no transmitter number."""
    return [r for r in records if not lu.tx_text(getattr(r, "tx", ""))]

TEXT_TAGS = ["CALLSIGN", "CONTEST", "GRID-LOCATOR", "LOCATION", "CLUB", "NAME",
             "ADDRESS", "EMAIL", "OPERATORS", "SOAPBOX", "CLAIMED-SCORE"]
CONTEST_EXAMPLES = ["RSGB-80M-CC", "RSGB-IOTA", "ARRL-DX-CW", "ARRL-DX-SSB",
                    "CQ-WW-CW", "CQ-WW-SSB", "CQ-WPX-CW", "CQ-WPX-SSB", "IARU-HF",
                    "UKEICC-80M", "WAG"]

# Mode → Cabrillo mode code
_MODE_MAP = {"CW": "CW", "SSB": "PH", "USB": "PH", "LSB": "PH", "AM": "PH", "PH": "PH",
             "FM": "FM", "RTTY": "RY", "RY": "RY"}

# Band → designator used when there is no frequency (HF) and always for 50 MHz+.
# 60/30/17/12 m have no designator in the spec (no contests there): their lower
# edge in kHz is used, which the spec allows ("actual frequency in kHz").
BAND_DESIGNATORS = OrderedDict([
    ("160m", "1800"), ("80m", "3500"), ("60m", "5351"), ("40m", "7000"),
    ("30m", "10100"), ("20m", "14000"), ("17m", "18068"), ("15m", "21000"),
    ("12m", "24890"), ("10m", "28000"),
    ("6m", "50"), ("4m", "70"), ("2m", "144"), ("1.25m", "222"), ("70cm", "432"),
    ("33cm", "902"), ("23cm", "1.2G"), ("13cm", "2.3G"), ("9cm", "3.4G"),
    ("6cm", "5.7G"), ("3cm", "10G"), ("1.25cm", "24G"), ("6mm", "47G"),
    ("4mm", "75G"), ("2.5mm", "122G"), ("2mm", "134G"), ("1mm", "241G"),
])
_HF_BANDS = {"160m", "80m", "60m", "40m", "30m", "20m", "17m", "15m", "12m", "10m"}
# kHz ranges, to find the band when only a frequency is logged
_BAND_EDGES = [("160m", 1800, 2000), ("80m", 3500, 4000), ("60m", 5250, 5450),
               ("40m", 7000, 7300), ("30m", 10100, 10150), ("20m", 14000, 14350),
               ("17m", 18068, 18168), ("15m", 21000, 21450), ("12m", 24890, 24990),
               ("10m", 28000, 29700), ("6m", 50000, 54000), ("4m", 70000, 71000),
               ("2m", 144000, 148000), ("1.25m", 222000, 225000),
               ("70cm", 420000, 450000), ("33cm", 902000, 928000),
               ("23cm", 1240000, 1300000)]

# Common non-ASCII letters NFKD does not split into letter + accent
_TRANSLIT = {"ß": "ss", "æ": "ae", "Æ": "AE", "ø": "o", "Ø": "O", "œ": "oe",
             "Œ": "OE", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "þ": "th",
             "Þ": "TH", "ð": "d", "Ð": "D", "ı": "i", "‘": "'", "’": "'",
             "‚": "'", "“": '"', "”": '"', "„": '"', "–": "-", "—": "-",
             "…": "...", "€": "EUR", "£": "GBP", "°": " deg", "\u00a0": " "}

# RSGB IOTA Contest: header lines the RSGB documents for RSGB-IOTA logs
# (written only when build_log gets an *iota* dict, i.e. the RSGB IOTA preset).
# Sources checked 2026-12-18:
#   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
#     ("RSGB IOTA Contest" notes 1-9 and example log):
#     1. "IOTA-ISLAND-NAME:" is omitted for WORLD stations.
#     2. "CATEGORY-LOCATION: NON-DXPEDITION" for fixed island stations,
#        "DXPEDITION" for island dxpeditions, "WORLD" for world stations.
#     6. "CATEGORY-OVERLAY: NEWCOMER" if applicable.
#     8. Single-operator entries: "CATEGORY-TIME: 12-HOURS" or "24-HOURS".
#   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=iota
#     (rule 4: Island Station - Fixed / - DXpedition, World Station; NEWCOMER
#     overlay for single operators first licensed < 3 years; 12 or 24 hours)
#   https://wwrof.org/cabrillo/cabrillo-v3-header/ (CATEGORY-TIME values;
#     LOCATION "is required for RSGB-IOTA contest and includes Island Name
#     (not IOTA reference number)"; tags may be in any order)
# The island's IOTA reference has no header tag: it goes in the QSO lines'
# sent exchange (templates.shtml: ex2 "aa-nnn", "------" for world stations).
IOTA_LOCATIONS = ["NON-DXPEDITION", "DXPEDITION", "WORLD"]
IOTA_TIMES = ["24-HOURS", "12-HOURS"]
IOTA_OVERLAY = "NEWCOMER"
IOTA_DEFAULTS = {"location": "WORLD", "island_name": "", "reference": "",
                 "time": "24-HOURS", "newcomer": False}

ExportResult = namedtuple(
    "ExportResult", "text written dupes per_band warnings skipped period_count")
DupeEntry = namedtuple("DupeEntry", "qso original")


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def to_ascii(text):
    """(ascii_text, changed): transliterate accents and typographic marks;
    anything left over becomes '?'.  Control characters become spaces."""
    s = str(text or "")
    out = []
    for ch in s:
        if ord(ch) < 128:
            out.append(" " if ch in "\t\r\n" else ch)
            continue
        if ch in _TRANSLIT:
            out.append(_TRANSLIT[ch])
            continue
        base = "".join(c for c in unicodedata.normalize("NFKD", ch)
                       if not unicodedata.combining(c))
        out.append(base if base and all(ord(c) < 128 for c in base) else "?")
    res = "".join(out)
    return res, res != s


def cabrillo_mode(mode, overrides=None):
    """Cabrillo mode code for a logged mode ('' if no mode is logged).
    *overrides* (logged mode → code) comes from a contest preset."""
    m = str(mode or "").strip().upper()
    if not m:
        return ""
    if overrides and m in overrides:
        return overrides[m]
    return _MODE_MAP.get(m, "DG")     # FT8, FT4, PSK31, JS8, OLIVIA, ... = digital


def band_of(band, freq_khz):
    """Band label ('40m') from the logged band, or from the frequency."""
    b = str(band or "").strip().lower()
    if b in BAND_DESIGNATORS:
        return b
    khz = _khz(freq_khz)
    if khz is not None:
        for name, low, high in _BAND_EDGES:
            if low <= khz <= high:
                return name
    return b


def _khz(freq_khz):
    try:
        v = float(str(freq_khz).strip())
    except (TypeError, ValueError):
        return None
    return v if v > 0 else None


def cabrillo_freq(band, freq_khz):
    """(freq text, used_band_designator).  '' if neither band nor freq known."""
    b = band_of(band, freq_khz)
    khz = _khz(freq_khz)
    if khz is not None and khz < 30000:
        return str(int(khz + 0.5)), False       # half up: 7012.5 → 7013
    if b in BAND_DESIGNATORS:
        return BAND_DESIGNATORS[b], True
    if khz is not None:                      # unknown band: the frequency as given
        return str(int(khz + 0.5)), False
    return "", True


def clean_call(call):
    """Callsign with only the characters the spec allows (A-Z, 0-9, /)."""
    return re.sub(r"[^A-Z0-9/]", "", lu.normalise_call(call))


def split_utc(utc):
    """'2026-12-18T14:05:33Z' → ('2026-12-18', '1405'); None if unusable."""
    m = re.match(r"^(\d{4}-\d{2}-\d{2})[T ](\d{2}):(\d{2})", str(utc or ""))
    return (m.group(1), m.group(2) + m.group(3)) if m else None


# Inclusive-to-the-minute test, shared with the live contest dupe check
in_period = lu.in_period


def select_period(records, start_utc, end_utc):
    """QSOs with start_utc <= time <= end_utc, in time order (ties: fid).
    Times are compared to the minute, as Cabrillo logs them."""
    out = [r for r in records if in_period(r.utc, start_utc, end_utc)]
    out.sort(key=lambda r: (r.utc, r.fid if r.fid is not None else -1))
    return out


def dupe_entries(period_records, rule):
    """[(dupe QSO, the earlier QSO it duplicates)] in time order.  Uses the
    same rule and ordering as log_utils.find_dupes."""
    first, out = {}, []
    for r in period_records:
        k = lu.dupe_key(r.call, r.band, r.mode, rule)
        if k in first:
            out.append(DupeEntry(r, first[k]))
        else:
            first[k] = r
    return out


def rule_label(rule):
    return dict(lu.DUPE_RULES).get(rule, rule)


def _wrap(text, width):
    """Split *text* into lines of at most *width* characters, on spaces."""
    lines = []
    for para in str(text or "").splitlines():
        words, cur = para.split(), ""
        for w in words:
            while len(w) > width:
                if cur:
                    lines.append(cur)
                    cur = ""
                lines.append(w[:width])
                w = w[width:]
            if not cur:
                cur = w
            elif len(cur) + 1 + len(w) <= width:
                cur += " " + w
            else:
                lines.append(cur)
                cur = w
        if cur:
            lines.append(cur)
    return lines


def fmt_period(start_utc, end_utc):
    def one(u):
        p = split_utc(u)
        return f"{p[0]} {p[1]}" if p else "?"
    return f"{one(start_utc)} to {one(end_utc)} UTC"


# ---------------------------------------------------------------------------
# Contest period (v0.2.14)
# ---------------------------------------------------------------------------
# The period is inclusive at both ends, to the minute: a QSO at 23:59:59 on
# the end minute is in; one at the minute after is out.  All times are UTC.

PeriodSplit = namedtuple("PeriodSplit", "inside outside no_time")


def parse_utc(utc):
    """'2026-12-18T14:05...' or '2026-12-18 14:05' → aware datetime (to the
    minute), or None."""
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})", str(utc or ""))
    if not m:
        return None
    try:
        return datetime(*(int(g) for g in m.groups()), tzinfo=timezone.utc)
    except ValueError:
        return None


def iso_utc(dt):
    """Aware or naive (taken as UTC) datetime → '2026-12-18T14:05:00Z'."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:00Z")


def end_from_duration(start_utc, minutes):
    """End of a period that starts at *start_utc* and lasts *minutes*.  The
    end is inclusive, so a 48 h contest from 0000 Saturday ends at 2359
    Sunday (start + duration − 1 minute).  None if unusable."""
    start = parse_utc(start_utc)
    if start is None or not minutes or minutes <= 0:
        return None
    return iso_utc(start + timedelta(minutes=int(minutes) - 1))


def period_split(records, start_utc, end_utc):
    """PeriodSplit(inside, outside, no_time): QSOs inside the inclusive
    period (as select_period), outside it, and with no usable time."""
    inside = select_period(records, start_utc, end_utc)
    ids = {id(r) for r in inside}
    no_time = [r for r in records if not r.utc]
    outside = [r for r in records if r.utc and id(r) not in ids]
    return PeriodSplit(inside, outside, no_time)


def period_split_dicts(records, start_utc, end_utc, key="utc_datetime"):
    """(inside, left_out) for QSO dicts (ADIF export, v0.3.1): the same
    inclusive-to-the-minute test as period_split, but the log's order is
    kept.  QSOs with no time are left out."""
    inside, left_out = [], []
    for rec in records:
        (inside if in_period(rec.get(key), start_utc, end_utc) else left_out).append(rec)
    return inside, left_out


def missing_exchange(period_records):
    """QSOs in the period with no received exchange."""
    return [r for r in period_records if not str(r.exch_rcvd or "").strip()]


def default_period(records, contest_start=None, now=None, duration=None,
                   contest_on=True):
    """(start_utc, end_utc, reason) for the export dialog.

    1. contest mode's recorded start.  With contest mode on: start → start +
       duration (end minute included), or → now when there is no duration or
       that end is still to come.  With contest mode off, the recorded start
       is used only if QSOs with exchange data were logged since it: the end
       is then the latest of those (capped at start + duration);
    2. else the earliest and latest QSO on the most recent UTC day that has
       contest exchange data;
    3. else the last 24 hours.
    reason is "contest_start", "exchange_day" or "last_24h"."""
    now = now or datetime.now(timezone.utc)
    now_min = now.replace(second=0, microsecond=0)
    with_exch = [r for r in records if parse_utc(r.utc)
                 and (str(r.exch_rcvd or "").strip() or str(r.exch_sent or "").strip())]
    cs = parse_utc(contest_start)
    if cs is not None:
        start = iso_utc(cs)
        cap = parse_utc(end_from_duration(start, duration)) if duration else None
        if contest_on:
            end = min(x for x in (cap, now_min) if x is not None)
            return start, iso_utc(max(end, cs)), "contest_start"
        since = [parse_utc(r.utc) for r in with_exch if parse_utc(r.utc) >= cs]
        if since:
            end = max(since)
            if cap is not None:
                end = min(end, cap)
            return start, iso_utc(max(end, cs)), "contest_start"
    if with_exch:
        day = max(r.utc[:10] for r in with_exch)
        times = sorted(parse_utc(r.utc) for r in with_exch if r.utc[:10] == day)
        return iso_utc(times[0]), iso_utc(times[-1]), "exchange_day"
    return iso_utc(now_min - timedelta(hours=24)), iso_utc(now_min), "last_24h"


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------

def normalise_iota(iota):
    """*iota* dict with every key, upper-case values and a known location."""
    v = dict(IOTA_DEFAULTS)
    v.update({k: val for k, val in (iota or {}).items() if k in IOTA_DEFAULTS})
    v["location"] = str(v["location"] or "").strip().upper()
    v["time"] = str(v["time"] or "").strip().upper()
    v["island_name"] = str(v["island_name"] or "").strip()
    v["reference"] = str(v["reference"] or "").strip().upper()
    v["newcomer"] = bool(v["newcomer"])
    return v


def is_island(iota):
    return normalise_iota(iota)["location"] in ("NON-DXPEDITION", "DXPEDITION")


def _ref_key(ref):
    """'EU-005' and 'EU005' compare equal."""
    return str(ref or "").strip().upper().replace("-", "")


def header_lines(header, created_by, warnings, iota=None):
    """Header tag lines (without START/END) from the *header* dict.
    *iota* (RSGB IOTA preset only) adds the IOTA header lines.
    Problems are appended to *warnings*."""
    h = {k: str(v or "").strip() for k, v in (header or {}).items()}
    lines = []

    def text(tag, value):
        value, changed = to_ascii(value)
        if changed:
            warnings.append(f"{tag}: non-ASCII characters written as \"{value}\".")
        return value.strip()

    def add(tag, value):
        if value:
            lines.append(f"{tag}: {value}")

    add("CREATED-BY", text("CREATED-BY", created_by))
    contest = text("CONTEST", h.get("CONTEST", "")).upper().replace(" ", "-")
    if contest and (not re.match(r"^[A-Z0-9-]+$", contest) or len(contest) > 32):
        warnings.append(f"CONTEST \"{contest}\": the spec allows only A-Z, 0-9 and '-', "
                        "up to 32 characters.")
    add("CONTEST", contest)
    call = text("CALLSIGN", h.get("CALLSIGN", "")).upper()
    if call != clean_call(call):
        warnings.append(f"CALLSIGN \"{call}\": only A-Z, 0-9 and / are allowed.")
    add("CALLSIGN", call)
    iv = normalise_iota(iota) if iota is not None else None
    island = ""
    if iv is not None and iv["location"] != "WORLD":
        island = text("IOTA-ISLAND-NAME", iv["island_name"])
    location = text("LOCATION", h.get("LOCATION", ""))
    if island and not location:
        location = island           # WWROF: LOCATION = island name for RSGB-IOTA
    elif island and location.upper() == "DX":
        warnings.append("LOCATION is DX: for the RSGB IOTA the Cabrillo spec gives the "
                        "island name there.")
    add("LOCATION", location)
    add("GRID-LOCATOR", text("GRID-LOCATOR", h.get("GRID-LOCATOR", "")).upper())
    if iv is not None:
        add("IOTA-ISLAND-NAME", island)           # left out for World stations
        loc = iv["location"]
        if loc not in IOTA_LOCATIONS:
            warnings.append(f"CATEGORY-LOCATION \"{loc}\" is not one of "
                            f"{', '.join(IOTA_LOCATIONS)}.")
        add("CATEGORY-LOCATION", loc)
    for tag, choices in CATEGORY_CHOICES.items():
        value = h.get(tag, CATEGORY_DEFAULTS[tag]).upper()
        if value and value not in choices:
            warnings.append(f"{tag} \"{value}\" is not a value from the spec.")
        add(tag, value)
    if iv is not None:
        if iv["newcomer"]:
            add("CATEGORY-OVERLAY", IOTA_OVERLAY)
        if iv["time"] and iv["time"] not in IOTA_TIMES:
            warnings.append(f"CATEGORY-TIME \"{iv['time']}\" is not one of "
                            f"{', '.join(IOTA_TIMES)}.")
        add("CATEGORY-TIME", iv["time"])
    score = h.get("CLAIMED-SCORE", "").replace(",", "").replace(" ", "")
    if score and not score.isdigit():
        warnings.append(f"CLAIMED-SCORE \"{score}\" is not a whole number: left out.")
        score = ""
    add("CLAIMED-SCORE", score)
    add("CLUB", text("CLUB", h.get("CLUB", "")))
    ops = text("OPERATORS", h.get("OPERATORS", "")).upper()
    for line in _wrap(ops.replace(",", " "), 75 - len("OPERATORS: ")):
        add("OPERATORS", line)
    name = text("NAME", h.get("NAME", ""))
    if len(name) > 75:
        warnings.append("NAME is longer than the 75 characters the spec allows.")
    add("NAME", name)
    addr = [text("ADDRESS", a).strip() for a in h.get("ADDRESS", "").splitlines()]
    addr = [a for a in addr if a]
    if len(addr) > 6:
        warnings.append("ADDRESS has more than the 6 lines the spec allows.")
    if any(len(a) > 45 for a in addr):
        warnings.append("An ADDRESS line is longer than the 45 characters the spec allows.")
    for a in addr:
        add("ADDRESS", a)
    email = text("EMAIL", h.get("EMAIL", ""))
    if email and not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", email):
        warnings.append(f"EMAIL \"{email}\" does not look like an email address.")
    add("EMAIL", email)
    for line in _wrap(text("SOAPBOX", h.get("SOAPBOX", "")), 75):
        add("SOAPBOX", line)
    return lines


# ---------------------------------------------------------------------------
# QSO lines
# ---------------------------------------------------------------------------

def qso_line(freq, mode, date, time, mycall, rst_s, exch_s, call, rst_r, exch_r,
             with_rst=True, with_exch=True, tx=None):
    """One QSO: line in the spec's column template.  Values wider than their
    column push the rest right (the spec only needs one space between)."""
    sent = [f"{mycall:<13}"]
    rcvd = [f"{call:<13}"]
    if with_rst:
        sent.append(f"{rst_s:>3}")
        rcvd.append(f"{rst_r:>3}")
    if with_exch:                   # a list = several exchange fields (CQ WW RTTY)
        if isinstance(exch_s, (list, tuple)):
            exch_s = " ".join(exch_s)
        if isinstance(exch_r, (list, tuple)):
            exch_r = " ".join(exch_r)
        sent.append(f"{exch_s:<6}")
        rcvd.append(f"{exch_r:<6}")
    parts = [f"QSO: {freq:>5}", f"{mode:<2}", date, time] + sent + rcvd
    if tx is not None:
        parts.append(str(tx))
    return " ".join(parts).rstrip()


def _field(value, warnings_set, what):
    v, changed = to_ascii(str(value or "").strip().upper())
    v = re.sub(r"\s+", "-", v.strip())       # a space would split the field
    if changed:
        warnings_set.add(what)
    return v


def _tokens(value, n, warnings_set, what, pad="-"):
    """The exchange as exactly *n* fields: split on spaces, missing ones
    *pad* (RSGB: '--' for no district, '------' for no IOTA reference),
    extra ones joined to the last with '-'."""
    v, changed = to_ascii(str(value or "").strip().upper())
    if changed:
        warnings_set.add(what)
    parts = v.split()
    if not parts:
        return []
    if len(parts) > n:
        parts = parts[:n - 1] + ["-".join(parts[n - 1:])]
    return parts + [pad] * (n - len(parts))


def iota_warnings(iota, header=None):
    """Gentle warnings for the IOTA group (never block the export)."""
    iv = normalise_iota(iota)
    out = []
    if iv["location"] != "WORLD":
        if not iv["reference"]:
            out.append("Island station, but no IOTA reference is given: island "
                       "stations send their reference (e.g. EU-005).")
        elif not re.match(r"^(AF|AN|AS|EU|NA|OC|SA)-?\d{3}$", iv["reference"]):
            out.append(f"IOTA reference \"{iv['reference']}\" does not look like "
                       "EU-005 (continent and three digits).")
        if not iv["island_name"]:
            out.append("Island station, but no island name is given for "
                       "IOTA-ISLAND-NAME.")
    if iv["newcomer"] and str((header or {}).get("CATEGORY-OPERATOR", "")
                              ).upper() not in ("", "SINGLE-OP"):
        out.append("The NEWCOMER overlay is for single-operator entries only.")
    if (_cat(header, "CATEGORY-OPERATOR") == "MULTI-OP"
            and _cat(header, "CATEGORY-TRANSMITTER") not in TX_ID_TRANSMITTERS):
        out.append("RSGB IOTA multi-operator entries are MULTI-1 (Category transmitter "
                   "ONE) or MULTI-2 (TWO), with a transmitter number on every QSO line: "
                   "choose ONE or TWO.")
    return out


def iota_from_parsed(header, qsos):
    """IOTA values read back from parse_log() output: header tags, plus the
    reference most often sent in the QSO lines (field 8, after the serial)."""
    def first(tag):
        return (header.get(tag) or [""])[0]
    refs = Counter(q[7] for q in qsos
                   if len(q) > 7 and q[7].strip("-") and re.match(r"^[A-Z]{2}-?\d{3}$", q[7]))
    return normalise_iota({
        "location": first("CATEGORY-LOCATION"),
        "island_name": first("IOTA-ISLAND-NAME"),
        "time": first("CATEGORY-TIME"),
        "newcomer": first("CATEGORY-OVERLAY").upper() == IOTA_OVERLAY,
        "reference": refs.most_common(1)[0][0] if refs else "",
    })


def build_log(records, header, start_utc, end_utc, rule=lu.RULE_BAND,
              leave_out_dupes=False, created_by="GridSpot", exch_tokens=1,
              mode_codes=None, exch_pad="-", iota=None):
    """Cabrillo text for the QSOs in [start_utc, end_utc].

    *exch_tokens*, *mode_codes* and *exch_pad* come from a contest preset:
    the number of space-separated exchange fields (CQ WW RTTY: 2, "14 DX"),
    mode code overrides (RSGB: PSK63 → PS) and the filler for a missing
    second field (RSGB-160: "--").  The defaults give the v0.2.9 output.
    *iota* (RSGB IOTA preset only; see IOTA_DEFAULTS) adds the IOTA header
    lines and checks the sent reference; None leaves the output unchanged.

    Returns ExportResult(text, written, dupes, per_band, warnings, skipped,
    period_count): *written* QSO lines, *dupes* = number of dupes in the
    period (written or left out), *per_band* Counter of written QSOs,
    *skipped* QSOs left out because they cannot be written (no time).
    """
    warnings = []
    no_time = sum(1 for r in records if not split_utc(r.utc))
    period = select_period(records, start_utc, end_utc)
    dupe_ids = {id(d.qso) for d in dupe_entries(period, rule)}
    mycall = clean_call((header or {}).get("CALLSIGN", ""))

    rows = [r for r in period if not (leave_out_dupes and id(r) in dupe_ids)]
    with_rst = any(str(r.rst_sent or "").strip() or str(r.rst_rcvd or "").strip()
                   for r in rows)
    with_exch = any(str(r.exch_sent or "").strip() or str(r.exch_rcvd or "").strip()
                    for r in rows)
    with_tx = tx_id_required(header)
    n_notx = n_badtx = 0

    per_band = Counter()
    lines, n_nofreq, n_nomode, n_noexch, n_norst, n_badcall = [], 0, 0, 0, 0, 0
    nonascii = set()
    nofreq_bands = OrderedDict()
    for r in rows:
        date, time = split_utc(r.utc)
        band = band_of(r.band, r.freq)
        freq, designator = cabrillo_freq(band, r.freq)
        if designator and band in _HF_BANDS:
            n_nofreq += 1
            nofreq_bands[band] = freq
        if not freq:
            n_nofreq += 1
            freq = "?"
        mode = cabrillo_mode(r.mode, mode_codes)
        if not mode:
            n_nomode += 1
            mode = "??"
        call = clean_call(r.call)
        if call != lu.normalise_call(r.call):
            n_badcall += 1
        rst_s = _field(r.rst_sent, nonascii, "RST") or "-"
        rst_r = _field(r.rst_rcvd, nonascii, "RST") or "-"
        if exch_tokens > 1:
            empty = ["-"] + [exch_pad] * (exch_tokens - 1)
            exch_s = _tokens(r.exch_sent, exch_tokens, nonascii, "exchange",
                             exch_pad) or empty
            exch_r = _tokens(r.exch_rcvd, exch_tokens, nonascii, "exchange",
                             exch_pad) or empty
        else:
            exch_s = _field(r.exch_sent, nonascii, "exchange") or "-"
            exch_r = _field(r.exch_rcvd, nonascii, "exchange") or "-"
        if with_rst and "-" in (rst_s, rst_r) and not (r.rst_sent and r.rst_rcvd):
            n_norst += 1
        if with_exch and (not str(r.exch_sent or "").strip()
                          or not str(r.exch_rcvd or "").strip()):
            n_noexch += 1
        tx = None
        if with_tx:
            tx = lu.tx_text(getattr(r, "tx", ""))
            if not tx:
                n_notx += 1
                tx = "?"
            elif tx not in TX_ID_VALUES:
                n_badtx += 1
        lines.append(qso_line(freq, mode, date, time, mycall, rst_s, exch_s, call,
                              rst_r, exch_r, with_rst, with_exch, tx))
        per_band[band or "?"] += 1

    if not mycall:
        warnings.append("No CALLSIGN: the QSO lines have no sent callsign.")
    if n_nofreq:
        used = ", ".join(f"{f} for {b}" for b, f in nofreq_bands.items())
        warnings.append(f"{n_nofreq} QSO(s) have no frequency"
                        + (f": band designator written ({used})." if used else "."))
    if n_nomode:
        warnings.append(f"{n_nomode} QSO(s) have no mode: written as '??' — "
                        "correct them before submitting.")
    if rows and not with_exch:
        warnings.append("No contest exchange is logged for any QSO: the exchange "
                        "columns are left out (RST only).")
    if n_noexch:
        warnings.append(f"{n_noexch} QSO(s) are missing the sent or received exchange "
                        "(written as '-').")
    if n_norst:
        warnings.append(f"{n_norst} QSO(s) are missing an RST (written as '-').")
    if n_badcall:
        warnings.append(f"{n_badcall} callsign(s) had characters other than A-Z, 0-9 "
                        "and / removed.")
    if n_notx:
        warnings.append(f"{n_notx} QSO(s) have no transmitter number: written as '?' — "
                        "set 0 or 1 before submitting.")
    if n_badtx:
        warnings.append(f"{n_badtx} QSO(s) have a transmitter number other than 0 or 1, "
                        "which the Cabrillo spec does not allow.")
    for what in sorted(nonascii):
        warnings.append(f"Non-ASCII characters in a QSO {what} were transliterated.")
    if no_time:
        warnings.append(f"{no_time} QSO(s) in the log have no date/time and cannot be "
                        "exported.")

    if iota is not None:
        iv = normalise_iota(iota)
        warnings.extend(iota_warnings(iv, header))
        sent_refs = [(_tokens(r.exch_sent, 2, set(), "x") or ["", ""])[1] for r in rows]
        if iv["location"] != "WORLD" and iv["reference"]:
            n_other = sum(1 for ref in sent_refs if _ref_key(ref) != _ref_key(iv["reference"]))
            if n_other:
                warnings.append(f"{n_other} QSO(s) do not send your IOTA reference "
                                f"{iv['reference']} in Exch Sent.")
        elif iv["location"] == "WORLD":
            n_ref = sum(1 for ref in sent_refs if ref.strip("-"))
            if n_ref:
                warnings.append(f"World station, but {n_ref} QSO(s) send an IOTA "
                                "reference in Exch Sent.")

    out = [f"START-OF-LOG: {VERSION}"]
    out += header_lines(header, created_by, warnings, iota)
    out += lines
    out.append("END-OF-LOG:")
    text = EOL.join(out) + EOL
    return ExportResult(text, len(lines), len(dupe_ids), per_band, warnings,
                        no_time, len(period))


# ---------------------------------------------------------------------------
# Dupe sheet
# ---------------------------------------------------------------------------

def band_sort_key(band):
    """Sort bands low to high (160m first); unknown bands last."""
    keys = list(BAND_DESIGNATORS)
    return (keys.index(band) if band in keys else len(keys), band)


def build_dupe_sheet(records, header, start_utc, end_utc, rule=lu.RULE_BAND,
                     cols=5):
    """Plain-text dupe sheet: calls worked per band (and mode, for the
    'per band and mode' rule) in alphabetical order with counts, then
    every dupe with the earlier QSO it duplicates."""
    h = header or {}
    period = select_period(records, start_utc, end_utc)
    dupes = dupe_entries(period, rule)
    dupe_ids = {id(d.qso) for d in dupes}

    groups = {}
    for r in period:
        band = band_of(r.band, r.freq) or "?"
        key = (band, lu.normalise_call(r.mode)) if rule == lu.RULE_BAND_MODE else (band,)
        groups.setdefault(key, []).append(r)

    out = [
        "GridSpot dupe sheet",
        f"Contest:   {to_ascii(h.get('CONTEST', ''))[0] or '-'}",
        f"Callsign:  {clean_call(h.get('CALLSIGN', '')) or '-'}",
        f"Period:    {fmt_period(start_utc, end_utc)}",
        f"Dupe rule: {rule_label(rule)}",
        f"QSOs:      {len(period)} ({len(dupes)} dupe{'' if len(dupes) == 1 else 's'})",
        "",
    ]
    for key in sorted(groups, key=lambda k: (band_sort_key(k[0]),) + tuple(k[1:])):
        recs = groups[key]
        calls = sorted({lu.normalise_call(r.call) for r in recs})
        nd = sum(1 for r in recs if id(r) in dupe_ids)
        title = " ".join(key)
        out.append(f"{title} - {len(calls)} call{'' if len(calls) == 1 else 's'}, "
                   f"{len(recs)} QSO{'' if len(recs) == 1 else 's'}, "
                   f"{nd} dupe{'' if nd == 1 else 's'}")
        width = max(len(c) for c in calls) + 2
        for i in range(0, len(calls), cols):
            out.append("  " + "".join(f"{c:<{width}}" for c in calls[i:i + cols]).rstrip())
        out.append("")

    out.append(f"Dupes ({len(dupes)})")
    if not dupes:
        out.append("  None.")
    for d in dupes:
        q, o = d.qso, d.original
        qd, qt = split_utc(q.utc)
        od, ot = split_utc(o.utc)
        out.append(f"  {qd} {qt}  {q.band or '?':<5} {q.mode or '?':<5} "
                   f"{lu.normalise_call(q.call):<12} duplicates {od} {ot} "
                   f"{o.band or '?'} {o.mode or '?'}")
    return EOL.join(out) + EOL


def dupe_sheet_path(log_path):
    """'…/G4XYZ.log' → '…/G4XYZ_dupes.txt'."""
    base = re.sub(r"\.(log|cbr|txt)$", "", log_path, flags=re.IGNORECASE)
    return base + "_dupes.txt"


def parse_log(text):
    """Minimal reader for tests and checks: (header dict of lists, QSO field lists).
    Raises ValueError if the structure is wrong."""
    lines = text.split(EOL)
    if lines[-1] == "":
        lines = lines[:-1]
    if not lines or lines[0] != f"START-OF-LOG: {VERSION}":
        raise ValueError("first line must be START-OF-LOG: 3.0")
    if lines[-1] != "END-OF-LOG:":
        raise ValueError("last line must be END-OF-LOG:")
    header, qsos = {}, []
    for ln in lines[1:-1]:
        if "\n" in ln or "\r" in ln:
            raise ValueError("bare CR or LF inside a line")
        tag, sep, value = ln.partition(": ")
        if not sep and not ln.endswith(":"):
            raise ValueError(f"not a tag line: {ln!r}")
        if tag == "QSO":
            qsos.append(value.split())
        else:
            header.setdefault(tag, []).append(value)
    return header, qsos
