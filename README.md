# GridSpot — QGIS amateur radio contact logger

By T Alwyn-Clark (G7JRD), g7jrd@hotmail.com. GridSpot was called Ham Logger up to v0.2.14.

QGIS 3.22+ plugin (tested target: 3.44). Open via Plugins > GridSpot, or the toolbar button.

Source code: https://github.com/Wookiee2000/gridspot. Bug reports and suggestions: https://github.com/Wookiee2000/gridspot/issues.

## Install
Plugins > Manage and Install Plugins > Install from ZIP > choose `gridspot.zip`, then enable "GridSpot".
(Or copy the `gridspot` folder into your QGIS profile's `python/plugins/` folder and restart QGIS.)

## Upgrading from Ham Logger
GridSpot lives in a new plugin folder (`gridspot`), so QGIS treats it as a separate plugin from Ham Logger.
1. Install `gridspot.zip` as above and enable GridSpot. Leave Ham Logger installed for now.
2. On its first start GridSpot copies your Ham Logger settings (Home QTH, spot sources, contest settings and so on)
   to its own, if it has no settings yet, and copies your log `ham_logger_qsos.gpkg` to `gridspot_qsos.gpkg` in the
   same profile folder, if that file does not exist yet. A message in the QGIS message bar says when the log was
   copied. The old file is only read, never moved, changed or deleted, and the copy is made safely even if Ham Logger
   still has the log open. Nothing is copied again on later starts.
3. Open the Log tab and check your QSOs are all there.
4. Then uninstall Ham Logger (Plugins > Manage and Install Plugins > Installed > Ham Logger > Uninstall Plugin).

**While both are installed and enabled you get two docks** (Ham Logger and GridSpot), each with its own log file;
QSOs logged in Ham Logger after GridSpot made its copy are not copied across. Uninstall Ham Logger once you have
checked your log. Layers in projects saved with Ham Logger are still recognised by GridSpot.

## Features
- Quick Log tab: log QSOs (callsign, freq kHz, band auto-filled, mode, RST sent/rcvd, Maidenhead grid, comment)
  into a GeoPackage at `<QGIS profile>/gridspot_qsos.gpkg` (layer `qso_log`).
- **Pick spot** on the Quick Log tab (from v0.3.0), just below the Beam readout: click it, then click a spot (or a logged
  QSO) on the map. The call, frequency and mode, locator, short-path and long-path bearing and distance appear in a
  line beside the button, and you stay on Quick Log. Only empty Quick Log fields are filled in (the mode only when the
  callsign was empty too), so nothing you have typed is overwritten; the line says which of your fields were kept.
  Esc or a right-click on the map stops picking. It is the same map tool as **Pick spot on map** on the Live Spots
  tab, which still switches to Quick Log and fills in the spot as before.
- ADIF import / export (pure Python, ADIF 3.1.4). Re-importing a file skips QSOs already in the log
  (same callsign, date/time to the minute, band and mode). UTF-8 and Windows-1252 files are both read.
  Export can write the whole log or only one period, e.g. a contest (v0.3.1, see below).
  The import, and drawing the beam paths for it, runs in the background, so QGIS stays usable on big logs. Progress
  shows in the panel and in the QGIS task bar, and **Cancel import** stops it. The new QSOs are saved in one go:
  cancel or a write error before that point saves nothing. Import and Save & Rebuild are greyed out while it runs,
  and logging a single QSO is refused with a message until it finishes.
- Save & Rebuild redraws every beam path in the background too (from v0.2.7), with progress and **Cancel rebuild**.
  The paths on the map are only replaced when the rebuild finishes, so Cancel leaves them as they were. While it
  runs, logging a QSO, changing the Home QTH again or starting an import is refused with a message. If the QSO Log
  layer has unsaved edits, the rebuild runs in the foreground instead, because only QGIS can see those edits.
- Home QTH — your operating location as a Maidenhead grid (IO91wm) or decimal `lat, lon`, saved in settings. There is no default: the panel asks for it the first time it opens and shows a red warning until it is set, because every beam heading, path, distance ring and the AEQD centre is calculated from it. Great-circle beam lines to every contact, coloured by band.
- Basemap toggle — OpenStreetMap tiles (needs internet) or the world map bundled with QGIS (works offline), always placed at the bottom of the layer list.
- Beam heading readout: short path / long path bearing and distance.
- Azimuthal equidistant (AEQD) projection toggle centred on your QTH.
- Geodesic distance rings (1000, 2500, 5000, 10000, 15000 km).
- Grey line (solar terminator) overlay with sun position, refreshed every minute. It is drawn correctly in the AEQD
  projection too (the night side, out to your antipode at the edge of the map, is shaded) and redrawn when you switch
  projection.
- Live Spots tab: tick the sources you want (remembered between sessions):

  | Source | Where from | Position | On by default |
  |---|---|---|---|
  | POTA | api.pota.app (direct) | park, exact | yes |
  | WWFF | spots.wwff.co (direct) | reference, exact | yes |
  | SOTA | Spothole aggregator | summit, exact | yes |
  | DX Cluster | Spothole aggregator | often country centre or home address (marked ≈) | yes |
  | Other xOTA (GMA, HEMA, BOTA, lighthouses, ZLOTA, …) | Spothole aggregator | usually exact | no |
  | RBN skimmers | Spothole aggregator | often approximate (≈); very high volume | no |

  Feeds are fetched in parallel, with optional auto-refresh every 60 s. Auto-refresh pauses while the panel is
  closed or tabbed behind another panel, or QGIS is minimised (the status line says so). When you bring it back, spots
  older than 60 s are fetched once straight away; otherwise the next refresh happens on the usual timer. Spothole is asked for its data at most every
  2 minutes, in one combined request, as its terms of use ask. The same station on the same frequency from two sources
  is shown once, preferring the programme feed's exact position. Each spot shows SP/LP heading, distance, source and
  reference; hover for comment, time and spotter. Select a spot to highlight its beam; double-click to prefill the log
  (with a warning if the grid is only approximate). Or tick **Pick spot on map** and click a spot on the map: it does
  the same as double-clicking it in the table and selects its row (the nearest spot within 10 pixels is chosen; it works
  in AEQD too). Clicking a QSO point shows that contact's beam. Untick the button to return to your previous map tool. A feed that gets no answer within 20 s is cancelled; a feed that
  fails keeps its previous spots while the others update. SOTA comes via Spothole because the SOTA API asks each
  application developer to register with SOTA first.

## Log view
The **Log** tab lists every QSO in the GeoPackage, newest first. Click a column header to sort by it (click again to
reverse). The table reads the log straight from the GeoPackage and only draws the rows on screen, so it stays quick
with tens of thousands of QSOs: on a 50,000-QSO test log, reading the whole log takes under a second and a search or
re-sort a few hundredths of a second.

- **Search** the callsign: plain text matches anywhere in the call, ignoring case (`g4ab` finds G4ABC and G4ABC/P);
  `*` and `?` are wildcards over the whole call (`G4*`, `*/P`, `M0??Z`). The table updates as you type.
- **Band** and **mode** filters; the line under the table shows how many QSOs match, e.g. "12 of 4,310 QSOs".
- Click a row to select that QSO on the QSO Log layer and centre the map on it.
- The table updates when you log a QSO, when an ADIF import finishes, and when the QSO Log layer is edited
  elsewhere in QGIS (for example a QSO deleted in the attribute table). **Reload** re-reads it by hand.
- The table is read-only: edit or delete QSOs in the layer's attribute table as usual.

## Worked before
As you type a callsign in Quick Log, a line under it shows either **New call** (green) or, for example,
"Worked 3 times — last 2026-11-02 18:40Z on 40m CW · new band (20m)". It says whether the band and mode now
selected are new for that station (orange) or already worked (normal text colour).

Callsigns are compared ignoring case and spaces, and for worked-before the station's own call is used: G4ABC,
G4ABC/P, G4ABC/M and F/G4ABC all count as the same station (the line says "as G4ABC/P" when the last QSO used a
different form). The base call is the longest part between the slashes that contains both letters and digits.

The Live Spots table has a **Worked** column: *New* (green) for a station you have never worked, *New band*
(orange) for one worked before but not on the spot's band, and *Worked* otherwise.

## Contest mode
On the **Log** tab, tick **Contest mode** to be warned about duplicate contacts.

- **Start (UTC)** — the contest start; only QSOs from this time on count. Ticking Contest mode sets it to now;
  change it if you joined late or are restarting GridSpot mid-contest, or press **Start now**. It is remembered.
  Contacts from earlier contests or ordinary operating, before the start, are never dupes.
- **Contest end** (from v0.3.2) — shown under the start, e.g. *Ends 2359Z Sun 29 Nov*: the start plus the
  preset's duration (CQ WW 48 h, RSGB 80m Club Championship 90 minutes and so on), or the duration you last
  entered for that preset in the Cabrillo or ADIF export dialog. The end minute is included, as in the export.
  The live dupe checks stop there: QSOs logged after the end are not shaded or warned about as dupes (their
  tooltip in the Log tab says *After the contest end*), contest QSOs are never dupes of them, and once the end
  has passed Quick Log gives no DUPE warning and Live Spots counts the whole log again. With no duration (Custom /
  none, the generic serial-number contest, or a duration of 0) it shows *No end set* and dupes count from the
  start onwards, as before.
- **Dupe rule** — *Callsign per band* (the default, and the most common contest rule), *Callsign per band and
  mode*, or *Callsign once only*.
- When the callsign in Quick Log is a dupe, a red **DUPE** label shows when you worked it and on which band and
  mode. Pressing Log QSO then asks you to confirm: **Log anyway** saves it (marked "dupe, logged anyway" in the
  status line), **Cancel** keeps the form as it is.
- In the Log tab, dupes in the contest (start to end) are shaded red, the count line shows how many there are, and
  **Show dupes only** lists just them.
- For dupes the callsign is compared exactly as logged (ignoring case and spaces), so G4ABC/P is *not* a dupe of
  G4ABC — contest rules normally treat a portable station as a different station.
- **Worked before in contest mode**: the Quick Log line still summarises the whole log ("Worked once — last ..."),
  and adds **· new in this contest** when the station was worked only before the contest start. The Live Spots
  **Worked** column counts only QSOs in the contest (start to end) while Contest mode is on and the contest has
  not ended (the whole log otherwise).
- The contest settings are remembered between sessions; untick Contest mode when the contest is over.
- **Exchange**: while Contest mode is on, Quick Log shows **Exch Sent** and **Exch Rcvd** for the contest exchange
  (serial number, locator, county code and so on). With **Auto serial** ticked (the default) Exch Sent holds the
  next serial number — 001, 002, … counted from the QSOs logged since the contest start — and moves on after each
  QSO; untick it to type a fixed exchange such as your locator. Exch Rcvd is cleared after each QSO. Both are
  stored upper-case, shown in the Log tab, and written to ADIF as `STX`/`SRX` (numbers) and
  `STX_STRING`/`SRX_STRING` (as logged); ADIF import reads them back. Outside contest mode they are hidden and not
  stored.

## Contest presets
The **Preset** picker in the Contest section sets everything for a common contest in one go. The picker stretches
across the section, so at the usual 460 px panel width every preset name shows in full; if your font or display
scaling makes a name too long for the closed picker, the drop-down list is still wide enough for the longest name,
the picker's tooltip gives the full name, and the line under the picker starts with it (from v0.2.12).

- **Exch Sent**: either Auto serial (001, 002, …) or your own fixed exchange — your CQ zone (14 for the UK), ITU zone
  (27 for the UK), *zone DX* for CQ WW RTTY, or your power for ARRL DX. Change it if you operate from elsewhere (or
  type your society, e.g. RSGB, as an IARU HQ station); GridSpot remembers your own value for each preset.
- **Exch Rcvd**: the hint in the field shows what to copy, and the received exchange is checked when you log. A CQ
  zone must be 1–40, an ITU zone 1–90 (or a society abbreviation), a serial digits only, an ARRL DX exchange a US
  state or Canadian province, and CQ WW RTTY a zone plus state/province or DX. A doubtful exchange only brings up a
  warning — **Log anyway** saves the QSO as copied (noted "exchange queried, logged anyway"), **Cancel** keeps the
  form so you can correct it. Nothing is ever blocked.
- **Dupe rule**: set to the contest's rule (you can still change it by hand afterwards).
- **Cabrillo**: the export dialog starts with the contest's `CONTEST:` name and matching category (e.g.
  CATEGORY-MODE: CW, or CATEGORY-BAND: 80M for the RSGB 80m CC), and the QSO lines use the contest's exchange
  layout: RST then the exchange; for CQ WW RTTY the zone and state/province (or DX) as two fields, e.g.
  `599 14 DX`; for the RSGB 80m CC, PSK63 is written as `PS` and RTTY as `RY`.

