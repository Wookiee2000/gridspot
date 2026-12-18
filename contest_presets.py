"""
contest_presets.py — ready-made exchange settings for common contests
(no QGIS imports).

Each preset is one entry in PRESETS (key → dict).  To add a contest, add an
entry; the picker on the Log tab, the Quick Log exchange fields, the received
exchange check and the Cabrillo export all read it from here.  Fields:

  label       text in the picker
  contest     Cabrillo CONTEST: name ("" = leave the export dialog's value)
  rule        dupe rule: log_utils.RULE_BAND, RULE_BAND_MODE or RULE_ONCE
  sent        "serial" = Auto serial 001, 002, …; or "fixed" = a fixed exchange
              the operator sets once (remembered per preset)
  sent_default  the fixed exchange offered first (e.g. "14", the UK CQ zone)
  sent_hint   placeholder for Exch Sent
  rcvd        check for the received exchange: a key of CHECKS
  rcvd_hint   placeholder for Exch Rcvd
  exch_tokens how many space-separated fields the exchange has in the
              Cabrillo QSO line (CQ WW RTTY: zone and state/province = 2)
  categories  Cabrillo CATEGORY-… values to offer in the export dialog
  mode_codes  logged mode → Cabrillo mode code, where the sponsor wants
              something other than the general mapping
  summary     one line describing the exchange, shown under the picker
  sources     official pages the exchange, dupe rule and name were checked
              against, and `checked` the date of that check

The "custom" preset changes nothing: Ham Logger behaves exactly as v0.2.9.
"""

from collections import OrderedDict

try:                     # inside the plugin package
    from . import log_utils as lu
except ImportError:      # loaded on its own (unit tests)
    import log_utils as lu

CUSTOM = "custom"
CHECKED = "2026-12-18"

UK_CQ_ZONE = "14"     # England, Scotland, Wales, NI, IoM, Jersey, Guernsey
UK_ITU_ZONE = "27"

