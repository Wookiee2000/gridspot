"""
contest_presets.py — ready-made exchange settings for common contests
(no QGIS imports).

Each preset is one entry in PRESETS (key → dict).  To add a contest, add an
entry; the picker on the Log tab, the Quick Log exchange fields, the received
exchange check and the Cabrillo export all read it from here.  Fields:

  label       text in the picker
  contest     Cabrillo CONTEST: name ("" = leave the export dialog's value)
  rule        dupe rule: log_utils.RULE_BAND, RULE_BAND_MODE or RULE_ONCE
  sent        "serial" = Auto serial 001, 002, …; "fixed" = a fixed exchange
              the operator sets once (remembered per preset); or
              "serial+fixed" = Auto serial followed by a fixed part the
              operator sets once (RSGB 1.8 MHz: "001 NL", the district code)
  sent_default  the fixed exchange (or fixed part) offered first, e.g. "14",
              the UK CQ zone; may be "" for serial+fixed (nothing after the
              serial, as a non-UK station sends in the RSGB 1.8 MHz contests)
  sent_hint   placeholder for Exch Sent
  rcvd        check for the received exchange: a key of CHECKS
  rcvd_hint   placeholder for Exch Rcvd
  exch_tokens how many space-separated fields the exchange has in the
              Cabrillo QSO line (CQ WW RTTY: zone and state/province = 2)
  exch_pad    filler for a missing second field in the Cabrillo QSO line
              (default "-"; RSGB: "--" no district, "------" no IOTA ref)
  categories  Cabrillo CATEGORY-… values to offer in the export dialog
  mode_codes  logged mode → Cabrillo mode code, where the sponsor wants
              something other than the general mapping
  summary     one line describing the exchange, shown under the picker
  duration    nominal contest length in minutes (optional; only where the
              official rules state it) for the export dialog's Duration helper
  sources     official pages the exchange, dupe rule and name were checked
              against, and `checked` the date of that check

The "custom" preset changes nothing: Ham Logger behaves exactly as v0.2.9.
"""

import re
from collections import OrderedDict

try:                     # inside the plugin package
    from . import log_utils as lu
except ImportError:      # loaded on its own (unit tests)
    import log_utils as lu

CUSTOM = "custom"
CHECKED = "2026-12-18"
SENT_SERIAL_FIXED = "serial+fixed"
SENT_KINDS = ("serial", "fixed", SENT_SERIAL_FIXED)

