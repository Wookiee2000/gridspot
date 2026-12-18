# Ham Logger — QGIS amateur radio contact logger

QGIS 3.22+ plugin (tested target: 3.44). Open via Plugins > Ham Logger, or the toolbar button.

## Install
Plugins > Manage and Install Plugins > Install from ZIP > choose `ham_logger.zip`, then enable "Ham Logger".
(Or copy the `ham_logger` folder into your QGIS profile's `python/plugins/` folder and restart QGIS.)

## Features
- Quick Log tab: log QSOs (callsign, freq kHz, band auto-filled, mode, RST sent/rcvd, Maidenhead grid, comment)
  into a GeoPackage at `<QGIS profile>/ham_logger_qsos.gpkg` (layer `qso_log`).
- ADIF import / export (pure Python, ADIF 3.1.4). Re-importing a file skips QSOs already in the log
  (same callsign, date/time to the minute, band and mode). UTF-8 and Windows-1252 files are both read.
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

- **Start** (UTC) — only QSOs from this time on count. Ticking Contest mode sets it to now; change it if you
  joined late or are restarting Ham Logger mid-contest, or press **Now**.
- **Dupe rule** — *Callsign per band* (the default, and the most common contest rule), *Callsign per band and
  mode*, or *Callsign once only*.
- When the callsign in Quick Log is a dupe, a red **DUPE** label shows when you worked it and on which band and
  mode. Pressing Log QSO then asks you to confirm: **Log anyway** saves it (marked "dupe, logged anyway" in the
  status line), **Cancel** keeps the form as it is.
- In the Log tab, dupes since the start are shaded red, the count line shows how many there are, and
  **Show dupes only** lists just them.
- For dupes the callsign is compared exactly as logged (ignoring case and spaces), so G4ABC/P is *not* a dupe of
  G4ABC — contest rules normally treat a portable station as a different station.
- The contest settings are remembered between sessions; untick Contest mode when the contest is over.
- **Exchange**: while Contest mode is on, Quick Log shows **Exch Sent** and **Exch Rcvd** for the contest exchange
  (serial number, locator, county code and so on). With **Auto serial** ticked (the default) Exch Sent holds the
  next serial number — 001, 002, … counted from the QSOs logged since the contest start — and moves on after each
  QSO; untick it to type a fixed exchange such as your locator. Exch Rcvd is cleared after each QSO. Both are
  stored upper-case, shown in the Log tab, and written to ADIF as `STX`/`SRX` (numbers) and
  `STX_STRING`/`SRX_STRING` (as logged); ADIF import reads them back. Outside contest mode they are hidden and not
  stored.

## Exporting a Cabrillo log
Contest organisers want logs in **Cabrillo 3.0** format. On the **Log** tab press **Export Cabrillo…** (Contest
section). The dialog has:

- **Header fields**: Callsign, Contest (free text with examples such as RSGB-80M-CC, ARRL-DX-CW, CQ-WW-SSB — use the
  name in the contest rules), the seven **Category** choices with the values from the specification, Grid locator
  (filled in from your Home QTH), Location, Club, Name, Address (one line per line, up to 6), Email, Operators,
  Soapbox and an optional Claimed score. Everything you enter is remembered for next time.
- **Period**: defaults to the contest start time from Contest mode until now; the line beside "Leave out dupes"
  shows how many QSOs and dupes fall in it.
- **Leave out dupes** (off by default): normally dupes are left in the log — the organisers' checking software
  removes them without penalty, while a QSO you remove wrongly is lost. Tick it only if the rules ask for it.
- **Save as**: by default `<CALL>_<CONTEST>.log` in the folder you last used (your home folder the first time).

Ham Logger writes two files:

- the **Cabrillo log** (`.log`): `START-OF-LOG: 3.0`, the header tags (`CREATED-BY: Ham Logger <version>`, contest,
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

Check the log with the contest's own robot or checker before the deadline: Ham Logger writes the general template,
and a few contests want their own exchange layout or extra header tags.

### Logs made before v0.2.9
v0.2.9 adds two text fields, `exch_sent` and `exch_rcvd`, to the QSO Log GeoPackage. An existing log gets them
automatically the first time v0.2.9 opens it (a column is added through the data provider; nothing is copied or
rewritten); the existing QSOs keep every value and simply have empty exchanges. v0.2.8 reads and writes fields by
name and leaves the new ones empty, so going back to it should still work.
