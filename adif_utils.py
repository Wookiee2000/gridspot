"""
adif_utils.py — Pure-Python ADIF 3.x parser/exporter, Maidenhead-to-WGS84
converter, and ham-band frequency helper.  Zero third-party dependencies.
"""

import re
from datetime import datetime, timezone

# ---------------------------------------------------------------------------
# Regex patterns for ADIF tag-length-value parsing
# ---------------------------------------------------------------------------
_GRID_RE = re.compile(r"^[A-R]{2}[0-9]{2}(?:[A-X]{2}(?:[0-9]{2})?)?$")

# ---------------------------------------------------------------------------
# Ham band frequency ranges (kHz)
# ---------------------------------------------------------------------------
_BAND_RANGES_KHZ = [
    ("160m",   1800,   2000),
    ("80m",    3500,   4000),
    ("60m",    5250,   5450),
    ("40m",    7000,   7300),
    ("30m",   10100,  10150),
    ("20m",   14000,  14350),
    ("17m",   18068,  18168),
    ("15m",   21000,  21450),
    ("12m",   24890,  24990),
    ("10m",   28000,  29700),
    ("6m",    50000,  54000),
    ("2m",   144000, 148000),
    ("70cm", 420000, 450000),
]


def freq_khz_to_band(freq_khz):
    """Map a frequency in kHz (string or number) to a standard ham band label."""
    try:
        khz = float(str(freq_khz).strip())
    except (TypeError, ValueError):
        return "Other"
    for band, low, high in _BAND_RANGES_KHZ:
        if low <= khz <= high:
            return band
    return "Other"


# ---------------------------------------------------------------------------
# Maidenhead grid-square → WGS84 centroid
# ---------------------------------------------------------------------------

def maidenhead_to_latlon(grid):
    """
    Convert a 4- or 6-character Maidenhead locator to its centroid (lat, lon).
    Returns (lat, lon) tuple or None if the grid is invalid.
    """
    if not grid:
        return None
    g = str(grid).strip().upper()
    # Field A-R, square 0-9, optional sub-square A-X (and optional extended
    # 0-9 pair, accepted but ignored).  Rejects 5/7-char and out-of-range input.
    if not _GRID_RE.match(g):
        return None
    try:
        lon = (ord(g[0]) - ord("A")) * 20 - 180 + int(g[2]) * 2
        lat = (ord(g[1]) - ord("A")) * 10 - 90  + int(g[3]) * 1
        if len(g) >= 6:
            lon += (ord(g[4]) - ord("A")) * (2.0 / 24.0) + (1.0 / 24.0)
            lat += (ord(g[5]) - ord("A")) * (1.0 / 24.0) + (0.5 / 24.0)
        else:
            lon += 1.0
            lat += 0.5
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            return None
        return (lat, lon)
    except (ValueError, IndexError):
        return None