PRESETS = OrderedDict([
    (CUSTOM, {
        "label": "Custom / none",
        "summary": "Your own settings, as before.",
    }),
    # A generic serial-number contest: RST + serial, each station once per band.
    ("serial", {
        "label": "Serial-number contest (generic)",
        "contest": "",
        "rule": lu.RULE_BAND,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial, e.g. 023",
        "exch_tokens": 1,
        "summary": "RST + serial number (001, 002, …); each station once per band.",
    }),
    # RSGB 80m Club Championship (CW, SSB, Data).  Exchange "RS(T) plus Serial
    # Number starting at 1"; one band and one mode per session, and in Data
    # sessions "the same station may be worked once on PSK63 and once on RTTY",
    # hence callsign per band and mode.  Cabrillo: CONTEST: RSGB-80M-CC with
    # mode codes CW, PH, PS (PSK63) and RY (RTTY).
    # Sources checked 2026-12-18:
    #   https://www.rsgbcc.org/hf/rules/2026/r80mcc.shtml
    #   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
    ("rsgb_80m_cc", {
        "label": "RSGB 80m Club Championship",
        "contest": "RSGB-80M-CC",
        "rule": lu.RULE_BAND_MODE,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial (0 if none sent)",
        "exch_tokens": 1,
        "categories": {"CATEGORY-BAND": "80M"},
        "mode_codes": {"PSK63": "PS", "PSK": "PS"},
        "summary": "RS(T) + serial; once per mode (PSK63 and RTTY count separately).",
        "sources": ["https://www.rsgbcc.org/hf/rules/2026/r80mcc.shtml",
                    "https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml"],
    }),
    # CQ World Wide DX Contest, SSB and CW.  Exchange "RS(T) report plus CQ
    # Zone number of the station location" (599 05); "Stations may be
    # contacted once on each band".  Cabrillo: CQ-WW-SSB / CQ-WW-CW, QSO line
    # "call rst exch call rst exch".
    # Sources checked 2026-12-18:
    #   https://cqww.com/rules.htm   https://cqww.com/cabrillo.htm
    ("cq_ww_ssb", {
        "label": "CQ WW DX – SSB",
        "contest": "CQ-WW-SSB",
        "rule": lu.RULE_BAND,
        "sent": "fixed",
        "sent_default": UK_CQ_ZONE,
        "sent_hint": "your CQ zone (UK 14)",
        "rcvd": "cq_zone",
        "rcvd_hint": "CQ zone 1–40",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "SSB"},
        "summary": "RS + CQ zone (59 14); each station once per band.",
        "sources": ["https://cqww.com/rules.htm", "https://cqww.com/cabrillo.htm"],
    }),
    ("cq_ww_cw", {
        "label": "CQ WW DX – CW",
        "contest": "CQ-WW-CW",
        "rule": lu.RULE_BAND,
        "sent": "fixed",
        "sent_default": UK_CQ_ZONE,
        "sent_hint": "your CQ zone (UK 14)",
        "rcvd": "cq_zone",
        "rcvd_hint": "CQ zone 1–40",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "CW"},
        "summary": "RST + CQ zone (599 14); each station once per band.",
        "sources": ["https://cqww.com/rules.htm", "https://cqww.com/cabrillo.htm"],
    }),
    # CQ WW RTTY.  Exchange RST + CQ zone; stations in the continental USA and
    # Canada add their state/province (599 05 MA), everyone else is logged as
    # DX: the Cabrillo QSO line is "call rst Zn exch" (599 10 DX).  Once per band.
    # Sources checked 2026-12-18:
    #   https://www.cqwwrtty.com/rules.htm   https://www.cqwwrtty.com/cabrillo.htm
    ("cq_ww_rtty", {
        "label": "CQ WW RTTY",
        "contest": "CQ-WW-RTTY",
        "rule": lu.RULE_BAND,
        "sent": "fixed",
        "sent_default": UK_CQ_ZONE + " DX",
        "sent_hint": "zone + DX (UK: 14 DX)",
        "rcvd": "cq_zone_qth",
        "rcvd_hint": "zone + state/province or DX",
        "exch_tokens": 2,
        "categories": {"CATEGORY-MODE": "RTTY"},
        "summary": "RST + CQ zone + state/province, or DX (599 14 DX); once per band.",
        "sources": ["https://www.cqwwrtty.com/rules.htm",
                    "https://www.cqwwrtty.com/cabrillo.htm"],
    }),
    # CQ WPX, SSB and CW.  Exchange "RS(T) report plus a progressive contact
    # serial number starting with 001"; "A station may be worked once on each
    # band".  Cabrillo: CQ-WPX-SSB / CQ-WPX-CW.
    # Sources checked 2026-12-18:
    #   https://www.cqwpx.com/rules.htm   https://www.cqwpx.com/cabrillo.htm
    ("cq_wpx_ssb", {
        "label": "CQ WPX – SSB",
        "contest": "CQ-WPX-SSB",
        "rule": lu.RULE_BAND,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial, e.g. 023",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "SSB"},
        "summary": "RS + serial (59 001); each station once per band.",
        "sources": ["https://www.cqwpx.com/rules.htm", "https://www.cqwpx.com/cabrillo.htm"],
    }),
    ("cq_wpx_cw", {
        "label": "CQ WPX – CW",
        "contest": "CQ-WPX-CW",
        "rule": lu.RULE_BAND,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial, e.g. 023",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "CW"},
        "summary": "RST + serial (599 001); each station once per band.",
        "sources": ["https://www.cqwpx.com/rules.htm", "https://www.cqwpx.com/cabrillo.htm"],
    }),
    # IARU HF World Championship.  Exchange RS(T) + ITU zone; IARU society HQ
    # stations send their society's abbreviation (RSGB, ARRL) and officials
    # AC, R1, R2, R3 or IARU.  "Stations may be contacted once per band and
    # mode" (CW and phone).  Cabrillo: IARU-HF.
    # Sources checked 2026-12-18:
    #   https://contests.arrl.org/ContestRules/IARU-HF-Rules.pdf
    #   https://contestcalendar.com/cabnames.php (CONTEST: name)
    ("iaru_hf", {
        "label": "IARU HF Championship",
        "contest": "IARU-HF",
        "rule": lu.RULE_BAND_MODE,
        "sent": "fixed",
        "sent_default": UK_ITU_ZONE,
        "sent_hint": "your ITU zone (UK 27)",
        "rcvd": "itu_zone_or_society",
        "rcvd_hint": "ITU zone 1–90 or society",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "MIXED"},
        "summary": "RS(T) + ITU zone (599 27), HQ stations their society; "
                   "once per band and mode.",
        "sources": ["https://contests.arrl.org/ContestRules/IARU-HF-Rules.pdf",
                    "https://contestcalendar.com/cabnames.php"],
    }),
    # ARRL International DX Contest, CW and Phone, as worked from outside the
    # USA and Canada: DX stations send signal report + power; W/VE stations
    # send signal report + state or province.  "Contact each station only once
    # per band".  Cabrillo: ARRL-DX-CW / ARRL-DX-SSB.
    # Sources checked 2026-12-18:
    #   https://contests.arrl.org/ContestRules/DX-Rules.pdf
    #   https://contestcalendar.com/cabnames.php (CONTEST: names)
    ("arrl_dx_cw", {
        "label": "ARRL DX – CW (from DX)",
        "contest": "ARRL-DX-CW",
        "rule": lu.RULE_BAND,
        "sent": "fixed",
        "sent_default": "100",
        "sent_hint": "your power, e.g. 100 or KW",
        "rcvd": "state_province",
        "rcvd_hint": "US state / VE province",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "CW"},
        "summary": "RST + your power; W/VE send their state/province; once per band.",
        "sources": ["https://contests.arrl.org/ContestRules/DX-Rules.pdf",
                    "https://contestcalendar.com/cabnames.php"],
    }),
    ("arrl_dx_ssb", {
        "label": "ARRL DX – SSB (from DX)",
        "contest": "ARRL-DX-SSB",
        "rule": lu.RULE_BAND,
        "sent": "fixed",
        "sent_default": "100",
        "sent_hint": "your power, e.g. 100 or KW",
        "rcvd": "state_province",
        "rcvd_hint": "US state / VE province",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "SSB"},
        "summary": "RS + your power; W/VE send their state/province; once per band.",
        "sources": ["https://contests.arrl.org/ContestRules/DX-Rules.pdf",
                    "https://contestcalendar.com/cabnames.php"],
    }),
])