# Official RSGB pages used by the RSGB presets (all checked 2026-12-18).
RSGB_RULES = "https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest="
RSGB_CABRILLO = "https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml"
RSGB_CABRILLO_NAMES = "https://www.rsgbcc.org/hf/information/cabrillo.shtml"
RSGB_TEMPLATES = "https://www.rsgbcc.org/hf/formats/templates.shtml"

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
    # RSGB 3.5 MHz (80m) Autumn Series (CW, SSB, Data).  Exchange "RS(T) plus
    # Serial Number starting at 1"; 3.5 MHz only, one mode per session, and in
    # Data sessions "the same station may be worked once on PSK63 and once on
    # RTTY", hence callsign per band and mode.  Cabrillo: CONTEST: RSGB-80M-AUT
    # with mode codes CW, PH, PS (PSK63) and RY (RTTY).
    # Sources checked 2026-12-18 (rules updated 18 January 2026):
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=80mspcw
    #   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
    ("rsgb_80m_aut", {
        "label": "RSGB 80m Autumn Series",
        "contest": "RSGB-80M-AUT",
        "rule": lu.RULE_BAND_MODE,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial (0 if none sent)",
        "exch_tokens": 1,
        "categories": {"CATEGORY-BAND": "80M"},
        "mode_codes": {"PSK63": "PS", "PSK": "PS"},
        "summary": "RS(T) + serial; once per mode (PSK63 and RTTY count separately).",
        "sources": [RSGB_RULES + "80mspcw", RSGB_CABRILLO],
    }),
    # RSGB AFS 80m/40m Contests, CW and SSB.  Exchange "RS(T) plus Serial
    # Number starting at 1 and incrementing by 1, irrespective of band"; "A
    # station may be contacted once for points on each mode, on each band".
    # "All stations are classified as Assisted."  Cabrillo: RSGB-AFS-CW and
    # RSGB-AFS-SSB (official name list and example SSB log); CLUB: is required.
    # (AFS Datamodes is left out: no official Cabrillo CONTEST: name found.)
    # Sources checked 2026-12-18 (rules updated 18 January 2026):
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=afsssb
    #   https://www.rsgbcc.org/hf/information/cabrillo.shtml
    #   https://www.rsgbcc.org/hf/formats/afs_phone.txt
    ("rsgb_afs_cw", {
        "label": "RSGB AFS 80m/40m – CW",
        "contest": "RSGB-AFS-CW",
        "rule": lu.RULE_BAND_MODE,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial (0 if none sent)",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "CW", "CATEGORY-ASSISTED": "ASSISTED"},
        "summary": "RST + serial (599 001); once per band and mode. Set CLUB: on export.",
        "sources": [RSGB_RULES + "afsssb", RSGB_CABRILLO_NAMES, RSGB_CABRILLO],
    }),
    ("rsgb_afs_ssb", {
        "label": "RSGB AFS 80m/40m – SSB",
        "contest": "RSGB-AFS-SSB",
        "rule": lu.RULE_BAND_MODE,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial (0 if none sent)",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "SSB", "CATEGORY-ASSISTED": "ASSISTED"},
        "summary": "RS + serial (59 001); once per band and mode. Set CLUB: on export.",
        "sources": [RSGB_RULES + "afsssb", RSGB_CABRILLO_NAMES,
                    "https://www.rsgbcc.org/hf/formats/afs_phone.txt"],
    }),
    # RSGB 1.8 MHz Contests (February CW+SSB, November CW).  Exchange "RST
    # plus Serial Number starting at 1 … UK&CD entrants also send their
    # 2-character District Code"; "In the February event, stations may be
    # worked on both SSB and CW for QSO points" → callsign per band and mode.
    # Cabrillo: RSGB-160, QSO line "599 001 NL … 599 003 NG", "--" where no
    # district is sent (non-UK stations).
    # Sources checked 2026-12-18 (rules updated 18 January 2026):
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=1sttopband
    #   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
    #   https://www.rsgbcc.org/hf/formats/templates.shtml
    ("rsgb_160", {
        "label": "RSGB 1.8 MHz (Top Band)",
        "contest": "RSGB-160",
        "rule": lu.RULE_BAND_MODE,
        "sent": SENT_SERIAL_FIXED,
        "sent_default": "",
        "sent_hint": "serial + your district, e.g. 001 NL",
        "rcvd": "serial_district",
        "rcvd_hint": "serial + district, e.g. 003 NG",
        "exch_tokens": 2,
        "exch_pad": "--",
        "categories": {"CATEGORY-BAND": "160M"},
        "summary": "RST + serial + UK district code (599 001 NL); non-UK send the "
                   "serial only; once per mode.",
        "sources": [RSGB_RULES + "1sttopband", RSGB_CABRILLO, RSGB_TEMPLATES],
    }),
    # RSGB Commonwealth Contest (BERU), CW only.  Exchange "RST plus serial
    # number starting at 1 … HQ stations add 'HQ'".  The rules give no dupe
    # sentence; points and call-area bonuses count per band, so the check is
    # per band (approximate, see README).  Cabrillo: RSGB-COMMONWEALTH, QSO
    # line "599 0001 -- … 599 801 HQ".
    # Sources checked 2026-12-18 (rules updated 08 March 2026):
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=BERU
    #   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
    ("rsgb_commonwealth", {
        "label": "RSGB Commonwealth (BERU)",
        "contest": "RSGB-COMMONWEALTH",
        "rule": lu.RULE_BAND,
        "sent": SENT_SERIAL_FIXED,
        "sent_default": "",
        "sent_hint": "serial (HQ stations: 001 HQ)",
        "rcvd": "serial_hq",
        "rcvd_hint": "serial, + HQ from HQ stations",
        "exch_tokens": 2,
        "exch_pad": "--",
        "categories": {"CATEGORY-MODE": "CW"},
        "summary": "RST + serial (599 001), HQ stations add HQ; once per band "
                   "(approximate).",
        "sources": [RSGB_RULES + "BERU", RSGB_CABRILLO],
    }),
    # RSGB International Low Power Contest, CW only, 3.5/7/14 MHz.  Exchange
    # "RS(T) + Serial Number … + Transmitted power", power with 'W' as the
    # decimal point (1W, 10W, 1W5), 'QRO' above 10W; "Stations may be
    # contacted once on each band".  Cabrillo: RSGB-LOW-POWER, QSO line
    # "599 001 1W5 … 599 003 10W".
    # Sources checked 2026-12-18 (rules updated 1 December 2025):
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=LPFD
    #   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
    ("rsgb_low_power", {
        "label": "RSGB Low Power",
        "contest": "RSGB-LOW-POWER",
        "rule": lu.RULE_BAND,
        "sent": SENT_SERIAL_FIXED,
        "sent_default": "",
        "sent_hint": "serial + your power, e.g. 001 5W",
        "rcvd": "serial_power",
        "rcvd_hint": "serial + power, e.g. 003 1W5",
        "exch_tokens": 2,
        "exch_pad": "---",
        "categories": {"CATEGORY-MODE": "CW"},
        "summary": "RST + serial + power, W as the decimal point (599 001 1W5, "
                   "QRO over 10W); once per band.",
        "sources": [RSGB_RULES + "LPFD", RSGB_CABRILLO],
    }),
    # RSGB CW National Field Day and SSB Field Day.  Exchange "RS(T) plus a
    # serial number starting at 1 … irrespective of band"; "A station may be
    # contacted once on each band".  Cabrillo: RSGB-NFD / RSGB-SSB-FD.
    # Sources checked 2026-12-18 (rules updated 1 December 2025):
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=NFD
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=SSBNFD
    #   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
    ("rsgb_nfd", {
        "label": "RSGB CW Field Day (NFD)",
        "contest": "RSGB-NFD",
        "rule": lu.RULE_BAND,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial (0 if none sent)",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "CW"},
        "summary": "RST + serial (599 001); each station once per band.",
        "sources": [RSGB_RULES + "NFD", RSGB_CABRILLO],
    }),
    ("rsgb_ssb_fd", {
        "label": "RSGB SSB Field Day",
        "contest": "RSGB-SSB-FD",
        "rule": lu.RULE_BAND,
        "sent": "serial",
        "sent_hint": "001",
        "rcvd": "serial",
        "rcvd_hint": "serial (0 if none sent)",
        "exch_tokens": 1,
        "categories": {"CATEGORY-MODE": "SSB"},
        "summary": "RS + serial (59 001); each station once per band.",
        "sources": [RSGB_RULES + "SSBNFD", RSGB_CABRILLO],
    }),
    # RSGB IOTA Contest, CW and SSB, 3.5–28 MHz.  World stations send "RS(T)
    # and serial number starting from 1"; island stations add "their IOTA
    # Reference"; "Mixed-Mode entrants may contact stations on both CW and
    # SSB on each band" → callsign per band and mode.  Cabrillo: RSGB-IOTA,
    # QSO line "599 0001 EU-005 … 599 0031 ------" ("------" = no reference).
    # From v0.2.13 the export dialog's IOTA group adds the IOTA-only header
    # lines (IOTA-ISLAND-NAME, CATEGORY-LOCATION, CATEGORY-TIME,
    # CATEGORY-OVERLAY: NEWCOMER) documented on the RSGB Cabrillo page; see
    # cabrillo.py (IOTA_* constants) and README.
    # Sources checked 2026-12-18 (rules updated 10 February 2026):
    #   https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=iota
    #   https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml
    #   https://www.rsgbcc.org/hf/formats/templates.shtml
    ("rsgb_iota", {
        "label": "RSGB IOTA Contest",
        "contest": "RSGB-IOTA",
        "rule": lu.RULE_BAND_MODE,
        "sent": SENT_SERIAL_FIXED,
        "sent_default": "",
        "sent_hint": "serial (islands: 001 EU-005)",
        "rcvd": "serial_iota",
        "rcvd_hint": "serial + IOTA ref, e.g. 031 EU-005",
        "exch_tokens": 2,
        "exch_pad": "------",
        "summary": "RS(T) + serial, island stations + IOTA ref (599 001 EU-005); "
                   "once per band and mode.",
        "sources": [RSGB_RULES + "iota", RSGB_CABRILLO, RSGB_TEMPLATES],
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

# Nominal contest durations in minutes (v0.2.14), used only by the export
# dialog's "Duration" helper (end = start + duration, still editable).  Set
# ONLY where the official rules state the contest period; all checked
# 2026-12-18 against the pages in each preset's sources.  Limits on
# operating time inside the period are not enforced by Ham Logger.
#   rsgb_80m_cc        90 min: sessions 2000-2130 UTC (Feb/Mar) and 1900-2030
#                      UTC (Apr-Jul), r80mcc.shtml
#   rsgb_80m_aut       90 min sessions (80mspcw rules)
#   rsgb_afs_cw/ssb    4 h: 1300-1700 UTC (afsssb rules)
#   rsgb_160           3 h: 2000-2300 UTC (1sttopband rules)
#   rsgb_commonwealth  24 h: 1000-1000 UTC (BERU rules; the 12 h category
#                      needs off-periods of at least 60 min - not enforced)
#   rsgb_low_power     7 h span: sessions 0900-1200 and 1300-1600 UTC (LPFD
#                      rules); the 1200-1300 gap is not enforced
#   rsgb_nfd           24 h: 1500-1500 UTC (NFD rules)
#   rsgb_ssb_fd        24 h: 1300-1300 UTC (SSBNFD rules)
#   rsgb_iota          24 h: 1200-1200 UTC (iota rules; 12 h category with
#                      off-periods of at least 60 min - not enforced)
#   cq_ww_ssb/cw       48 h: 0000 Sat-2359 Sun UTC (cqww.com/rules.htm;
#                      Classic overlay 24 of the 48 h - not enforced)
#   cq_ww_rtty         48 h: 0000 Sat-2359 Sun UTC (cqwwrtty.com/rules.htm)
#   cq_wpx_ssb/cw      48 h: 0000 Sat-2359 Sun UTC (cqwpx.com/rules.htm;
#                      single-op 36 of 48 h, off-times of 60 min or more -
#                      not enforced)
#   iaru_hf            24 h: 1200 Sat-1159 Sun UTC (ARRL IARU-HF-Rules.pdf)
#   arrl_dx_cw/ssb     48 h: 0000 Sat-2359 Sun UTC (ARRL DX-Rules.pdf)
# Left unset: "custom" and "serial" (generic; no rules to check against).
DURATIONS = {
    "rsgb_80m_cc": 90, "rsgb_80m_aut": 90,
    "rsgb_afs_cw": 240, "rsgb_afs_ssb": 240,
    "rsgb_160": 180,
    "rsgb_commonwealth": 1440, "rsgb_low_power": 420,
    "rsgb_nfd": 1440, "rsgb_ssb_fd": 1440, "rsgb_iota": 1440,
    "cq_ww_ssb": 2880, "cq_ww_cw": 2880, "cq_ww_rtty": 2880,
    "cq_wpx_ssb": 2880, "cq_wpx_cw": 2880,
    "iaru_hf": 1440,
    "arrl_dx_cw": 2880, "arrl_dx_ssb": 2880,
}
for _key, _minutes in DURATIONS.items():
    PRESETS[_key]["duration"] = _minutes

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


# RSGB exchanges of a serial plus an optional or required second field.
# A field of hyphens ("--", "------") is what the Cabrillo log holds when
# nothing was sent, so it is accepted too.
IOTA_CONTINENTS = ("AF", "AN", "AS", "EU", "NA", "OC", "SA")
_HYPHENS = re.compile(r"^-+$")
_DISTRICT = re.compile(r"^[A-Z]{2}$")
_POWER = re.compile(r"^(\d+W\d*|QRO)$")              # 1W, 10W, 1W5, QRO
_IOTA_REF = re.compile(r"^(%s)-?\d{3}$" % "|".join(IOTA_CONTINENTS))


def _serial_plus(t, field_ok, what, example, required=False):
    parts = t.split()
    serial = _check_serial(parts[0])
    if serial:
        return serial
    if len(parts) > 2:
        return f"expected a serial and {what} only (e.g. {example})"
    if len(parts) == 1:
        return f"expected a serial and {what} (e.g. {example})" if required else None
    if _HYPHENS.match(parts[1]) or field_ok(parts[1]):
        return None
    return f"the part after the serial should be {what} (e.g. {example})"


def _check_serial_district(t):
    return _serial_plus(t, _DISTRICT.match, "a 2-letter district code", "003 NG")


def _check_serial_hq(t):
    return _serial_plus(t, lambda f: f == "HQ", "HQ", "801 HQ")


def _check_serial_power(t):
    return _serial_plus(t, _POWER.match, "the power sent", "003 1W5, 012 QRO",
                        required=True)


def _check_serial_iota(t):
    return _serial_plus(t, _IOTA_REF.match, "an IOTA reference", "031 EU-005")


def check_iota_ref(text):
    """Gentle check of an IOTA reference on its own (export dialog): None if
    it looks like EU-005 (or EU005), else a short message.  Never blocks."""
    t = str(text or "").strip().upper()
    if not t:
        return "no IOTA reference given"
    if _IOTA_REF.match(t):
        return None
    return ("an IOTA reference is a continent (%s) and three digits, e.g. EU-005"
            % ", ".join(IOTA_CONTINENTS))


CHECKS = {
    "serial": _check_serial,
    "cq_zone": _check_cq_zone,
    "itu_zone_or_society": _check_itu,
    "state_province": _check_state,
    "cq_zone_qth": _check_zone_qth,
    "serial_district": _check_serial_district,
    "serial_hq": _check_serial_hq,
    "serial_power": _check_serial_power,
    "serial_iota": _check_serial_iota,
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


def duration_minutes(key):
    """Nominal contest duration in minutes for preset *key* (None if unset)."""
    return PRESETS.get(key, {}).get("duration")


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
        if p.get("sent") not in SENT_KINDS:
            problems.append(f"{key}: sent must be 'serial', 'fixed' or 'serial+fixed'")
        if p.get("sent") == "fixed" and not p.get("sent_default"):
            problems.append(f"{key}: a fixed exchange needs sent_default")
        if p.get("sent") == SENT_SERIAL_FIXED and p.get("exch_tokens", 1) < 2:
            problems.append(f"{key}: serial+fixed needs exch_tokens of 2 or more")
        if "exch_pad" in p and not _HYPHENS.match(str(p["exch_pad"])):
            problems.append(f"{key}: exch_pad must be hyphens")
        if p.get("rcvd") not in CHECKS:
            problems.append(f"{key}: unknown received-exchange check {p.get('rcvd')!r}")
        if p.get("contest") and not p.get("sources"):
            problems.append(f"{key}: a named contest needs its sources")
        if "duration" in p and not (isinstance(p["duration"], int)
                                    and not isinstance(p["duration"], bool)
                                    and p["duration"] > 0):
            problems.append(f"{key}: duration must be a positive whole number of minutes")
    return problems
