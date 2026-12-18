"""
spot_sources.py — live spot feeds and their normalisation (pure Python, no QGIS).

Feeds fetched by the plugin:
  • "pota"     — Parks on the Air, direct:  https://api.pota.app/spot/activator
  • "wwff"     — World Wide Flora & Fauna, direct:  https://spots.wwff.co/static/spots.json
  • "spothole" — Spothole aggregator (https://spothole.app), ONE request that
                 covers SOTA, DX cluster, other xOTA programmes and the Reverse
                 Beacon Network.  SOTA's own API requires each developer to
                 register a point of contact, so SOTA spots come via Spothole.

Every feed is converted to the same "normalised spot" dict:
    source_key, source, callsign, freq, mode, grid, lat, lon,
    ref, ref_name, comment, spotter, time_utc, approx
`approx` is True when the position is a country/home-QTH guess rather than
the operator's actual location (typical for DX-cluster spots).
"""

from datetime import datetime, timezone
from urllib.parse import urlencode

from .adif_utils import latlon_to_maidenhead, maidenhead_to_latlon

# ---------------------------------------------------------------------------
# Source catalogue
# ---------------------------------------------------------------------------

# Spothole provider names for the "other programmes" source.  POTA and WWFF
# are fetched directly, so they are never requested from Spothole.
OTHER_XOTA_PROVIDERS = (
    "GMA", "HEMA", "WWBOTA", "LLOTA", "ZLOTA", "WOTA", "ParksNPeaks",
    "Towers", "PARC", "HOTA", "PPOTA", "UKCOTA",
)
RBN_PROVIDERS = ("RBN CW/RTTY", "RBN FT8")


class SpotSource:
    __slots__ = ("key", "label", "feed", "providers", "default_on", "tooltip")

    def __init__(self, key, label, feed, providers, default_on, tooltip):
        self.key = key
        self.label = label
        self.feed = feed
        self.providers = tuple(providers)
        self.default_on = default_on
        self.tooltip = tooltip


SOURCES = [
    SpotSource("pota", "POTA", "pota", (), True,
               "Parks on the Air activators (api.pota.app). Exact park positions."),
    SpotSource("wwff", "WWFF", "wwff", (), True,
               "World Wide Flora & Fauna activators (spots.wwff.co). Exact positions."),
    SpotSource("sota", "SOTA", "spothole", ("SOTA",), True,
               "Summits on the Air activators, via Spothole. Summit positions."),
    SpotSource("cluster", "DX Cluster", "spothole", ("Cluster",), True,
               "Human DX-cluster spots, via Spothole. Positions are often the "
               "country centre or home address, so headings can be approximate."),
    SpotSource("other", "Other xOTA", "spothole", OTHER_XOTA_PROVIDERS, False,
               "GMA, HEMA, BOTA, lighthouses, ZLOTA and other programmes, via Spothole."),
    SpotSource("rbn", "RBN skimmers", "spothole", RBN_PROVIDERS, False,
               "Reverse Beacon Network automatic CW/RTTY/FT8 skimmer spots, via "
               "Spothole. Very high volume; positions often approximate."),
]
SOURCES_BY_KEY = {s.key: s for s in SOURCES}
SOURCE_KEYS = [s.key for s in SOURCES]
DEFAULT_SOURCE_KEYS = [s.key for s in SOURCES if s.default_on]
FEEDS = ("pota", "wwff", "spothole")
FEED_LABELS = {"pota": "POTA", "wwff": "WWFF", "spothole": "Spothole"}

_PROVIDER_TO_KEY = {}
for _s in SOURCES:
    for _p in _s.providers:
        _PROVIDER_TO_KEY[_p] = _s.key

# Spothole asks clients to poll no more than about every 2 minutes.
SPOTHOLE_MIN_INTERVAL_S = 120
SPOTHOLE_MAX_AGE_S = 1800
SPOTHOLE_LIMIT = 500


