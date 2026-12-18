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