for _key, _p in PRESETS.items():
    if _key != CUSTOM:
        _p.setdefault("checked", CHECKED)

# 48 contiguous US states + DC are not used by ARRL DX (DC counts as MD);
# Canadian provinces/territories as the ARRL DX rules list them.
US_STATES = set("""AL AZ AR CA CO CT DE FL GA ID IL IN IA KS KY LA ME MD MA MI MN MS MO
MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY""".split())
VE_PROVINCES = set("NB NS QC ON MB SK AB BC NL NF LB PE PEI NT NU YT YK NWT".split())
IARU_OFFICIALS = {"AC", "R1", "R2", "R3", "IARU"}


def _int_in(text, low, high):
    return text.isdigit() and low <= int(text) <= high


def _check_serial(t):
    if not t.isdigit():
        return "a serial number should be digits only"
    return None


def _check_cq_zone(t):
    return None if _int_in(t, 1, 40) else "a CQ zone is a number from 1 to 40"


def _check_itu(t):
    if t.isdigit():
        return None if _int_in(t, 1, 90) else "an ITU zone is a number from 1 to 90"
    if t in IARU_OFFICIALS or (t.isalnum() and t[0].isalpha() and 2 <= len(t) <= 6):
        return None             # society abbreviation (RSGB, ARRL, DARC) or official
    return "expected an ITU zone (1–90) or an IARU society abbreviation"


def _check_state(t):
    if t in US_STATES or t in VE_PROVINCES:
        return None
    return "expected a US state or Canadian province abbreviation (e.g. MA, ON)"


def _check_zone_qth(t):
    parts = t.split()
    if len(parts) != 2:
        return "expected a CQ zone and a state/province or DX (e.g. 05 MA, 14 DX)"
    zone = _check_cq_zone(parts[0])
    if zone:
        return zone
    if parts[1] != "DX" and _check_state(parts[1]):
        return "the second part should be a US state, Canadian province or DX"
    return None


CHECKS = {
    "serial": _check_serial,
    "cq_zone": _check_cq_zone,
    "itu_zone_or_society": _check_itu,
    "state_province": _check_state,
    "cq_zone_qth": _check_zone_qth,
}


def get(key):
    """Preset dict for *key*; the custom preset if the key is unknown."""
    return PRESETS.get(key) or PRESETS[CUSTOM]


def is_custom(key):
    return key not in PRESETS or key == CUSTOM


def check_received(key, text):
    """None if the received exchange looks right for preset *key*, else a
    short explanation (always None for custom or presets without a check)."""
    p = get(key)
    check = CHECKS.get(p.get("rcvd", ""))
    if check is None:
        return None
    t = " ".join(str(text or "").upper().split())
    if not t:
        return "no exchange received"
    return check(t)


def preset_for_contest(contest):
    """The preset whose Cabrillo CONTEST: name is *contest* (None if none)."""
    name = str(contest or "").strip().upper()
    if not name:
        return None
    for key, p in PRESETS.items():
        if p.get("contest") == name:
            return key
    return None


def validate_presets():
    """Problems in PRESETS (for tests and for anyone adding a preset)."""
    problems = []
    for key, p in PRESETS.items():
        if key == CUSTOM:
            continue
        for field in ("label", "contest", "rule", "sent", "rcvd", "exch_tokens", "summary"):
            if field not in p:
                problems.append(f"{key}: missing {field}")
        if p.get("rule") not in lu.DUPE_RULE_KEYS:
            problems.append(f"{key}: unknown dupe rule {p.get('rule')!r}")
        if p.get("sent") not in ("serial", "fixed"):
            problems.append(f"{key}: sent must be 'serial' or 'fixed'")
        if p.get("sent") == "fixed" and not p.get("sent_default"):
            problems.append(f"{key}: a fixed exchange needs sent_default")
        if p.get("rcvd") not in CHECKS:
            problems.append(f"{key}: unknown received-exchange check {p.get('rcvd')!r}")
        if p.get("contest") and not p.get("sources"):
            problems.append(f"{key}: a named contest needs its sources")
    return problems