def latlon_to_maidenhead(lat, lon):
    """Return the 6-character Maidenhead locator containing (lat, lon)."""
    lat = min(max(float(lat) + 90.0, 0.0), 179.999999)
    lon = min(max(float(lon) + 180.0, 0.0), 359.999999)
    return (
        chr(ord("A") + int(lon // 20)) + chr(ord("A") + int(lat // 10))
        + str(int((lon % 20) // 2)) + str(int(lat % 10))
        + chr(ord("a") + int((lon % 2) * 12)) + chr(ord("a") + int((lat % 1) * 24))
    )


_LATLON_RE = re.compile(r"^\s*([-+]?\d+(?:\.\d+)?)\s*[,;\s]\s*([-+]?\d+(?:\.\d+)?)\s*$")


def parse_location(text):
    """
    Parse a Home QTH entry: either a Maidenhead locator ("IO93", "IO91wm")
    or decimal degrees "lat, lon" ("51.5074, -0.1278").
    Returns (lat, lon) or None if the text is neither.
    """
    if not text:
        return None
    coords = maidenhead_to_latlon(text)
    if coords is not None:
        return coords
    m = _LATLON_RE.match(str(text))
    if not m:
        return None
    lat, lon = float(m.group(1)), float(m.group(2))
    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
        return (lat, lon)
    return None


# ---------------------------------------------------------------------------
# ADIF parser
# ---------------------------------------------------------------------------

_TAG_RE_B = re.compile(rb"<([A-Za-z0-9_]+):(\d+)(?::[A-Za-z])?>")
_EOH_RE_B = re.compile(rb"<eoh>", re.IGNORECASE)
_EOR_RE_B = re.compile(rb"<eor>", re.IGNORECASE)
_VALUE_END = b" \t\r\n<"


def _decode(raw):
    """UTF-8 if valid, else Windows-1252 (common in Windows logger exports)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("cp1252", errors="replace")


def _read_value(rec, start, length):
    """Return (value, end) for a field of declared *length* at *start*.

    ADIF lengths are byte counts, but some programs count characters when
    writing non-ASCII UTF-8.  If the byte-count slice does not end at a field
    boundary while the character-count reading does, use the latter.
    """
    end = start + length
    if end < len(rec) and rec[end] not in _VALUE_END:
        wide = rec[start:start + length * 4].decode("utf-8", errors="ignore")[:length]
        alt_end = start + len(wide.encode("utf-8"))
        if alt_end > end and (alt_end >= len(rec) or rec[alt_end] in _VALUE_END):
            return wide, alt_end
    return _decode(rec[start:end]), end


def parse_adif(data):
    """Parse ADIF (str or bytes) and return a list of uppercase-keyed field dicts."""
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    # Skip header section if <EOH> is present
    eoh_match = _EOH_RE_B.search(raw)
    body = raw[eoh_match.end():] if eoh_match else raw

    records = []
    for raw_rec in _EOR_RE_B.split(body):
        if not raw_rec.strip():
            continue
        rec = {}
        pos = 0
        while pos < len(raw_rec):
            match = _TAG_RE_B.search(raw_rec, pos)
            if not match:
                break
            field = match.group(1).decode("ascii").upper()
            value, pos = _read_value(raw_rec, match.end(), int(match.group(2)))
            rec[field] = value.strip()
        if rec:
            records.append(rec)
    return records


# ---------------------------------------------------------------------------
# ADIF exporter
# ---------------------------------------------------------------------------

# Application-defined field for the multi-operator transmitter number
# (ADIF 3.1.5 has no standard field for it; APP_{PROGRAMID}_{FIELDNAME}).
ADIF_TX_FIELD = "APP_GRIDSPOT_TX"


def adif_tx(rec):
    """Transmitter number from a parsed ADIF record (APP_GRIDSPOT_TX) as an
    int 0-9, or None when absent or not a single digit."""
    v = str(rec.get(ADIF_TX_FIELD, "") or "").strip()
    return int(v) if v.isdigit() and len(v) == 1 else None


def _fmt_tag(name, value):
    if value is None:
        return ""
    s = str(value).strip()
    if not s:
        return ""
    # ADIF lengths are byte counts; the file is written as UTF-8
    return f"<{name}:{len(s.encode('utf-8'))}>{s}"


def format_adif(records, program_id="GridSpot"):
    """
    Serialize a list of QSO dicts (using plugin field names) to ADIF 3.1.4 text.
    Expected keys per record: callsign, utc_datetime, freq_khz, band, mode,
    rst_sent, rst_rcvd, grid, comment; optional exch_sent, exch_rcvd,
    tx_num (transmitter number, written as APP_GRIDSPOT_TX).
    """
    now_str = datetime.now(timezone.utc).strftime("%Y%m%d %H%M%S")
    lines = [
        "Generated by GridSpot",
        _fmt_tag("ADIF_VER", "3.1.4"),
        _fmt_tag("CREATED_TIMESTAMP", now_str),
        _fmt_tag("PROGRAMID", program_id),
        "<EOH>",
        "",
    ]

    for rec in records:
        utc_raw = str(rec.get("utc_datetime") or "")
        qso_date = ""
        time_on = ""
        if "T" in utc_raw:
            d_part, t_part = utc_raw.replace("Z", "").split("T", 1)
            qso_date = d_part.replace("-", "")
            time_on = t_part.replace(":", "")[:6]

        freq_mhz = ""
        freq_khz = str(rec.get("freq_khz") or "").strip()
        if freq_khz:
            try:
                freq_mhz = f"{float(freq_khz) / 1000.0:.6f}".rstrip("0").rstrip(".")
            except ValueError:
                pass

        tags = [
            _fmt_tag("CALL",      rec.get("callsign")),
            _fmt_tag("QSO_DATE",  qso_date),
            _fmt_tag("TIME_ON",   time_on),
            _fmt_tag("FREQ",      freq_mhz),
            _fmt_tag("BAND",      rec.get("band")),
            _fmt_tag("MODE",      rec.get("mode")),
            _fmt_tag("RST_SENT",  rec.get("rst_sent")),
            _fmt_tag("RST_RCVD",  rec.get("rst_rcvd")),
            _fmt_tag("GRIDSQUARE", rec.get("grid")),
            _fmt_tag("COMMENT",   rec.get("comment")),
        ]
        # Contest exchange: STX/SRX are ADIF integers (serial numbers); the
        # _STRING forms carry the exchange exactly as logged ("001", "IO91").
        for tag, key in (("STX", "exch_sent"), ("SRX", "exch_rcvd")):
            value = str(rec.get(key) or "").strip()
            if value.isdigit():
                tags.append(_fmt_tag(tag, str(int(value))))
            tags.append(_fmt_tag(f"{tag}_STRING", value))
        # Transmitter number (v0.3.3): ADIF 3.1 has no field for it, so it is
        # an application-defined field with the Number type indicator.
        tx = rec.get("tx_num")
        tx = "" if tx is None else str(tx).strip()
        if tx.isdigit():
            tags.append(f"<{ADIF_TX_FIELD}:{len(tx)}:N>{tx}")
        line = " ".join(t for t in tags if t)
        if line:
            lines.append(f"{line} <EOR>")

    return "\n".join(lines) + "\n"