def parse_source_keys(value):
    """Settings value (comma string / list / None) -> ordered list of valid keys."""
    if value is None:
        return list(DEFAULT_SOURCE_KEYS)
    if isinstance(value, str):
        items = [v.strip() for v in value.split(",")]
    else:
        items = [str(v).strip() for v in value]
    return [k for k in SOURCE_KEYS if k in items]


def feeds_for(source_keys):
    """Feeds that must be fetched for the enabled source keys, in FEEDS order."""
    needed = {SOURCES_BY_KEY[k].feed for k in source_keys if k in SOURCES_BY_KEY}
    return [f for f in FEEDS if f in needed]


def spothole_providers(source_keys):
    """Spothole provider names to request for the enabled source keys.

    SOTA, Cluster and the other xOTA programmes are always requested together
    when any of them is wanted (Spothole prefers one combined request filtered
    client-side); RBN is only requested when enabled because of its volume."""
    keys = [k for k in source_keys if SOURCES_BY_KEY.get(k) and
            SOURCES_BY_KEY[k].feed == "spothole"]
    if not keys:
        return ()
    providers = []
    if any(k != "rbn" for k in keys):
        for k in ("sota", "cluster", "other"):
            providers.extend(SOURCES_BY_KEY[k].providers)
    if "rbn" in keys:
        providers.extend(RBN_PROVIDERS)
    return tuple(providers)


def spothole_query(providers):
    """Query string for a Spothole /spots request (without the leading '?')."""
    return urlencode({
        "source": ",".join(providers),
        "max_age": SPOTHOLE_MAX_AGE_S,
        "allow_qrt": "false",
        "dedupe": "true",
        "limit": SPOTHOLE_LIMIT,
    }, safe=",/")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def format_khz(value):
    """14074.0 -> "14074", 7032.5 -> "7032.5"; "" for missing/invalid."""
    try:
        khz = float(value)
    except (TypeError, ValueError):
        return ""
    if khz <= 0:
        return ""
    return f"{khz:.3f}".rstrip("0").rstrip(".")


def _coord(lat, lon):
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if -90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0:
        return lat, lon
    return None


def _resolve_position(lat, lon, grid):
    """Exact lat/lon if valid, else the grid-square centre, else None."""
    c = _coord(lat, lon)
    if c is not None:
        return c
    return maidenhead_to_latlon(grid)


def _utc_from_epoch(value):
    try:
        return datetime.fromtimestamp(float(value), tz=timezone.utc).strftime("%Y-%m-%d %H:%MZ")
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _utc_from_iso(value):
    if not value:
        return ""
    try:
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)   # POTA times are UTC without offset
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%MZ")


def _spot(source_key, callsign, freq, mode, grid, pos, ref="", ref_name="",
          comment="", spotter="", time_utc="", approx=False):
    return {
        "source_key": source_key,
        "source":     SOURCES_BY_KEY[source_key].label,
        "callsign":   str(callsign or "").strip().upper(),
        "freq":       freq,
        "mode":       str(mode or "").strip().upper(),
        "grid":       str(grid or "").strip(),
        "lat":        pos[0],
        "lon":        pos[1],
        "ref":        str(ref or ""),
        "ref_name":   str(ref_name or ""),
        "comment":    str(comment or ""),
        "spotter":    str(spotter or ""),
        "time_utc":   time_utc,
        "approx":     bool(approx),
    }


def _require_list(payload):
    if not isinstance(payload, list):
        raise ValueError("expected a JSON list of spots")
    return [s for s in payload if isinstance(s, dict)]


# ---------------------------------------------------------------------------
# Feed normalisers — each raises ValueError if the payload is not a list
# ---------------------------------------------------------------------------

def normalise_pota(payload):
    out = []
    for s in _require_list(payload):
        grid = s.get("grid6") or s.get("grid4") or ""
        pos = _resolve_position(s.get("latitude"), s.get("longitude"), grid)
        if pos is None or not s.get("activator"):
            continue
        freq = s.get("frequency")
        out.append(_spot(
            "pota", s.get("activator"), "" if freq is None else str(freq),
            s.get("mode"), grid, pos,
            ref=s.get("reference"), ref_name=s.get("name"),
            comment=s.get("comments"), spotter=s.get("spotter"),
            time_utc=_utc_from_iso(s.get("spotTime")),
        ))
    return out