**Custom / none** (the default) changes nothing: your own Exch Sent, Auto serial and dupe rule, no exchange check,
and the v0.2.9 Cabrillo layout. Choosing it after a preset leaves the current settings as they are. The preset is
remembered between sessions.

| Preset | Exchange (sent / received) | Dupe rule | CONTEST: | Rules checked (2026-12-18) |
|---|---|---|---|---|
| Serial-number contest (generic) | RST + serial | per band | (your choice) | — |
| RSGB 80m Club Championship | RS(T) + serial from 001 (0 if none sent) | per band and mode (PSK63 and RTTY separately) | RSGB-80M-CC | [rules](https://www.rsgbcc.org/hf/rules/2026/r80mcc.shtml), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml) |
| RSGB 80m Autumn Series | RS(T) + serial | per band and mode (PSK63 and RTTY separately) | RSGB-80M-AUT | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=80mspcw), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml) |
| RSGB AFS 80m/40m – CW / SSB | RS(T) + serial; set CLUB: on export | per band and mode | RSGB-AFS-CW / RSGB-AFS-SSB | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=afsssb), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml), [names](https://www.rsgbcc.org/hf/information/cabrillo.shtml) |
| RSGB 1.8 MHz (Top Band) | RST + serial + UK district code (599 001 NL); non-UK: serial only | per band and mode | RSGB-160 | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=1sttopband), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml), [templates](https://www.rsgbcc.org/hf/formats/templates.shtml) |
| RSGB Commonwealth (BERU) | RST + serial; HQ stations add HQ (599 001 HQ) | per band (approximate, see below) | RSGB-COMMONWEALTH | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=BERU), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml) |
| RSGB Low Power | RST + serial + power, W as the decimal point (599 001 1W5; 1W, 10W, QRO) | per band | RSGB-LOW-POWER | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=LPFD), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml) |
| RSGB CW Field Day (NFD) | RST + serial | per band | RSGB-NFD | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=NFD), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml) |
| RSGB SSB Field Day | RS + serial | per band | RSGB-SSB-FD | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=SSBNFD), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml) |
| RSGB IOTA Contest | RS(T) + serial; island stations add their IOTA ref (599 001 EU-005) | per band and mode | RSGB-IOTA | [rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=iota), [Cabrillo](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml), [templates](https://www.rsgbcc.org/hf/formats/templates.shtml) |
| CQ WW DX – SSB / CW | RS(T) + CQ zone | per band | CQ-WW-SSB / CQ-WW-CW | [rules](https://cqww.com/rules.htm), [Cabrillo](https://cqww.com/cabrillo.htm) |
| CQ WW RTTY | RST + CQ zone + state/province (W/VE) or DX | per band | CQ-WW-RTTY | [rules](https://www.cqwwrtty.com/rules.htm), [Cabrillo](https://www.cqwwrtty.com/cabrillo.htm) |
| CQ WPX – SSB / CW | RS(T) + serial from 001 | per band | CQ-WPX-SSB / CQ-WPX-CW | [rules](https://www.cqwpx.com/rules.htm), [Cabrillo](https://www.cqwpx.com/cabrillo.htm) |
| IARU HF Championship | RS(T) + ITU zone, or society (HQ stations) | per band and mode | IARU-HF | [rules](https://contests.arrl.org/ContestRules/IARU-HF-Rules.pdf), [names](https://contestcalendar.com/cabnames.php) |
| ARRL DX – CW / SSB (from DX) | sent: RS(T) + power; received: RS(T) + state/province | per band | ARRL-DX-CW / ARRL-DX-SSB | [rules](https://contests.arrl.org/ContestRules/DX-Rules.pdf), [names](https://contestcalendar.com/cabnames.php) |

Notes on the RSGB presets (v0.2.11; all rules checked on 2026-12-18 against the 2026 rules on rsgbcc.org):

- **Exch Sent with your own part**: for 1.8 MHz, Low Power, Commonwealth and IOTA, Exch Sent is the automatic serial
  followed by your own fixed part — your district code (e.g. `001 NL`), your power (`001 5W`), `HQ` for a Commonwealth
  HQ station, or your IOTA reference (`001 EU-005`). Type it once after the serial; GridSpot keeps it with each new
  serial and remembers it for that preset. Leave it empty if you have none (non-UK stations in the 1.8 MHz contest,
  non-HQ stations in the Commonwealth, mainland stations in IOTA).
- **Cabrillo fillers**: where the second exchange field is empty, the export writes the hyphens the RSGB examples use
  (`--` for 1.8 MHz and Commonwealth, `---` for Low Power, `------` for IOTA).
- **Received checks**: a UK district code must be two letters, a Commonwealth extra must be `HQ`, a Low Power power
  must look like `5W`, `1W5` or `QRO`, and an IOTA reference like `EU-005` (continent + three digits). As always only
  a warning with Log anyway / Cancel.
- **Commonwealth dupe check is approximate**: the 2026 rules do not state a dupe rule in so many words, so the preset
  uses once per band (the contest is CW only). Check the rules if in doubt.
- **AFS**: all entries are Assisted (the dialog starts with CATEGORY-ASSISTED: ASSISTED); fill in **CLUB:** with your
  society's name in the export dialog.
- **IOTA header lines** (from v0.2.13): with the RSGB IOTA preset, the export dialog shows an **IOTA header lines**
  group and the export writes the IOTA-only header lines itself. Only tags and values the RSGB documents are used
  (checked 2026-12-18 on the [RSGB Cabrillo page](https://www.rsgbcc.org/hf/rules/Cabrillo/Cabrillo-Information.shtml),
  "RSGB IOTA Contest" notes 1–9, and the [2026 rules](https://www.rsgbcc.org/cgi-bin/hfcontest_rules.pl?year=2026&contest=iota)):

  | Dialog field | Header line | Values |
  | --- | --- | --- |
  | Station | `CATEGORY-LOCATION:` | `NON-DXPEDITION` (island station – fixed), `DXPEDITION` (island station – DXpedition), `WORLD` |
  | Island name | `IOTA-ISLAND-NAME:` | the island's name, e.g. `Great Britain`; left out for World stations (RSGB note 1) |
  | Operating time | `CATEGORY-TIME:` | `24-HOURS` or `12-HOURS` (RSGB note 8) |
  | Newcomer | `CATEGORY-OVERLAY:` | `NEWCOMER`, only when ticked (RSGB note 6; single operators licensed under 3 years) |

  CATEGORY-OPERATOR, -ASSISTED, -MODE and -POWER come from the usual Category choices. If **Location** is empty, it is
  filled in with the island name, as the [WWROF Cabrillo header spec](https://wwrof.org/cabrillo/cabrillo-v3-header/)
  asks for RSGB-IOTA ("includes Island Name (not IOTA reference number)"). The **IOTA reference** has no header tag in
  any official source: it is sent in the QSO lines (Exch Sent, `001 EU-005`; `------` for World stations, see the
  [templates](https://www.rsgbcc.org/hf/formats/templates.shtml)). The dialog's reference field is filled in from the
  preset's Exch Sent and is used to check that every QSO sends it. An island station with no reference gets a
  warning with **Export anyway** / **Cancel**. Values are remembered for next time.

  **Multi-operator entries**: **MULTI-1** and **MULTI-2** are CATEGORY-OPERATOR MULTI-OP with CATEGORY-TRANSMITTER
  ONE or TWO (Entry: Multi-single or Multi-two on the Log tab). They need a transmitter number (0 or 1) at the end of
  every QSO line, which GridSpot records from v0.3.3 (see
  [Multi-operator logs: transmitter number](#multi-operator-logs-transmitter-number)); the export warns about a
  MULTI-OP entry with any other transmitter category. The category is still confirmed on the RSGB upload page: the
  RSGB page says the header is overwritten by what you enter in the log robot when you upload, so check the robot's
  dialogue.
- Mixed-mode contests (1.8 MHz in February, IOTA) let you work a station once on CW and once on SSB on each band,
  hence per band and mode.

Left out, with the reason:

- **AFS Datamodes**: the rules are clear, but no official Cabrillo CONTEST: name could be found on the RSGB pages.
- **Club Calls**: the exchange sent on air (HQ / CM / NC plus a club abbreviation) differs from the Cabrillo template
  (CLUB / MEMBER / NONE plus the club name), and the official example could not be read in full, so the layout could
  not be confirmed.
- **RoLo** and the **21/28 MHz** contests: not in the 2026 RSGB HF contest calendar.
- **CQ WPX RTTY** and other RSGB HF contests (UKEI DX, Eclipse, FT4 series, GR2HQ, 80m CC Sprints, RoPoCo, RSGB DX)
  were not checked for this release.

Use Custom / none for these, or add a preset as below. Rules change from year to year: check the current rules before
a contest.

### Adding a preset
Presets live in `contest_presets.py` in the `PRESETS` dictionary; the picker, the exchange check and the export all
read it, so adding an entry is enough — no UI changes. Example:

```python
("my_contest", {
    "label": "My Contest",               # text in the picker
    "contest": "MY-CONTEST",             # Cabrillo CONTEST: name ("" = leave as typed)
    "rule": lu.RULE_BAND,                # RULE_BAND, RULE_BAND_MODE or RULE_ONCE
    "sent": "fixed",                     # "serial" (Auto serial), "fixed", or
                                         #   "serial+fixed" (serial then your own part)
    "sent_default": "14",                # first fixed value offered (fixed and serial+fixed)
    "sent_hint": "your CQ zone",         # placeholder in Exch Sent
    "rcvd": "cq_zone",                   # check: serial, cq_zone, itu_zone_or_society,
                                         #   state_province, cq_zone_qth, serial_district,
                                         #   serial_hq, serial_power or serial_iota
    "rcvd_hint": "CQ zone 1–40",         # placeholder in Exch Rcvd
    "exch_tokens": 1,                    # exchange fields in the Cabrillo QSO line
    "exch_pad": "-",                     # optional filler for empty extra fields, e.g. "--"
    "categories": {"CATEGORY-MODE": "CW"},   # optional export dialog defaults
    "mode_codes": {"PSK63": "PS"},       # optional mode code overrides
    "summary": "RST + CQ zone; once per band.",
    "sources": ["https://example.org/rules"],   # where the rules were checked
    "checked": "2026-12-18",             # date checked
}),
```

New received-exchange checks go in the `CHECKS` dictionary (a function that returns `None` when the exchange looks
right, or a short message). `validate_presets()` reports missing or unknown fields; the test suite runs it.

## Exporting a Cabrillo log
Contest organisers want logs in **Cabrillo 3.0** format. On the **Log** tab press **Export Cabrillo…** (Contest
section). The dialog has:

- **Header fields**: Callsign, Contest (free text with examples such as RSGB-80M-CC, ARRL-DX-CW, CQ-WW-SSB — use the
  name in the contest rules), the seven **Category** choices with the values from the specification, Grid locator
  (filled in from your Home QTH), Location, Club, Name, Address (one line per line, up to 6), Email, Operators,
  Soapbox and an optional Claimed score. Everything you enter is remembered for next time.
- **IOTA header lines** (RSGB IOTA preset only, while Contest is RSGB-IOTA): station type, island name, IOTA reference,
  operating time and Newcomer — see "IOTA header lines" under Contest presets.
- **Start (UTC)**, **Duration** and **End (UTC)**: the contest period — see [Contest period](#contest-period).
  The line beside "Leave out dupes" shows how many QSOs and dupes fall in it, and the line below how many will be
  exported and how many outside the period are left out.
- **Leave out dupes** (off by default): normally dupes are left in the log — the organisers' checking software
  removes them without penalty, while a QSO you remove wrongly is lost. Tick it only if the rules ask for it.
- **Save as**: by default `<CALL>_<CONTEST>.log` in the folder you last used (your home folder the first time).

GridSpot writes two files:

- the **Cabrillo log** (`.log`): `START-OF-LOG: 3.0`, the header tags (`CREATED-BY: GridSpot <version>`, contest,
  callsign, categories and the rest), one `QSO:` line per contact in time order, then `END-OF-LOG:`.
- the **dupe sheet** (`<name>_dupes.txt`): contest, callsign, period and dupe rule, then the calls worked on each
  band (each band and mode, under the "per band and mode" rule) in alphabetical order with counts, then every dupe
  with its time and the earlier QSO it duplicates. Dupes use the rule chosen in Contest mode.

How the QSO lines are written (choices made for you):

- Layout: the specification's general, contest-independent template —
  `QSO: freq mo date time my-call rst-sent exch-sent call rst-rcvd exch-rcvd` — in its fixed columns (call 13
  wide, RST 3, exchange 6). If no QSO in the period has an RST, or none has an exchange, that column is left out
  of every line; a QSO missing a value the others have gets `-` so the columns stay in step, with a warning.
- Frequency: in kHz (rounded to the nearest kHz) up to 30 MHz. If a QSO has no frequency, the band's designator is
  used instead (1800, 3500, 7000, 14000, 21000, 28000 … — the specification allows the band for HF). 6 m and up
  always use the band designator: 50, 70, 144, 222, 432, 902, 1.2G and so on.
- Mode: CW → CW; SSB, USB, LSB and AM → PH; FM → FM; RTTY → RY; FT8, FT4, PSK31 and other data modes → DG. A QSO
  with no mode is written as `??` with a warning — correct it before you submit.
- Date `yyyy-mm-dd` and time `hhmm`, both UTC. QSOs in the period are those from the start minute to the end
  minute inclusive.
- Lines end with CR LF and the file is plain ASCII: accented letters are transliterated (Siân → Sian, Glyndŵr →
  Glyndwr) and anything else becomes `?`, each with a warning. Callsigns keep only A–Z, 0–9 and `/`.
- Contest names are upper-cased with spaces turned into `-`; a name with other characters, or over 32 characters,
  gets a warning. Soapbox and Operators are wrapped onto several lines of up to 75 characters.

After the export a summary shows the QSOs written, the dupes (included or left out), QSOs per band, both file paths
and any warnings: missing frequency, missing exchange or RST, missing mode, non-ASCII text, or QSOs with no time.

With a contest preset chosen (see [Contest presets](#contest-presets)) the contest name, categories, exchange fields
and mode codes follow that preset; with Custom / none the layout is exactly as described above.

Check the log with the contest's own robot or checker before the deadline: GridSpot writes the general template,
and a few contests want their own exchange layout or extra header tags.

### Contest period
A contest runs for a set time, so the export writes only the QSOs inside the period you give, never the whole log
(and not the Log tab's search or filters).

- **UTC**: Start and End are UTC, as the QSO times are stored (Quick Log records UTC; ADIF import reads
  `QSO_DATE`/`TIME_ON`, which are UTC). Do not enter local time — in the UK, add nothing in winter but take an
  hour off BST in summer.
- **Inclusive, to the minute**: a QSO logged in the start minute or the end minute is exported. A 48-hour contest
  from 0000 Saturday therefore ends at **2359** Sunday; the IARU HF Championship (1200 Saturday to 1159 Sunday)
  ends at 1159.
- **Defaults**, in this order: (1) the contest start recorded in Contest mode — to now while the contest is on (or
  start + duration once that has passed); with Contest mode off, it is used only if QSOs with an exchange were
  logged since it, ending at the last of them; (2) otherwise the first and last QSO on the most recent UTC day that
  has exchange data; (3) otherwise the last 24 hours. The period you export with is remembered and offered again
  while the default start is the same (same contest); an end you left at its default follows the new default.
- **Duration**: hours and minutes. Changing the start or the duration sets End = start + duration (the last
  included minute); you can still edit End afterwards. 0 h 0 min leaves End alone. A preset fills in the
  contest's nominal length where the official rules state it; for a club contest, a new contest or Custom / none,
  type your own. The duration is remembered per preset.
- **Before exporting** the dialog shows the number of QSOs to be exported and the number outside the period that
  are left out. A period with no QSOs cannot be exported (Export shows why and nothing is written). If some QSOs in
  the period have no received exchange (while others have one, or a preset is chosen), Export asks first:
  **Export anyway** or **Cancel**.
- **Dupes**: the dupe sheet and **Leave out dupes** look only at QSOs inside the period, so a station worked in an
  earlier contest or in ordinary operating is not a dupe. The header and per-band summary count only the exported
  QSOs; GridSpot does not calculate a score (CLAIMED-SCORE is what you type).
- **Operating-time limits are not enforced**: some contests limit how long you may operate inside the period, e.g.
  CQ WPX single-operator 36 of the 48 hours with off-times of at least 60 minutes, the CQ WW/WPX Classic overlay
  24 hours, and the 12-hour categories of the RSGB Commonwealth and IOTA contests (off-periods of at least 60
  minutes). Export the full period; the organisers apply those rules.
- **ADIF export** can use a period too (from v0.3.1): see [ADIF export by period](#adif-export-by-period).

Nominal durations in the presets (official rules checked 2026-12-18):

| Preset | Duration | Period in the rules |
|---|---|---|
| RSGB 80m Club Championship | 90 min | 2000–2130 UTC (Feb/Mar), 1900–2030 UTC (Apr–Jul) |
| RSGB 80m Autumn Series | 90 min | 90-minute sessions |
| RSGB AFS CW / SSB | 4 h | 1300–1700 UTC |
| RSGB 1.8 MHz | 3 h | 2000–2300 UTC |
| RSGB Commonwealth (BERU) | 24 h | 1000–1000 UTC |
| RSGB International Low Power | 7 h | 0900–1200 and 1300–1600 UTC (the 1200–1300 break is not enforced) |
| RSGB CW Field Day | 24 h | 1500–1500 UTC |
| RSGB SSB Field Day | 24 h | 1300–1300 UTC |
| RSGB IOTA | 24 h | 1200–1200 UTC |
| CQ WW DX SSB / CW, CQ WW RTTY | 48 h | 0000 Saturday – 2359 Sunday UTC |
| CQ WPX SSB / CW | 48 h | 0000 Saturday – 2359 Sunday UTC |
| IARU HF Championship | 24 h | 1200 Saturday – 1159 Sunday UTC |
| ARRL DX CW / SSB | 48 h | 0000 Saturday – 2359 Sunday UTC |

The generic serial-number contest and Custom / none have no duration: type your own.

## Multi-operator logs: transmitter number
From v0.3.3, GridSpot records which transmitter made each QSO, as multi-single and multi-two Cabrillo logs need
(the [WWROF Cabrillo QSO spec](https://wwrof.org/cabrillo/cabrillo-qso-data/): a final column of 0 or 1 for
MULTI-OP with CATEGORY-TRANSMITTER ONE or TWO; not used otherwise).

- **Entry:** in the Log tab's contest section picks **Single op**, **Multi-single (M/S)**, **Multi-two (M/2)** or
  **Multi-multi (M/M)**. It is the same setting as the Cabrillo dialog's CATEGORY-OPERATOR and
  CATEGORY-TRANSMITTER (SINGLE-OP/ONE, MULTI-OP/ONE, MULTI-OP/TWO, MULTI-OP/UNLIMITED): change either and the other
  follows. A category the picker cannot show exactly (e.g. LIMITED or CHECKLOG) is kept as you set it.
- **Tx** on the Quick Log tab appears in contest mode with an M/S or M/2 entry. Set it to 0 or 1; it is remembered
  between QSOs and after a restart, and saved with each QSO. Otherwise it is hidden and nothing is saved.
- The number is stored in a new whole-number field, `tx_num`. An existing log gets the field the first time v0.3.3
  opens it, in the same way as the exchange fields (nothing copied or rewritten; existing QSOs keep every value and
  have no number).
- The Log tab has a **Tx** column, hidden until at least one QSO has a transmitter number.
- **Cabrillo**: for MULTI-OP with CATEGORY-TRANSMITTER ONE or TWO every QSO line ends with the transmitter number.
  The dialog says how many QSOs in the period have none; they are written as `?` and Export asks **Export anyway** /
  **Cancel**. Numbers other than 0 or 1 are flagged in the summary. Single-op, multi-multi and other logs are
  byte-for-byte as in v0.3.2.
- **ADIF** has no transmitter field, so export writes it as the application field `APP_GRIDSPOT_TX` (e.g.
  `<APP_GRIDSPOT_TX:1:N>1`) and ADIF import reads it back. Logs without transmitter numbers export exactly as in
  v0.3.2 (apart from the creation timestamp).
- Dupe rules are unchanged: a station worked on transmitter 0 is still a dupe on transmitter 1.

## ADIF export by period
From v0.3.1, **Export ADIF** opens a small dialog before asking where to save, so you can send just one contest's
QSOs (or any time window) to LoTW, QRZ.com, Club Log and so on:

- **Whole log** writes every QSO, byte-for-byte as v0.3.0 did (only the `CREATED_TIMESTAMP` differs, as before).
  It is the default outside contest mode, so nothing changes unless you choose Period.
- **Period** writes only the QSOs from Start (UTC) to End (UTC). The Start / Duration / End rows work exactly as in
  the Cabrillo dialog: 24-hour UTC times, both end minutes included, End = start + duration − 1 minute, and End can
  still be edited. QSOs with no time are left out.
- In contest mode, or with a contest preset that has a duration, the dialog starts on **Period**, pre-filled from
  the contest start and the preset's duration, as the Cabrillo dialog is.
- The dialog shows how many QSOs will be exported and how many outside the period are left out. With no QSOs in
  the period it says so and nothing is written.
- The last ADIF period is remembered (separately from the Cabrillo one), in the same way as the Cabrillo period.
- The file has the same ADIF 3.1.4 header and fields as a whole-log export, in log order.

### Logs made before v0.2.9
v0.2.9 adds two text fields, `exch_sent` and `exch_rcvd`, to the QSO Log GeoPackage. An existing log gets them
automatically the first time v0.2.9 opens it (a column is added through the data provider; nothing is copied or
rewritten); the existing QSOs keep every value and simply have empty exchanges. v0.2.8 reads and writes fields by
name and leaves the new ones empty, so going back to it should still work.

## Problems and the message log
If something goes wrong in the background, for example the undo after a failed ADIF import write, or a message that
cannot be shown on the message bar while QGIS is closing, GridSpot writes it to the **GridSpot** tab of the QGIS Log
Messages panel (View ▸ Panels ▸ Log Messages). Please include anything shown there when reporting an issue.

## Licence
GridSpot is free software, licensed under the GNU General Public License, version 2 or (at your option) any later
version (GPL-2.0-or-later). The full text of the GNU GPL version 2 is in the `LICENSE` file included with the plugin.
