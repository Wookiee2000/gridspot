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
- Home QTH — your operating location as a Maidenhead grid (IO91wm) or decimal `lat, lon`, saved in settings. There is no default: the panel asks for it the first time it opens and shows a red warning until it is set, because every beam heading, path, distance ring and the AEQD centre is calculated from it. Great-circle beam lines to every contact, coloured by band.
- Basemap toggle — OpenStreetMap tiles (needs internet) or the world map bundled with QGIS (works offline), always placed at the bottom of the layer list.
- Beam heading readout: short path / long path bearing and distance.
- Azimuthal equidistant (AEQD) projection toggle centred on your QTH.
- Geodesic distance rings (1000, 2500, 5000, 10000, 15000 km).
- Grey line (solar terminator) overlay with sun position, refreshed every minute.
- Live Spots tab: POTA activator spots (api.pota.app), optional auto-refresh every 60 s,
  SP/LP heading and distance per spot, select a spot to highlight its beam, double-click to prefill the log.
  A request that gets no answer within 20 s is cancelled; on any error the previous spots stay on screen.