def normalise_wwff(payload):
    out = []
    for s in _require_list(payload):
        pos = _resolve_position(s.get("latitude"), s.get("longitude"), "")
        if pos is None or not s.get("activator"):
            continue
        out.append(_spot(
            "wwff", s.get("activator"), format_khz(s.get("frequency_khz")),
            s.get("mode"), latlon_to_maidenhead(*pos), pos,
            ref=s.get("reference"), ref_name=s.get("reference_name"),
            comment=s.get("remarks"), spotter=s.get("spotter"),
            time_utc=_utc_from_epoch(s.get("spot_time")),
        ))
    return out


def classify_spothole(spot):
    """Plugin source key for a Spothole spot, or None if not one we show."""
    return _PROVIDER_TO_KEY.get(spot.get("source"))


def normalise_spothole(payload):
    out = []
    for s in _require_list(payload):
        key = classify_spothole(s)
        if key is None:
            continue
        refs = [r for r in (s.get("activity_refs") or s.get("sig_refs") or [])
                if isinstance(r, dict)]
        ref0 = refs[0] if refs else {}
        grid = s.get("dx_grid") or ref0.get("grid") or ""
        pos = _resolve_position(s.get("dx_latitude"), s.get("dx_longitude"), grid)
        if pos is None:
            pos = _resolve_position(ref0.get("latitude"), ref0.get("longitude"), "")
        if pos is None or not s.get("dx_call"):
            continue
        try:
            khz = format_khz(float(s.get("freq")) / 1000.0)
        except (TypeError, ValueError):
            khz = ""
        # Spothole marks a location "good" only when it is the operator's
        # actual position (spot, park/summit lookup), not a DXCC centre.
        approx = s.get("dx_location_good") is False
        out.append(_spot(
            key, s.get("dx_call"), khz, s.get("mode"), grid[:6], pos,
            ref=", ".join(str(r.get("id", "")) for r in refs if r.get("id")),
            ref_name=ref0.get("name"), comment=s.get("comment"),
            spotter=s.get("de_call"),
            time_utc=_utc_from_epoch(s.get("time")) or _utc_from_iso(s.get("time_iso")),
            approx=approx,
        ))
    return out


NORMALISERS = {"pota": normalise_pota, "wwff": normalise_wwff, "spothole": normalise_spothole}


# ---------------------------------------------------------------------------
# Merge
# ---------------------------------------------------------------------------

def _freq_bucket(freq):
    try:
        return int(round(float(freq)))
    except (TypeError, ValueError):
        return None


def merge_spots(feed_spots, enabled_keys):
    """
    Combine cached per-feed spot lists into one list for display.

    Only spots whose source is enabled are kept.  The same station spotted on
    the same frequency (±1 kHz) by more than one source appears once: the
    source earlier in SOURCES wins, because the programme feeds carry exact
    positions while the DX cluster often only has a country centre.
    Returns (spots, duplicates_removed).
    """
    enabled = set(enabled_keys)
    candidates = []
    for feed in FEEDS:
        for s in feed_spots.get(feed) or []:
            if s.get("source_key") in enabled:
                candidates.append(s)
    order = {k: i for i, k in enumerate(SOURCE_KEYS)}
    candidates.sort(key=lambda s: order.get(s["source_key"], 99))   # stable

    seen = set()
    merged = []
    dupes = 0
    for s in candidates:
        bucket = _freq_bucket(s.get("freq"))
        call = s.get("callsign", "")
        if bucket is not None:
            if any((call, b) in seen for b in (bucket - 1, bucket, bucket + 1)):
                dupes += 1
                continue
            seen.add((call, bucket))
        merged.append(s)
    return merged, dupes
