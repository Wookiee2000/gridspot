"""
dock_widget.py — GridSpotDockWidget

Provides the complete GridSpot UI:
  • Quick Log tab  — callsign, freq, band, mode, RST, grid, comment,
                     live SP/LP/distance beam readout, Home QTH, map toggles.
  • Live Spots tab — POTA, WWFF, SOTA, DX-cluster, other xOTA and RBN spots
                     (see spot_sources.py) with SP°/LP°/distance, auto-refresh,
                     double-click to pre-fill Quick Log, hover-beam highlight,
                     "Pick spot on map" tool (click a spot or QSO point on
                     the map for its beam; works in AEQD too).  Auto-refresh
                     pauses while the panel is hidden or QGIS is minimised.
  • ADIF import runs as a background QgsTask (AdifImportTask) with progress
    and Cancel, so QGIS stays responsive on large logs.

Layers managed by this widget:
  • QSO Log         — persistent GeoPackage (Points)
  • QSO Paths       — in-memory MultiLineString, great-circle arcs, band-coloured
  • Live Spots      — in-memory Points, band-coloured
  • Distance Rings  — in-memory MultiLineString, labelled geodesic rings
  • Highlight Beam  — in-memory MultiLineString, single bright arc to selected spot
  • Grey Line (Night) — in-memory Polygon, night hemisphere (built directly in
                        the AEQD CRS when that projection is on)
  • Sun Position    — in-memory Point, subsolar position
"""

import json
import math
import os
import time
from datetime import datetime, timezone

from qgis.PyQt.QtCore import (
    QAbstractTableModel, QDateTime, QEvent, QModelIndex, Qt, QTimer, QUrl,
    QUrlQuery, QVariant,
)
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QTableView,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    NULL,
    Qgis,
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsCsException,
    QgsDistanceArea,
    QgsFeature,
    QgsFeatureRequest,
    QgsFillSymbol,
    QgsField,
    QgsFields,
    QgsGeometry,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsMessageLog,
    QgsNetworkAccessManager,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsProject,
    QgsProviderRegistry,
    QgsRasterLayer,
    QgsRendererCategory,
    QgsSettings,
    QgsTask,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)
from qgis.gui import QgsMapTool

from .adif_utils import (
    format_adif, freq_khz_to_band, latlon_to_maidenhead, maidenhead_to_latlon,
    parse_adif, parse_location, adif_tx,
)
from . import spot_sources as ss
from . import log_utils as lu
from . import cabrillo as cab
from . import contest_presets as cp
from .cabrillo_dialog import (
    AdifExportDialog, CabrilloExportDialog, TEXT_FIELDS as CAB_TEXT_FIELDS,
)
from .migration import NEW_GPKG, OLD_GPKG, migrate_gpkg, migrate_settings

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

POTA_SPOTS_URL = "https://api.pota.app/spot/activator"
WWFF_SPOTS_URL = "https://spots.wwff.co/static/spots.json"
SPOTHOLE_SPOTS_URL = "https://spothole.app/api/v3/spots"
SETTINGS_SOURCES_KEY = "gridspot/spot_sources"


def _plugin_version():
    try:
        with open(os.path.join(os.path.dirname(__file__), "metadata.txt"),
                  encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("version="):
                    return line.split("=", 1)[1].strip()
    except OSError:
        pass
    return "dev"


# Spothole asks clients to identify themselves. QGIS rewrites User-Agent,
# so the plugin also names itself in the Referer header.
CLIENT_ID = f"QGIS-GridSpot/{_plugin_version()}"
REFERER = f"qgis-plugin://gridspot/{_plugin_version()}"
MODES = ["SSB", "CW", "FT8", "FT4", "FM", "RTTY", "PSK31", "PSK63"]
BANDS = [
    "160m", "80m", "60m", "40m", "30m", "20m",
    "17m", "15m", "12m", "10m", "6m", "2m", "70cm",
]
SETTINGS_QTH_KEY = "gridspot/home_qth"
ROLE_PROPERTY = "gridspot/role"   # custom layer property used to re-find our layers
OLD_ROLE_PROPERTY = "ham_logger/role"   # same tag in projects saved by Ham Logger
SPOTS_TIMEOUT_MS = 20_000           # abort hung spot requests after 20 s
DISTANCE_RINGS_KM = [1000, 2500, 5000, 10000, 15000]
SPOT_COLUMNS = ["Callsign", "Freq", "Mode", "Grid", "SP°", "LP°", "Dist(km)",
                "Source", "Ref", "Worked"]
SPOT_WORKED_COL = 9
SETTINGS_CONTEST_ON_KEY = "gridspot/contest_on"
SETTINGS_CONTEST_START_KEY = "gridspot/contest_start"
SETTINGS_CONTEST_RULE_KEY = "gridspot/contest_rule"
SETTINGS_CONTEST_SERIAL_KEY = "gridspot/contest_auto_serial"
SETTINGS_CABRILLO_PREFIX = "gridspot/cabrillo/"      # + header tag, e.g. CONTEST
SETTINGS_CABRILLO_IOTA_PREFIX = "gridspot/cabrillo_iota/"   # + location, island_name...
IOTA_PRESET = "rsgb_iota"
SETTINGS_CABRILLO_DIR_KEY = "gridspot/cabrillo_dir"
SETTINGS_CONTEST_PRESET_KEY = "gridspot/contest_preset"
SETTINGS_PRESET_SENT_PREFIX = "gridspot/contest_sent/"   # + preset key
# Cabrillo export period (v0.2.14): last start/end (UTC ISO), the default
# start they were chosen against, and the duration per preset (minutes).
SETTINGS_CABRILLO_PERIOD_START_KEY = "gridspot/cabrillo_period/start"
SETTINGS_CABRILLO_PERIOD_END_KEY = "gridspot/cabrillo_period/end"
SETTINGS_CABRILLO_PERIOD_BASIS_KEY = "gridspot/cabrillo_period/basis"
SETTINGS_CABRILLO_PERIOD_DEFAULT_END_KEY = "gridspot/cabrillo_period/default_end"
SETTINGS_CABRILLO_DURATION_PREFIX = "gridspot/cabrillo_duration/"   # + preset key
SETTINGS_CABRILLO_PERIOD_PREFIX = "gridspot/cabrillo_period/"
# ADIF export period (v0.3.1): remembered like the Cabrillo one, separately
SETTINGS_ADIF_PERIOD_PREFIX = "gridspot/adif_period/"     # + start, end, basis...
EXCH_SENT_PLACEHOLDER = "e.g. 001 or IO91"
EXCH_RCVD_PLACEHOLDER = "exchange received"
# Contest exchange fields (v0.2.9), added to older GeoPackages when missing
QSO_EXCH_FIELDS = ["exch_sent", "exch_rcvd"]
# Transmitter number per QSO (v0.3.3, multi-operator logs): integer, NULL = none
QSO_TX_FIELD = "tx_num"
SETTINGS_CONTEST_TX_KEY = "gridspot/contest_tx"
# Log tab "Entry:" picker (v0.3.3): (label, CATEGORY-OPERATOR, CATEGORY-TRANSMITTER),
# shared with the Cabrillo export dialog's two category fields
ENTRY_SINGLE, ENTRY_MS, ENTRY_M2, ENTRY_MM = "single", "ms", "m2", "mm"
ENTRY_TYPES = [
    (ENTRY_SINGLE, "Single op", "SINGLE-OP", "ONE"),
    (ENTRY_MS, "Multi-single (M/S)", "MULTI-OP", "ONE"),
    (ENTRY_M2, "Multi-two (M/2)", "MULTI-OP", "TWO"),
    (ENTRY_MM, "Multi-multi (M/M)", "MULTI-OP", "UNLIMITED"),
]
ENTRY_TX = (ENTRY_MS, ENTRY_M2)          # entries with a transmitter number (0 or 1)


def entry_from_categories(operator, transmitter):
    """Entry key for Cabrillo CATEGORY-OPERATOR / CATEGORY-TRANSMITTER values."""
    if str(operator or "").upper() != "MULTI-OP":
        return ENTRY_SINGLE
    return {"ONE": ENTRY_MS, "TWO": ENTRY_M2}.get(str(transmitter or "").upper(), ENTRY_MM)
DAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]     # not locale-dependent
MONTH_NAMES = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
               "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
WORKED_DEBOUNCE_MS = 250    # pause after typing before the look-up runs
LOG_SEARCH_DEBOUNCE_MS = 200
LOG_ALL_BANDS = "All bands"
LOG_ALL_MODES = "All modes"
SPOT_EXTRA_FIELDS = [("ref", QVariant.String), ("ref_name", QVariant.String),
                     ("comment", QVariant.String), ("spotter", QVariant.String),
                     ("spot_time", QVariant.String), ("loc_approx", QVariant.Bool)]

# Background map choices: (label, kind).  "osm" needs internet; "world" is
# the Natural Earth world map bundled with every QGIS install (offline).
BASEMAP_OSM = "OpenStreetMap (online)"
BASEMAP_WORLD = "QGIS world map (offline)"
BASEMAPS = [BASEMAP_OSM, BASEMAP_WORLD]
SETTINGS_BASEMAP_KEY = "gridspot/basemap"
OSM_XYZ_URI = (
    "type=xyz&url=https://tile.openstreetmap.org/{z}/{x}/{y}.png"
    "&zmin=0&zmax=19"
)

# Spectrum-style band palette: dark purple (low bands) → green (20m) → red (high bands)
BAND_COLORS = {
    "160m": "#7B1FA2",
    "80m":  "#5E35B1",
    "60m":  "#3949AB",
    "40m":  "#1E88E5",
    "30m":  "#00ACC1",
    "20m":  "#2E7D32",
    "17m":  "#7CB342",
    "15m":  "#FBC02D",
    "12m":  "#FB8C00",
    "10m":  "#E53935",
    "6m":   "#D81B60",
    "2m":   "#8E24AA",
    "70cm": "#546E7A",
    "Other":"#9E9E9E",
}


def _layer_alive(layer):
    """True if *layer* exists, is valid and its C++ object was not deleted
    (e.g. the user removed it from the Layers panel)."""
    if layer is None:
        return False
    try:
        return layer.isValid() and QgsProject.instance().mapLayer(layer.id()) is not None
    except RuntimeError:
        return False


def _aeqd_centre(crs):
    """(lat_0, lon_0) if *crs* is an azimuthal equidistant projection, else None."""
    try:
        proj = crs.toProj() if crs is not None and crs.isValid() else ""
    except RuntimeError:
        return None
    if "+proj=aeqd" not in proj:
        return None
    params = {}
    for tok in proj.split():
        if tok.startswith("+") and "=" in tok:
            k, v = tok[1:].split("=", 1)
            params[k] = v
    try:
        return float(params.get("lat_0", 0.0)), float(params.get("lon_0", 0.0))
    except ValueError:
        return None


def _unit_vec(lat_deg, lon_deg):
    la, lo = math.radians(lat_deg), math.radians(lon_deg)
    return (math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la))


def _dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _text(value):
    """Attribute value as a plain string; NULL/None become "" (not "NULL")."""
    if value is None or value == NULL:
        return ""
    return str(value)


def _find_role_layer(role):
    """Return a layer already in the project that this plugin created for
    *role* (e.g. after a plugin reload or when a saved project is reopened),
    so we reuse it instead of adding a duplicate."""
    for lyr in QgsProject.instance().mapLayers().values():
        if _layer_role(lyr) == role and lyr.isValid():
            return lyr
    return None


def _layer_role(lyr):
    """The plugin role of *lyr*, or None.  Layers in projects saved by Ham
    Logger carry the old tag; they are re-tagged with the GridSpot one."""
    role = lyr.customProperty(ROLE_PROPERTY)
    if role:
        return role
    role = lyr.customProperty(OLD_ROLE_PROPERTY)
    if role:
        lyr.setCustomProperty(ROLE_PROPERTY, role)
        return role
    return None


def _register_layer(layer, role):
    """Tag *layer* with its plugin role and add it to the project."""
    layer.setCustomProperty(ROLE_PROPERTY, role)
    QgsProject.instance().addMapLayer(layer)
    return layer


QSO_KEY_FIELDS = ["callsign", "utc_datetime", "band", "mode"]


def _qso_key(callsign, utc_datetime, band, mode):
    """Identity of a QSO for duplicate detection on ADIF import."""
    return (
        _text(callsign).upper(),
        _text(utc_datetime)[:16],   # minute precision (TIME_ON may lack seconds)
        _text(band).lower(),
        _text(mode).upper(),
    )


def _paths_fields():
    """Attribute schema of the QSO Paths layer."""
    fields = QgsFields()
    for name, typ in (("callsign", QVariant.String), ("band", QVariant.String),
                      ("mode", QVariant.String), ("distance_km", QVariant.Double)):
        fields.append(QgsField(name, typ))
    return fields


def _path_feature(da, fields, home_pt, target_pt, callsign, band, mode):
    """One great-circle QSO path feature (or None).

    Shared by the background tasks and the synchronous fallback so both give
    identical results: 250 km vertex spacing, split at the antimeridian.
    """
    parts = da.geodesicLine(home_pt, target_pt, 250_000, True)
    if not parts:
        return None
    feat = QgsFeature(fields)
    feat.setGeometry(QgsGeometry.fromMultiPolylineXY(parts))
    feat.setAttributes([
        callsign, band, mode,
        round(da.measureLine(home_pt, target_pt) / 1000.0, 1),
    ])
    return feat


def _adif_record_values(rec):
    """Map one parsed ADIF record to QSO log values.

    Returns (values, (lat, lon)) or None when the callsign or grid is missing.
    """
    call = rec.get("CALL", "").upper()
    grid = rec.get("GRIDSQUARE", "").upper()
    coords = maidenhead_to_latlon(grid)
    if not call or coords is None:
        return None

    qso_date = rec.get("QSO_DATE", "")
    time_on = rec.get("TIME_ON", "000000").ljust(6, "0")
    if len(qso_date) == 8:
        utc_dt = (
            f"{qso_date[:4]}-{qso_date[4:6]}-{qso_date[6:8]}"
            f"T{time_on[:2]}:{time_on[2:4]}:{time_on[4:6]}Z"
        )
    else:
        utc_dt = ""

    # Convert MHz → kHz if FREQ field present
    freq_khz = ""
    freq_mhz = rec.get("FREQ", "")
    if freq_mhz:
        try:
            freq_khz = str(round(float(freq_mhz) * 1000.0, 1))
        except ValueError:
            freq_khz = freq_mhz

    # ADIF band values are case-insensitive ("20M"); normalise to the
    # lowercase labels used by the symbology, or derive from FREQ.
    band = rec.get("BAND", "").strip().lower()
    if not band and freq_khz:
        band = freq_khz_to_band(freq_khz)

    return {
        "callsign":     call,
        "utc_datetime": utc_dt,
        "freq_khz":     freq_khz,
        "band":         band,
        "mode":         rec.get("MODE", "").upper(),
        "rst_sent":     rec.get("RST_SENT", ""),
        "rst_rcvd":     rec.get("RST_RCVD", ""),
        "grid":         grid,
        "comment":      rec.get("COMMENT", ""),
        # contest exchange: the free-text form wins over the serial number
        "exch_sent":    rec.get("STX_STRING", "") or rec.get("STX", ""),
        "exch_rcvd":    rec.get("SRX_STRING", "") or rec.get("SRX", ""),
        **({QSO_TX_FIELD: adif_tx(rec)} if adif_tx(rec) is not None else {}),
    }, coords


# Python QgsTask objects must stay referenced until finished() has run, or
# the wrapper can be garbage-collected while the task manager still owns it.
_ACTIVE_TASKS = set()


class AdifImportTask(QgsTask):
    """Background ADIF import (and the great-circle paths it needs), or —
    with rebuild_only=True — a background rebuild of every QSO path
    (Save & Rebuild); see PathRebuildTask.

    Runs in a QgsTaskManager worker thread.  It never touches a
    QgsVectorLayer: it parses the ADIF, reads the existing QSO keys and
    writes the new QSOs through its own GDAL/OGR connection to the
    GeoPackage (one transaction, rolled back on failure or Cancel), then
    computes the path geometries.  finished() runs on the main thread and
    hands the results to *callback*, which reloads the QSO layer and adds
    the prepared path features to the memory layer.
    """

    CHECK_EVERY = 500   # records between cancel checks / progress updates

    def __init__(self, data, gpkg_path, layer_name, home_pt, full_rebuild,
                 distance_area, callback, rebuild_only=False):
        super().__init__("GridSpot: rebuilding great-circle paths" if rebuild_only
                         else "GridSpot: importing ADIF log", QgsTask.CanCancel)
        self.kind = "rebuild" if rebuild_only else "import"
        self.busy_what = "A path rebuild" if rebuild_only else "An ADIF import"
        self.data = data
        self.gpkg_path = gpkg_path
        self.layer_name = layer_name
        self.home_pt = home_pt              # QgsPointXY or None
        self.full_rebuild = full_rebuild    # paths layer missing: draw them all
        self.da = QgsDistanceArea(distance_area)   # private copy for this thread
        self.path_fields = _paths_fields()
        self.callback = callback            # set to None to detach (cleanup)
        # results
        self.phase = "Reading ADIF"
        self.imported = self.duplicates = self.skipped = 0
        self.path_feats = None              # list of QgsFeature, or None
        self.error = None
        self.write_failed = False
        self.cancelled = False              # cancelled before commit: nothing saved
        self.paths_cancelled = False        # QSOs saved, path drawing cancelled
        self.started = False                # run() reached (False if cancelled while queued)

    # -- worker thread ------------------------------------------------------
    def run(self):
        self.started = True
        try:
            return self._run()
        except Exception as exc:   # report, never raise out of a worker thread
            self.error = str(exc) or exc.__class__.__name__
            return False

    @staticmethod
    def _read_targets(lyr, names):
        """(lon, lat, callsign, band, mode) for every QSO with a geometry."""
        lyr.SetIgnoredFields([n for n in names if n not in ("callsign", "band", "mode")])
        lyr.ResetReading()
        targets = []
        for f in lyr:
            g = f.GetGeometryRef()
            if g is None or g.IsEmpty():
                continue
            targets.append((g.GetX(), g.GetY(), f.GetField("callsign"),
                            f.GetField("band"), f.GetField("mode")))
        lyr.SetIgnoredFields([])
        return targets

    def _run_rebuild(self):
        """Save & Rebuild: read every QSO (read-only connection), draw all paths."""
        from osgeo import gdal, ogr
        self.phase = "Reading QSO log"
        with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True):
            ds = gdal.OpenEx(self.gpkg_path, gdal.OF_VECTOR)
            try:
                lyr = ds.GetLayerByName(self.layer_name)
                if lyr is None:
                    raise RuntimeError(f"layer {self.layer_name} not found")
                defn = lyr.GetLayerDefn()
                names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]
                targets = self._read_targets(lyr, names)
            finally:
                ds = None
        self.setProgress(10)
        self.phase = "Drawing great-circle paths"
        self.path_feats = self._make_paths(targets, 10)
        if self.path_feats is None:
            self.cancelled = True       # nothing applied: old paths stay as they were
            return False
        self.setProgress(100)
        return True

    def _run(self):
        if self.kind == "rebuild":
            return self._run_rebuild()
        from osgeo import gdal, ogr

        self.phase = "Parsing ADIF"
        records = parse_adif(self.data)
        self.data = None
        self.setProgress(10)
        if self.isCanceled():
            self.cancelled = True
            return False

        with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True):
            ds = gdal.OpenEx(self.gpkg_path, gdal.OF_VECTOR | gdal.OF_UPDATE)
            try:
                lyr = ds.GetLayerByName(self.layer_name)
                if lyr is None:
                    raise RuntimeError(f"layer {self.layer_name} not found")
                defn = lyr.GetLayerDefn()
                names = [defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())]

                # Existing QSO identities, so re-importing a file does not duplicate it
                self.phase = "Checking for duplicates"
                lyr.SetIgnoredFields([n for n in names if n not in QSO_KEY_FIELDS]
                                     + ["OGR_GEOMETRY"])
                lyr.ResetReading()
                seen = {_qso_key(*(f.GetField(n) for n in QSO_KEY_FIELDS)) for f in lyr}
                lyr.SetIgnoredFields([])
                self.setProgress(20)

                new = []      # (values, (lat, lon))
                total = max(1, len(records))
                for i, rec in enumerate(records):
                    if i % self.CHECK_EVERY == 0:
                        if self.isCanceled():
                            self.cancelled = True
                            return False
                        self.setProgress(20 + 20 * i / total)
                    mapped = _adif_record_values(rec)
                    if mapped is None:
                        self.skipped += 1
                        continue
                    values, coords = mapped
                    key = _qso_key(values["callsign"], values["utc_datetime"],
                                   values["band"], values["mode"])
                    if values["utc_datetime"] and key in seen:
                        self.duplicates += 1
                        continue
                    seen.add(key)
                    new.append((values, coords))
                self.setProgress(40)

                if new:
                    # Single transaction: all new QSOs are saved, or none are.
                    self.phase = "Saving QSOs"
                    ds.StartTransaction()
                    try:
                        for i, (values, (lat, lon)) in enumerate(new):
                            if i % self.CHECK_EVERY == 0:
                                if self.isCanceled():
                                    raise _Cancelled()
                                self.setProgress(40 + 30 * i / len(new))
                            f = ogr.Feature(defn)
                            for name, value in values.items():
                                if name in names:
                                    f.SetField(name, value)
                            g = ogr.Geometry(ogr.wkbPoint)
                            g.AddPoint_2D(lon, lat)
                            f.SetGeometry(g)
                            lyr.CreateFeature(f)
                        ds.CommitTransaction()
                    except _Cancelled:
                        ds.RollbackTransaction()
                        self.cancelled = True
                        return False
                    except Exception as exc:
                        # A failed rollback must not hide the original write
                        # error, so it is logged and the write still fails.
                        # OGR exceptions are on here, so failures are RuntimeError.
                        try:
                            ds.RollbackTransaction()
                        except RuntimeError as rb_exc:
                            QgsMessageLog.logMessage(
                                f"ADIF import: rollback after a failed write also "
                                f"failed: {rb_exc}", "GridSpot", Qgis.Warning)
                        self.write_failed = True
                        self.error = str(exc) or "write failed"
                        return False
                    self.imported = len(new)
                self.setProgress(70)

                if new and self.home_pt is not None:
                    self.phase = "Drawing great-circle paths"
                    if self.full_rebuild:
                        targets = self._read_targets(lyr, names)
                    else:
                        targets = [(lon, lat, v["callsign"], v["band"], v["mode"])
                                   for v, (lat, lon) in new]
                    self.path_feats = self._make_paths(targets, 70)
                    if self.path_feats is None:
                        self.paths_cancelled = True
            finally:
                ds = None   # close our connection (matters on Windows)
        self.setProgress(100)
        return True

    def _make_paths(self, targets, start_pct):
        """Path features for *targets*, or None if cancelled part-way."""
        feats = []
        total = max(1, len(targets))
        span = 100 - start_pct
        for i, (lon, lat, call, band, mode) in enumerate(targets):
            if i % self.CHECK_EVERY == 0:
                if self.isCanceled():
                    return None
                self.setProgress(start_pct + span * i / total)
            feat = _path_feature(self.da, self.path_fields, self.home_pt,
                                 QgsPointXY(lon, lat), call, band, mode)
            if feat is not None:
                feats.append(feat)
        return feats

    # -- main thread ----------------------------------------------------------
    def finished(self, result):
        if not self.started:
            self.cancelled = True           # cancelled before it ever ran
        try:
            if self.callback is not None:
                self.callback(self)
        finally:
            self.callback = None
            _ACTIVE_TASKS.discard(self)


def PathRebuildTask(gpkg_path, layer_name, home_pt, distance_area, callback):
    """Background Save & Rebuild: same task class and path code as the import."""
    return AdifImportTask(None, gpkg_path, layer_name, home_pt, True,
                          distance_area, callback, rebuild_only=True)


class _Cancelled(Exception):
    pass


PICK_TOLERANCE_PX = 10   # how close (screen pixels) a click must be to a spot


class SpotPickTool(QgsMapTool):
    """Map tool: a left click hands the clicked screen position to *callback*,
    which finds the nearest plotted spot (or QSO) and selects it.  A right
    click or Esc calls *cancel_callback* (stop picking)."""

    def __init__(self, canvas, callback, cancel_callback=None):
        super().__init__(canvas)
        self._callback = callback
        self._cancel_callback = cancel_callback
        self.setCursor(Qt.CrossCursor)

    def canvasReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._callback(event.pos())
        elif event.button() == Qt.RightButton and self._cancel_callback:
            self._cancel_callback()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key_Escape and self._cancel_callback:
            event.accept()
            self._cancel_callback()
        else:
            event.ignore()


# ---------------------------------------------------------------------------
# Log tab: QSO table model (one model over plain tuples, no widget per row)
# ---------------------------------------------------------------------------

# (header, QsoRecord field / sort key)
LOG_COLUMNS = [
    ("UTC", "utc"), ("Callsign", "call"), ("Band", "band"), ("Mode", "mode"),
    ("Freq (kHz)", "freq"), ("Sent", "rst_sent"), ("Rcvd", "rst_rcvd"),
    ("Grid", "grid"), ("Exch sent", "exch_sent"), ("Exch rcvd", "exch_rcvd"),
    ("Tx", "tx"), ("Comment", "comment"),
]
LOG_TX_COL = [f for _h, f in LOG_COLUMNS].index("tx")
DUPE_ROW_COLOUR = QColor("#FFCDD2")
SPOT_WORKED_TEXT = {lu.SPOT_NEW: "New", lu.SPOT_NEW_BAND: "New band",
                    lu.SPOT_WORKED: "Worked"}
SPOT_WORKED_COLOUR = {lu.SPOT_NEW: QColor("#C8E6C9"), lu.SPOT_NEW_BAND: QColor("#FFE0B2"),
                      lu.SPOT_WORKED: None}


def read_qso_records(gpkg_path, layer_name="qso_log"):
    """Every QSO in the GeoPackage as lu.QsoRecord tuples (read-only OGR
    connection: fast on large logs and never adds a layer to the project).
    Returns [] if the file does not exist yet."""
    if not gpkg_path or not os.path.exists(gpkg_path):
        return []
    from osgeo import gdal, ogr
    names = ("callsign", "utc_datetime", "band", "mode", "freq_khz",
             "rst_sent", "rst_rcvd", "grid", "comment", "exch_sent", "exch_rcvd",
             QSO_TX_FIELD)
    out = []
    with gdal.ExceptionMgr(useExceptions=True), ogr.ExceptionMgr(useExceptions=True):
        ds = gdal.OpenEx(gpkg_path, gdal.OF_VECTOR)
        try:
            lyr = ds.GetLayerByName(layer_name)
            if lyr is None:
                return []
            defn = lyr.GetLayerDefn()
            have = {defn.GetFieldDefn(i).GetName() for i in range(defn.GetFieldCount())}
            idx = [defn.GetFieldIndex(n) if n in have else -1 for n in names]
            lyr.ResetReading()
            for f in lyr:
                v = [(f.GetFieldAsString(i) if i >= 0 and f.IsFieldSetAndNotNull(i) else "")
                     for i in idx]
                g = f.GetGeometryRef()
                lon = lat = None
                if g is not None and not g.IsEmpty():
                    lon, lat = g.GetX(), g.GetY()
                out.append(lu.QsoRecord(f.GetFID(), v[1], lu.normalise_call(v[0]),
                                        v[2], v[3], v[4], v[5], v[6], v[7], v[8],
                                        lon, lat, v[9], v[10], lu.tx_text(v[11])))
        finally:
            ds = None
    return out


class QsoTableModel(QAbstractTableModel):
    """Read-only table of QSOs.  Sorting and filtering are done on Python
    lists of row indices (log_utils), so a 50,000-QSO log filters in
    milliseconds; the view only asks for the rows it shows."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.records = []
        self._order = []           # all row indices in the current sort order
        self.visible = []          # filtered subset of _order
        self.sort_column, self.sort_order = 0, Qt.DescendingOrder
        self.filters = ("", "", "", None)   # text, band, mode, only-fids
        self.dupes = set()          # fids shaded as contest dupes
        self.contest_end = None     # contest mode end (UTC ISO) for tooltips

    # -- data ------------------------------------------------------------
    def set_records(self, records, dupes=()):
        self.beginResetModel()
        self.records = list(records)
        self.dupes = set(dupes)
        self._resort()
        self._refilter()
        self.endResetModel()

    def set_dupes(self, dupes):
        self.dupes = set(dupes)
        if self.filters[3] is not None:
            self.set_filter(*self.filters[:3], only=self.dupes)
        elif self.visible:
            self.dataChanged.emit(self.index(0, 0),
                                  self.index(len(self.visible) - 1, len(LOG_COLUMNS) - 1))

    def set_filter(self, text="", band="", mode="", only=None):
        self.beginResetModel()
        self.filters = (text, band, mode, only)
        self._refilter()
        self.endResetModel()

    def record_at(self, row):
        if 0 <= row < len(self.visible):
            return self.records[self.visible[row]]
        return None

    def row_of_fid(self, fid):
        for row, i in enumerate(self.visible):
            if self.records[i].fid == fid:
                return row
        return -1

    def _resort(self):
        field = LOG_COLUMNS[self.sort_column][1]
        self._order = lu.sort_rows(self.records, field,
                                   descending=self.sort_order == Qt.DescendingOrder)

    def _refilter(self):
        text, band, mode, only = self.filters
        self.visible = lu.filter_rows(self.records, self._order, text, band, mode, only)

    # -- Qt model API ------------------------------------------------------
    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.visible)

    def columnCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(LOG_COLUMNS)

    def headerData(self, section, orientation, role=Qt.DisplayRole):
        if orientation == Qt.Horizontal and role == Qt.DisplayRole:
            return LOG_COLUMNS[section][0]
        return None

    def data(self, index, role=Qt.DisplayRole):
        if not index.isValid():
            return None
        rec = self.records[self.visible[index.row()]]
        if role == Qt.DisplayRole:
            field = LOG_COLUMNS[index.column()][1]
            value = getattr(rec, field)
            return lu.format_utc(value) if field == "utc" else value
        if role == Qt.BackgroundRole and rec.fid in self.dupes:
            return DUPE_ROW_COLOUR
        if role == Qt.ToolTipRole and rec.fid in self.dupes:
            return "Contest dupe under the current rule"
        if (role == Qt.ToolTipRole and self.contest_end
                and rec.utc and not lu.in_period(rec.utc, None, self.contest_end)):
            return "After the contest end: not checked for contest dupes"
        return None

    def sort(self, column, order=Qt.AscendingOrder):
        self.layoutAboutToBeChanged.emit()
        self.sort_column, self.sort_order = column, order
        self._resort()
        self._refilter()
        self.layoutChanged.emit()


# ===========================================================================
# Main dock widget
# ===========================================================================

class GridSpotDockWidget(QDockWidget):

    def __init__(self, iface, parent=None):
        super().__init__("GridSpot", parent)
        self.iface = iface
        self.settings = QgsSettings()
        # Ham Logger -> GridSpot: copy old settings / log before anything reads them
        self.migration_result = self._migrate_from_ham_logger()

        # Managed vector layers
        self.qso_layer       = None   # persistent GeoPackage
        self.paths_layer     = None   # great-circle paths (memory)
        self.spots_layer     = None   # live spots (memory)
        self.rings_layer     = None   # distance rings (memory)
        self.highlight_layer = None   # single selected-spot beam (memory)
        self.night_layer     = None   # night hemisphere polygon (memory)
        self.sun_layer       = None   # subsolar point (memory)

        # Async network request guard + watchdog for hung requests
        self._replies = {}          # feed -> in-flight QNetworkReply
        self._timed_out = set()     # feeds aborted by the watchdog
        self._feed_errors = {}      # feed -> error text from the last fetch
        self.reply_timer = QTimer(self)
        self.reply_timer.setSingleShot(True)
        self.reply_timer.setInterval(SPOTS_TIMEOUT_MS)
        self.reply_timer.timeout.connect(self._on_spots_timeout)

        # Last successfully parsed spots per feed (lets a Home QTH or source
        # change redraw locally instead of re-downloading; a failed feed
        # keeps its previous spots)
        self._feed_spots = {}
        self._spothole_last = (0.0, ())   # (monotonic time, providers) of last request
        self._enabled_sources = ss.parse_source_keys(
            self.settings.value(SETTINGS_SOURCES_KEY, None)
        )

        # CRS to restore after AEQD toggle
        self._previous_crs = None

        # "Pick spot on map" tool and the map tool it replaced
        self.pick_tool = None
        self._prev_map_tool = None
        self._pick_source = None   # "quicklog" / "spots": which button started it

        # Distance/bearing engine
        self.distance_area = QgsDistanceArea()
        self.distance_area.setSourceCrs(
            QgsCoordinateReferenceSystem("EPSG:4326"),
            QgsProject.instance().transformContext(),
        )
        self.distance_area.setEllipsoid("WGS84")

        # Timer: live spot auto-refresh (60 s).  Ticks are skipped while the
        # panel is hidden or QGIS is minimised (see _on_refresh_tick).
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(60_000)
        self.refresh_timer.timeout.connect(self._on_refresh_tick)
        self._panel_hidden = False        # closed or tabbed behind another dock
        self._app_minimised = False       # QGIS main window minimised
        self._spots_fetched_at = None     # monotonic time of the last spot request
        self._spots_status_base = "No spots loaded."

        # Background ADIF import (AdifImportTask) and its progress poller
        self._import_task = None
        self.import_poll_timer = QTimer(self)
        self.import_poll_timer.setInterval(200)
        self.import_poll_timer.timeout.connect(self._update_import_progress)

        # Timer: grey-line update (60 s)
        self.sun_timer = QTimer(self)
        self.sun_timer.setInterval(60_000)
        self.sun_timer.timeout.connect(self._on_sun_timer)

        # Log tab / worked-before / contest dupes.  The log is read lazily
        # (first look-up) and re-read when it changes (_mark_log_changed).
        self._log_index = None            # lu.LogIndex, None = needs reading
        self._log_layer_hooked = None     # QSO layer whose edit signals we follow
        self.worked_timer = QTimer(self)
        self.worked_timer.setSingleShot(True)
        self.worked_timer.setInterval(WORKED_DEBOUNCE_MS)
        self.worked_timer.timeout.connect(self.update_worked_indicator)
        self.log_search_timer = QTimer(self)
        self.log_search_timer.setSingleShot(True)
        self.log_search_timer.setInterval(LOG_SEARCH_DEBOUNCE_MS)
        self.log_search_timer.timeout.connect(self.apply_log_filter)
        self.log_reload_timer = QTimer(self)    # edits made in the attribute table
        self.log_reload_timer.setSingleShot(True)
        self.log_reload_timer.setInterval(300)
        self.log_reload_timer.timeout.connect(self.refresh_log)

        self._build_ui()

        # New / opened project: our layer references and toggle states are stale
        QgsProject.instance().cleared.connect(self._on_project_cleared)
        # Basemap removed by hand in the Layers panel -> switch toggle off
        QgsProject.instance().layersRemoved.connect(self._on_layers_removed)
        # AEQD on/off or re-centred: the night polygon depends on the CRS
        QgsProject.instance().crsChanged.connect(self._on_project_crs_changed)

        # Pause spot refreshing while the panel cannot be seen
        self.visibilityChanged.connect(self._on_panel_visibility_changed)
        self._main_window = None
        try:
            mw = iface.mainWindow()
        except Exception:
            mw = None
        if isinstance(mw, QWidget):
            self._main_window = mw
            mw.installEventFilter(self)
            self._app_minimised = bool(mw.windowState() & Qt.WindowMinimized)

    # -----------------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------------

    def _migrate_from_ham_logger(self):
        """First start after the rename: copy the Ham Logger settings and QSO
        log to the GridSpot names (see migration.py; the old data is never
        moved, changed or deleted).  Returns a dict for tests/diagnostics."""
        result = {"settings": 0, "gpkg": None, "error": None}
        try:
            result["settings"] = migrate_settings(self.settings)
        except Exception as exc:   # settings are not worth stopping the dock for
            result["error"] = f"settings: {exc}"
        folder = QgsApplication.qgisSettingsDirPath()
        try:
            result["gpkg"] = migrate_gpkg(folder)
        except Exception as exc:
            result["error"] = f"log: {exc}"
            self._push_message(
                f"Could not copy your Ham Logger log ({OLD_GPKG}) to {NEW_GPKG}: "
                f"{exc}. The old file has not been changed; keep Ham Logger "
                "installed until this is sorted out.", Qgis.Warning, 0)
            return result
        if result["gpkg"]:
            self._push_message(
                f"Your Ham Logger log was copied to {NEW_GPKG} (the old "
                f"{OLD_GPKG} is untouched). Check your QSOs are in the Log tab, "
                "then uninstall Ham Logger.", Qgis.Info, 0)
        return result

    def _push_message(self, text, level, duration=10):
        """Show text on the QGIS message bar; never raises.

        If the bar is unavailable (e.g. no iface during shutdown or in
        tests), the text goes to the GridSpot message log instead.
        """
        try:
            self.iface.messageBar().pushMessage("GridSpot", text, level, duration)
            return
        except Exception as exc:  # any failure here must not reach the user
            reason = f"{type(exc).__name__}: {exc}"
        self._log_message(text, level)
        self._log_message(f"(shown here because the message bar was "
                          f"unavailable: {reason})", Qgis.Info)

    @staticmethod
    def _log_message(text, level):
        """Write to the GridSpot tab of the QGIS message log; never raises."""
        try:
            QgsMessageLog.logMessage(str(text), "GridSpot", level)
        except Exception:  # last resort: nowhere left to report it
            return

    def _build_ui(self):
        container = QWidget()
        root_layout = QVBoxLayout(container)
        root_layout.setContentsMargins(4, 4, 4, 4)

        self.tabs = QTabWidget()
        root_layout.addWidget(self.tabs)

        # ── Tab 1: Quick Log ────────────────────────────────────────────────
        log_tab = QWidget()
        log_layout = QVBoxLayout(log_tab)
        log_layout.setContentsMargins(4, 4, 4, 4)

        form = QFormLayout()
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        # Home QTH
        # No default: every heading, path, ring and the AEQD centre depend on
        # it, so a guessed location would give silently wrong answers.
        saved_qth = self.settings.value(SETTINGS_QTH_KEY, "", type=str)
        qth_row = QHBoxLayout()
        self.home_qth_edit = QLineEdit(saved_qth)
        self.home_qth_edit.setPlaceholderText("Your grid (IO91wm) or lat, lon")
        self.home_qth_edit.setToolTip(
            "Where you are operating from. Maidenhead locator (4 or 6 chars) "
            "or decimal degrees 'lat, lon' (e.g. 51.5074, -0.1278)."
        )
        self.home_qth_edit.textChanged.connect(self._on_home_qth_text_changed)
        self.home_qth_edit.returnPressed.connect(self.save_home_qth)
        self.save_qth_btn = QPushButton("Save && Rebuild")
        self.save_qth_btn.setToolTip("Save Home QTH and rebuild great-circle paths")
        self.save_qth_btn.clicked.connect(self.save_home_qth)
        qth_row.addWidget(self.home_qth_edit, 1)
        qth_row.addWidget(self.save_qth_btn)

        self.home_qth_info = QLabel()
        self.home_qth_info.setWordWrap(True)

        # Contact fields
        self.callsign_edit = QLineEdit()
        self.callsign_edit.setPlaceholderText("e.g. G0ABC")
        self.callsign_edit.textChanged.connect(lambda _t: self.worked_timer.start())

        # Worked-before indicator and contest DUPE warning (under the callsign)
        self.worked_label = QLabel("")
        self.worked_label.setWordWrap(True)
        self.worked_label.setToolTip(
            "Earlier QSOs with this station (portable /P, /M and prefixes such as "
            "F/ count as the same call)."
        )
        self.dupe_label = QLabel("")
        self.dupe_label.setWordWrap(True)
        self.dupe_label.setStyleSheet(
            "color: white; background: #C62828; font-weight: bold; padding: 2px;")
        self.dupe_label.setVisible(False)

        self.freq_edit = QLineEdit()
        self.freq_edit.setPlaceholderText("e.g. 14074")
        self.freq_edit.textChanged.connect(self._on_freq_changed)

        self.band_combo = QComboBox()
        self.band_combo.addItems(BANDS)
        self.band_combo.setCurrentText("20m")

        self.mode_combo = QComboBox()
        self.mode_combo.addItems(MODES)
        self.mode_combo.setCurrentText("FT8")

        self.rst_sent_edit = QLineEdit("59")
        self.rst_rcvd_edit = QLineEdit("59")

        self.grid_edit = QLineEdit()
        self.grid_edit.setPlaceholderText("e.g. IO93sf")
        self.grid_edit.textChanged.connect(self._update_beam_readout)

        self.beam_label = QLabel("Beam: —")
        self.beam_label.setWordWrap(True)
        # use the full field width (a word-wrapped label otherwise settles on
        # a narrow column and breaks "SP … | LP … | km" over two lines)
        self.beam_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        # Pick spot without leaving Quick Log (same map tool as Live Spots)
        self.ql_pick_btn = QPushButton("Pick spot")
        self.ql_pick_btn.setCheckable(True)
        self.ql_pick_btn.setToolTip(
            "Click a spot or logged QSO on the map to see its beam heading here "
            "without leaving Quick Log. Only empty fields are filled in. "
            "Esc or right-click cancels."
        )
        self.ql_pick_btn.toggled.connect(
            lambda on: self.toggle_pick_tool(on, source="quicklog"))
        self.ql_pick_label = QLabel("")
        self.ql_pick_label.setWordWrap(True)
        self.ql_pick_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.ql_pick_label.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self.comment_edit = QLineEdit()

        # Contest exchange (shown while Contest mode is on)
        self.exch_sent_edit = QLineEdit()
        self.exch_sent_edit.setPlaceholderText(EXCH_SENT_PLACEHOLDER)
        self.exch_sent_edit.setToolTip("Exchange you send (serial number, locator, "
                                       "zone…), saved with the QSO for Cabrillo export")
        self.exch_auto_check = QCheckBox("Auto serial")
        self.exch_auto_check.setToolTip(
            "Fill in the next serial number (001, 002, …) counted from the QSOs "
            "since the contest start")
        self.exch_auto_check.setChecked(
            self.settings.value(SETTINGS_CONTEST_SERIAL_KEY, True, type=bool))
        self.exch_rcvd_edit = QLineEdit()
        self.exch_rcvd_edit.setPlaceholderText(EXCH_RCVD_PLACEHOLDER)
        self.exch_rcvd_edit.setToolTip("Exchange the other station sent you")
        exch_sent_row = QWidget()
        es_lay = QHBoxLayout(exch_sent_row)
        es_lay.setContentsMargins(0, 0, 0, 0)
        es_lay.addWidget(self.exch_sent_edit, 1)
        es_lay.addWidget(self.exch_auto_check)
        self.exch_sent_label = QLabel("Exch Sent:")
        self.exch_rcvd_label = QLabel("Exch Rcvd:")
        self._exch_widgets = (self.exch_sent_label, exch_sent_row,
                              self.exch_rcvd_label, self.exch_rcvd_edit)
        # Transmitter number (v0.3.3): contest mode with an M/S or M/2 entry
        self.tx_spin = QSpinBox()
        self.tx_spin.setRange(0, 1)
        self.tx_spin.setValue(min(1, max(0, self.settings.value(
            SETTINGS_CONTEST_TX_KEY, 0, type=int))))
        self.tx_spin.setToolTip(
            "Transmitter number (0 or 1) saved with each QSO for a multi-single or "
            "multi-two entry: the run or mult station (M/S), or the first or second "
            "transmitter (M/2). Written at the end of each Cabrillo QSO line. "
            "Kept for the next QSO.")
        self.tx_label = QLabel("Tx:")
        self._tx_widgets = (self.tx_label, self.tx_spin)

        form.addRow("Home QTH:", qth_row)
        form.addRow("", self.home_qth_info)
        form.addRow("Callsign:", self.callsign_edit)
        form.addRow("", self.worked_label)
        form.addRow("", self.dupe_label)
        form.addRow("Freq (kHz):", self.freq_edit)
        form.addRow("Band:", self.band_combo)
        form.addRow("Mode:", self.mode_combo)
        form.addRow("RST Sent:", self.rst_sent_edit)
        form.addRow("RST Rcvd:", self.rst_rcvd_edit)
        form.addRow(self.exch_sent_label, exch_sent_row)
        form.addRow(self.exch_rcvd_label, self.exch_rcvd_edit)
        form.addRow(self.tx_label, self.tx_spin)
        form.addRow("Grid:", self.grid_edit)
        form.addRow("Beam:", self.beam_label)
        form.addRow(self.ql_pick_btn, self.ql_pick_label)   # button in the label column
        form.addRow("Comment:", self.comment_edit)

        # Action buttons
        self.log_btn = QPushButton("▶  Log QSO")
        self.log_btn.setDefault(True)
        self.log_btn.clicked.connect(self.log_qso)

        adif_row = QHBoxLayout()
        self.import_adif_btn = QPushButton("Import ADIF…")
        self.import_adif_btn.clicked.connect(self.import_adif)
        self.export_adif_btn = QPushButton("Export ADIF…")
        self.export_adif_btn.clicked.connect(self.export_adif)
        adif_row.addWidget(self.import_adif_btn)
        adif_row.addWidget(self.export_adif_btn)

        # Background import progress (hidden while idle)
        self.import_progress = QProgressBar()
        self.import_progress.setRange(0, 100)
        self.import_progress.setFormat("Importing ADIF… %p%")
        self.import_cancel_btn = QPushButton("Cancel import")
        self.import_cancel_btn.setToolTip("Stop the ADIF import — nothing is saved "
                                          "unless the QSOs were already written")
        self.import_cancel_btn.clicked.connect(self.cancel_import)
        self.import_row = QWidget()
        progress_row = QHBoxLayout(self.import_row)
        progress_row.setContentsMargins(0, 0, 0, 0)
        progress_row.addWidget(self.import_progress, 1)
        progress_row.addWidget(self.import_cancel_btn)
        self.import_row.setVisible(False)

        # Map overlay toggles
        self.aeqd_btn = QPushButton("AEQD Projection")
        self.aeqd_btn.setCheckable(True)
        self.aeqd_btn.setToolTip(
            "Toggle Azimuthal Equidistant projection centred on Home QTH"
        )
        self.aeqd_btn.toggled.connect(self.toggle_aeqd_projection)

        self.rings_btn = QPushButton("Distance Rings")
        self.rings_btn.setCheckable(True)
        self.rings_btn.setToolTip("Toggle geodesic distance rings from Home QTH")
        self.rings_btn.toggled.connect(self.toggle_distance_rings)

        self.greyline_btn = QPushButton("Grey Line")
        self.greyline_btn.setCheckable(True)
        self.greyline_btn.setToolTip("Toggle live solar grey-line / night-side overlay")
        self.greyline_btn.toggled.connect(self.toggle_greyline)

        map_row = QHBoxLayout()
        map_row.addWidget(self.aeqd_btn)
        map_row.addWidget(self.rings_btn)
        map_row.addWidget(self.greyline_btn)

        # Background map: always something under the overlays if wanted
        self.basemap_btn = QPushButton("Basemap")
        self.basemap_btn.setCheckable(True)
        self.basemap_btn.setToolTip(
            "Show/hide a background map under the GridSpot layers"
        )
        self.basemap_combo = QComboBox()
        self.basemap_combo.addItems(BASEMAPS)
        saved_basemap = self.settings.value(SETTINGS_BASEMAP_KEY, BASEMAP_OSM, type=str)
        if saved_basemap in BASEMAPS:
            self.basemap_combo.setCurrentText(saved_basemap)
        self.basemap_combo.setToolTip(
            "OpenStreetMap needs internet; the QGIS world map works offline."
        )
        if _find_role_layer("basemap") is not None:   # e.g. plugin reload
            self.basemap_btn.setChecked(True)
        self.basemap_btn.toggled.connect(self.toggle_basemap)
        self.basemap_combo.currentTextChanged.connect(self._on_basemap_choice)
        basemap_row = QHBoxLayout()
        basemap_row.addWidget(self.basemap_btn)
        basemap_row.addWidget(self.basemap_combo, 1)

        self.log_status = QLabel("Ready.")
        self.log_status.setWordWrap(True)

        log_layout.addLayout(form)
        log_layout.addWidget(self.log_btn)
        log_layout.addLayout(adif_row)
        log_layout.addWidget(self.import_row)
        log_layout.addLayout(map_row)
        log_layout.addLayout(basemap_row)
        log_layout.addWidget(self.log_status)
        log_layout.addStretch()

        # ── Tab 2: Live Spots ───────────────────────────────────────────────
        spots_tab = QWidget()
        spots_layout = QVBoxLayout(spots_tab)
        spots_layout.setContentsMargins(4, 4, 4, 4)

        btn_row = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh Now")
        self.refresh_btn.clicked.connect(lambda: self.fetch_spots())
        self.auto_btn = QPushButton("Start Auto (60s)")
        self.auto_btn.setCheckable(True)
        self.auto_btn.toggled.connect(self.toggle_auto_refresh)
        self.pick_btn = QPushButton("Pick spot on map")
        self.pick_btn.setCheckable(True)
        self.pick_btn.setToolTip(
            "Click a spot on the map to show its beam heading, as a double-click "
            "in the table does. Clicking one of your logged QSOs shows its heading too."
        )
        self.pick_btn.toggled.connect(
            lambda on: self.toggle_pick_tool(on, source="spots"))
        btn_row.addWidget(self.refresh_btn)
        btn_row.addWidget(self.auto_btn)
        btn_row.addWidget(self.pick_btn)

        # Spot sources: one checkbox each, remembered in settings
        src_grid = QGridLayout()
        src_grid.setContentsMargins(0, 0, 0, 0)
        self.source_checks = {}
        for i, src in enumerate(ss.SOURCES):
            cb = QCheckBox(src.label)
            cb.setToolTip(src.tooltip)
            cb.setChecked(src.key in self._enabled_sources)
            cb.toggled.connect(self._on_source_toggled)
            self.source_checks[src.key] = cb
            src_grid.addWidget(cb, i // 3, i % 3)

        self.spots_status = QLabel("No spots loaded.")
        self.spots_status.setWordWrap(True)

        # Callsign | Freq | Mode | Grid | SP° | LP° | Dist (km) | Source | Ref
        self.spots_table = QTableWidget(0, len(SPOT_COLUMNS))
        self.spots_table.setHorizontalHeaderLabels(SPOT_COLUMNS)
        header = self.spots_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Interactive)
        header.setStretchLastSection(True)
        self.spots_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.spots_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.spots_table.cellDoubleClicked.connect(self.on_spot_double_clicked)
        self.spots_table.itemSelectionChanged.connect(self.on_spot_selection_changed)

        spots_layout.addLayout(btn_row)
        spots_layout.addLayout(src_grid)
        spots_layout.addWidget(self.spots_status)
        spots_layout.addWidget(self.spots_table)

        self.tabs.addTab(log_tab, "Quick Log")
        self.tabs.addTab(spots_tab, "Live Spots")
        self.tabs.addTab(self._build_log_tab(), "Log")
        self.tabs.currentChanged.connect(self._on_tab_changed)
        # Band/mode changes alter the worked-before slot and the dupe check
        self.band_combo.currentTextChanged.connect(lambda _t: self.worked_timer.start())
        self.mode_combo.currentTextChanged.connect(lambda _t: self.worked_timer.start())
        self.setWidget(container)
        self._refresh_home_qth_info()
        self._update_beam_readout()

    def _build_log_tab(self):
        """Tab 3: searchable QSO table plus contest-mode settings."""
        tab = QWidget()
        lay = QVBoxLayout(tab)
        lay.setContentsMargins(4, 4, 4, 4)

        # Contest mode
        self.contest_check = QCheckBox("Contest mode (warn about dupes)")
        self.contest_check.setToolTip(
            "Warn in Quick Log when the callsign is a dupe under the rule below, "
            "counting QSOs since the contest start."
        )
        self.contest_start_edit = QDateTimeEdit()
        self.contest_start_edit.setTimeSpec(Qt.UTC)
        self.contest_start_edit.setDisplayFormat("yyyy-MM-dd HH:mm 'UTC'")
        self.contest_start_edit.setCalendarPopup(True)
        self.contest_start_edit.setToolTip(
            "Contest start (UTC, not local time). Set to now when Contest mode is "
            "switched on; edit it if you joined late or set up early. QSOs before it "
            "are not dupes and are not counted as worked in this contest.")
        self.contest_now_btn = QPushButton("Start now")
        self.contest_now_btn.setToolTip("Set the contest start to the current UTC time")
        self.contest_rule_combo = QComboBox()
        for key, label in lu.DUPE_RULES:
            self.contest_rule_combo.addItem(label, key)
        self.contest_rule_combo.setToolTip(
            "Callsigns are compared exactly as logged: G4ABC/P is not a dupe of G4ABC."
        )
        start_text = self.settings.value(SETTINGS_CONTEST_START_KEY, "", type=str)
        start = QDateTime.fromString(start_text, Qt.ISODate)
        start.setTimeSpec(Qt.UTC)
        self.contest_start_edit.setDateTime(
            start if start.isValid() else QDateTime.currentDateTimeUtc())
        rule = self.settings.value(SETTINGS_CONTEST_RULE_KEY, lu.RULE_BAND, type=str)
        if rule in lu.DUPE_RULE_KEYS:
            self.contest_rule_combo.setCurrentIndex(lu.DUPE_RULE_KEYS.index(rule))
        self.contest_check.setChecked(
            self.settings.value(SETTINGS_CONTEST_ON_KEY, False, type=bool))
        # Contest preset: exchange, dupe rule and Cabrillo name in one choice
        # The closed picker stretches across the Contest section (its size
        # hint stays small, so a narrow dock never scrolls sideways); the
        # drop-down list is made wide enough for the longest name, and the
        # tooltip and the summary line below show the full name.
        self.contest_preset_combo = QComboBox()
        self.contest_preset_combo.setSizeAdjustPolicy(
            QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.contest_preset_combo.setMinimumContentsLength(12)
        self.contest_preset_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        for key, p in cp.PRESETS.items():
            self.contest_preset_combo.addItem(p["label"], key)
            tip = p["label"] + (f" — {p['summary']}" if p.get("summary") else "")
            self.contest_preset_combo.setItemData(
                self.contest_preset_combo.count() - 1, tip, Qt.ToolTipRole)
        self._fit_preset_popup()
        preset = self.settings.value(SETTINGS_CONTEST_PRESET_KEY, cp.CUSTOM, type=str)
        if preset not in cp.PRESETS:
            preset = cp.CUSTOM
        self.contest_preset_combo.setCurrentIndex(list(cp.PRESETS).index(preset))
        self.contest_preset_info = QLabel("")
        self.contest_preset_info.setWordWrap(True)

        contest_form = QFormLayout()
        contest_form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        start_row = QHBoxLayout()
        start_row.addWidget(self.contest_start_edit, 1)
        start_row.addWidget(self.contest_now_btn)
        contest_form.addRow(self.contest_check)
        contest_form.addRow("Preset:", self.contest_preset_combo)
        contest_form.addRow("", self.contest_preset_info)
        contest_form.addRow("Start (UTC):", start_row)
        # v0.3.2: the contest end (start + the preset's or your own duration);
        # live dupe checks stop there.  Read-only: set the duration in the
        # Cabrillo export dialog.
        self.contest_end_label = QLabel("")
        self.contest_end_label.setToolTip(
            "Contest end (UTC, end minute included): the start plus the preset's "
            "duration, or the duration you last entered for this preset in the "
            "Cabrillo or ADIF export dialog. QSOs after it are not contest dupes. "
            "With no duration the contest has no end.")
        contest_form.addRow("", self.contest_end_label)
        contest_form.addRow("Dupe rule:", self.contest_rule_combo)
        self.entry_combo = QComboBox()
        for key, label, _op, _tx in ENTRY_TYPES:
            self.entry_combo.addItem(label, key)
        self.entry_combo.setToolTip(
            "Your entry category: the same setting as Category operator and Category "
            "transmitter in the Cabrillo export dialog. Multi-single and multi-two "
            "show a Tx box in Quick Log for the transmitter number (0 or 1).")
        self.entry_combo.setCurrentIndex(
            max(0, self.entry_combo.findData(self._entry_from_settings())))
        contest_form.addRow("Entry:", self.entry_combo)
        self.export_cabrillo_btn = QPushButton("Export Cabrillo…")
        self.export_cabrillo_btn.setToolTip(
            "Write the QSOs in the contest period as a Cabrillo 3.0 log for the "
            "contest organisers, with a dupe sheet alongside")
        self.export_cabrillo_btn.clicked.connect(self.export_cabrillo)
        contest_form.addRow("", self.export_cabrillo_btn)

        # Search and filters
        self.log_search_edit = QLineEdit()
        self.log_search_edit.setPlaceholderText("Search callsign (G4ABC, G4*, */P)")
        self.log_search_edit.setClearButtonEnabled(True)
        self.log_search_edit.textChanged.connect(lambda _t: self.log_search_timer.start())
        self.log_search_edit.returnPressed.connect(self.apply_log_filter)
        self.log_band_combo = QComboBox()
        self.log_band_combo.addItems([LOG_ALL_BANDS] + BANDS)
        self.log_band_combo.currentTextChanged.connect(lambda _t: self.apply_log_filter())
        self.log_mode_combo = QComboBox()
        self.log_mode_combo.addItems([LOG_ALL_MODES] + MODES)
        self.log_mode_combo.currentTextChanged.connect(lambda _t: self.apply_log_filter())
        self.log_dupes_check = QCheckBox("Show dupes only")
        self.log_dupes_check.setToolTip(
            "Contest mode: list only the dupes since the contest start "
            "(dupes are shaded red in the table)")
        self.log_dupes_check.toggled.connect(lambda _c: self.apply_log_filter())
        filter_row = QHBoxLayout()
        filter_row.addWidget(self.log_band_combo)
        filter_row.addWidget(self.log_mode_combo)
        filter_row.addWidget(self.log_dupes_check)

        self.log_model = QsoTableModel(self)
        self.log_view = QTableView()
        self.log_view.setModel(self.log_model)
        self.log_view.setSortingEnabled(True)
        self.log_view.horizontalHeader().setSortIndicator(0, Qt.DescendingOrder)
        self.log_view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.log_view.setSelectionMode(QAbstractItemView.SingleSelection)
        self.log_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.log_view.setAlternatingRowColors(True)
        vh = self.log_view.verticalHeader()
        vh.setVisible(False)
        vh.setSectionResizeMode(QHeaderView.Fixed)   # no per-row height measuring
        vh.setDefaultSectionSize(self.fontMetrics().height() + 6)
        hh = self.log_view.horizontalHeader()
        hh.setSectionResizeMode(QHeaderView.Interactive)
        hh.setStretchLastSection(True)
        # Widths from the font, not the data (no measuring 50,000 rows)
        fm = self.log_view.fontMetrics()
        samples = ("2026-12-18 14:48Z", "F/G4ABC/P", "160m", "RTTY", "14074.0",
                   "-10", "-10", "IO91wm")
        for col, sample in enumerate(samples):
            header = LOG_COLUMNS[col][0]
            width = max(fm.horizontalAdvance(sample), fm.horizontalAdvance(header) + 14)
            hh.resizeSection(col, width + 14)
        self.log_view.selectionModel().currentRowChanged.connect(self._on_log_row_changed)

        self.log_count_label = QLabel("0 of 0 QSOs")
        self.refresh_log_btn = QPushButton("Reload")
        self.refresh_log_btn.setToolTip("Re-read the QSO log from the GeoPackage")
        self.refresh_log_btn.clicked.connect(lambda: self.refresh_log())
        count_row = QHBoxLayout()
        count_row.addWidget(self.log_count_label, 1)
        count_row.addWidget(self.refresh_log_btn)

        lay.addLayout(contest_form)
        lay.addWidget(self.log_search_edit)
        lay.addLayout(filter_row)
        lay.addLayout(count_row)
        lay.addWidget(self.log_view, 1)

        # connect after the saved values are in place (no spurious saves)
        self.contest_check.toggled.connect(self._on_contest_toggled)
        self.contest_start_edit.dateTimeChanged.connect(self._on_contest_settings_changed)
        self.contest_rule_combo.currentIndexChanged.connect(self._on_contest_settings_changed)
        self.contest_now_btn.clicked.connect(self._set_contest_start_now)
        self.exch_auto_check.toggled.connect(self._on_auto_serial_toggled)
        self._apply_preset(initial=True)
        self.contest_preset_combo.currentIndexChanged.connect(self._on_preset_changed)
        self.exch_sent_edit.editingFinished.connect(self._remember_fixed_sent)
        self.entry_combo.currentIndexChanged.connect(self._on_entry_changed)
        self.tx_spin.valueChanged.connect(self._on_tx_changed)
        self._update_contest_widgets()
        self._update_contest_end_label()
        if self.is_contest_on():        # first serial once the panel is up
            QTimer.singleShot(0, self._refresh_serial)
        return tab

    # -----------------------------------------------------------------------
    # Layer management helpers
    # -----------------------------------------------------------------------

    def _ensure_qso_layer(self):
        """Return the persistent GeoPackage QSO log layer, creating it if needed."""
        if _layer_alive(self.qso_layer):
            return self.qso_layer
        existing = _find_role_layer("qso_log")
        if existing is not None:
            self.qso_layer = existing
            self._add_missing_qso_fields(existing)
            return existing

        gpkg_path = os.path.join(
            QgsApplication.qgisSettingsDirPath(), NEW_GPKG
        )
        if not os.path.exists(gpkg_path):
            # Bootstrap an empty GeoPackage via a temporary memory layer
            mem = QgsVectorLayer("Point?crs=EPSG:4326", "_tmp", "memory")
            pr = mem.dataProvider()
            pr.addAttributes([
                QgsField("callsign",    QVariant.String),
                QgsField("utc_datetime", QVariant.String),
                QgsField("freq_khz",    QVariant.String),
                QgsField("band",        QVariant.String),
                QgsField("mode",        QVariant.String),
                QgsField("rst_sent",    QVariant.String),
                QgsField("rst_rcvd",    QVariant.String),
                QgsField("grid",        QVariant.String),
                QgsField("comment",     QVariant.String),
            ] + [QgsField(n, QVariant.String) for n in QSO_EXCH_FIELDS]
              + [QgsField(QSO_TX_FIELD, QVariant.Int)])
            mem.updateFields()
            opts = QgsVectorFileWriter.SaveVectorOptions()
            opts.driverName = "GPKG"
            opts.layerName = "qso_log"
            result = QgsVectorFileWriter.writeAsVectorFormatV3(
                mem, gpkg_path, QgsCoordinateTransformContext(), opts
            )
            if result[0] != QgsVectorFileWriter.NoError:
                self.log_status.setText(
                    f"❌ Could not create {gpkg_path}: {result[1]}"
                )
                return None

        layer = QgsVectorLayer(f"{gpkg_path}|layername=qso_log", "QSO Log", "ogr")
        if not layer.isValid():
            self.qso_layer = None
            return None
        self._add_missing_qso_fields(layer)
        self.qso_layer = _register_layer(layer, "qso_log")
        return self.qso_layer

    def _add_missing_qso_fields(self, layer):
        """Logs made before v0.2.9 have no contest-exchange columns, and logs
        made before v0.3.3 no transmitter number: add them (ALTER TABLE … ADD
        COLUMN through the provider, so existing rows keep every value and
        get NULL here).  Returns the names added."""
        types = dict({n: QVariant.String for n in QSO_EXCH_FIELDS},
                     **{QSO_TX_FIELD: QVariant.Int})
        missing = [n for n in types if layer.fields().indexFromName(n) < 0]
        if not missing:
            return []
        ok = layer.dataProvider().addAttributes(
            [QgsField(n, types[n]) for n in missing])
        layer.updateFields()
        if not ok:
            self.log_status.setText(
                "⚠ Could not add the contest exchange / transmitter fields to the QSO "
                f"log ({self._provider_error(layer)}); they will not be saved.")
            return []
        return missing

    def _ensure_paths_layer(self):
        """Return the in-memory great-circle QSO paths layer, creating it if needed."""
        if _layer_alive(self.paths_layer):
            return self.paths_layer
        existing = _find_role_layer("paths")
        if existing is not None:
            self.paths_layer = existing
            return existing

        layer = QgsVectorLayer("MultiLineString?crs=EPSG:4326", "QSO Paths", "memory")
        layer.dataProvider().addAttributes(_paths_fields().toList())
        layer.updateFields()
        self._apply_band_symbology(layer, is_line=True)
        self.paths_layer = _register_layer(layer, "paths")
        return self.paths_layer

    def _ensure_spots_layer(self):
        """Return the in-memory live spots layer, creating it if needed."""
        if _layer_alive(self.spots_layer):
            return self.spots_layer
        existing = _find_role_layer("spots")
        if existing is not None:
            # Layer made by an older version: add the newer columns
            missing = [QgsField(n, t) for n, t in SPOT_EXTRA_FIELDS
                       if existing.fields().indexFromName(n) < 0]
            if missing:
                existing.dataProvider().addAttributes(missing)
                existing.updateFields()
            self.spots_layer = existing
            return existing

        layer = QgsVectorLayer("Point?crs=EPSG:4326", "Live Spots", "memory")
        pr = layer.dataProvider()
        pr.addAttributes([
            QgsField("callsign",   QVariant.String),
            QgsField("freq_khz",   QVariant.String),
            QgsField("band",       QVariant.String),
            QgsField("mode",       QVariant.String),
            QgsField("grid",       QVariant.String),
            QgsField("source",     QVariant.String),
            QgsField("bearing_sp", QVariant.Double),
            QgsField("bearing_lp", QVariant.Double),
            QgsField("distance_km", QVariant.Double),
        ] + [QgsField(n, t) for n, t in SPOT_EXTRA_FIELDS])
        layer.updateFields()
        self._apply_band_symbology(layer, is_line=False)
        self.spots_layer = _register_layer(layer, "spots")
        return self.spots_layer

    def _ensure_rings_layer(self):
        """Return the in-memory distance rings layer, creating it if needed."""
        if _layer_alive(self.rings_layer):
            return self.rings_layer
        existing = _find_role_layer("rings")
        if existing is not None:
            self.rings_layer = existing
            return existing

        layer = QgsVectorLayer(
            "MultiLineString?crs=EPSG:4326", "Distance Rings", "memory"
        )
        pr = layer.dataProvider()
        pr.addAttributes([
            QgsField("distance_km", QVariant.Int),
            QgsField("label",       QVariant.String),
        ])
        layer.updateFields()

        # Subtle dashed line
        symbol = QgsLineSymbol.createSimple({
            "color": "#607D8B",
            "width": "0.35",
            "line_style": "dash",
        })
        symbol.setOpacity(0.65)
        layer.renderer().setSymbol(symbol)

        # Haloed distance labels
        pal = QgsPalLayerSettings()
        pal.fieldName = "label"
        pal.placement = QgsPalLayerSettings.Line
        text_fmt = QgsTextFormat()
        text_fmt.setSize(8)
        text_fmt.setColor(QColor("#37474F"))
        buf = QgsTextBufferSettings()
        buf.setEnabled(True)
        buf.setSize(0.8)
        buf.setColor(QColor("#FFFFFF"))
        text_fmt.setBuffer(buf)
        pal.setFormat(text_fmt)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(pal))
        layer.setLabelsEnabled(True)

        self.rings_layer = _register_layer(layer, "rings")
        return self.rings_layer

    def _ensure_highlight_layer(self):
        """Return the in-memory highlight beam layer, creating it if needed."""
        if _layer_alive(self.highlight_layer):
            return self.highlight_layer
        existing = _find_role_layer("highlight")
        if existing is not None:
            self.highlight_layer = existing
            return existing

        layer = QgsVectorLayer(
            "MultiLineString?crs=EPSG:4326", "Highlight Beam", "memory"
        )
        pr = layer.dataProvider()
        pr.addAttributes([
            QgsField("callsign",    QVariant.String),
            QgsField("bearing_sp",  QVariant.Double),
            QgsField("bearing_lp",  QVariant.Double),
            QgsField("distance_km", QVariant.Double),
            QgsField("label",       QVariant.String),
        ])
        layer.updateFields()

        # High-visibility amber arc
        symbol = QgsLineSymbol.createSimple({
            "color": "#FF6D00",
            "width": "1.2",
            "line_style": "solid",
        })
        layer.renderer().setSymbol(symbol)

        # Labelled with callsign + heading
        pal = QgsPalLayerSettings()
        pal.fieldName = "label"
        pal.placement = QgsPalLayerSettings.Line
        text_fmt = QgsTextFormat()
        text_fmt.setSize(9)
        text_fmt.setColor(QColor("#BF360C"))
        buf = QgsTextBufferSettings()
        buf.setEnabled(True)
        buf.setSize(1.0)
        buf.setColor(QColor("#FFFFFF"))
        text_fmt.setBuffer(buf)
        pal.setFormat(text_fmt)
        layer.setLabeling(QgsVectorLayerSimpleLabeling(pal))
        layer.setLabelsEnabled(True)

        self.highlight_layer = _register_layer(layer, "highlight")
        return self.highlight_layer

    def _ensure_greyline_layers(self):
        """Create the night hemisphere polygon + subsolar point layers if needed."""
        if not _layer_alive(self.night_layer):
            self.night_layer = _find_role_layer("night")
        if not _layer_alive(self.sun_layer):
            self.sun_layer = _find_role_layer("sun")

        if not _layer_alive(self.night_layer):
            layer = QgsVectorLayer(
                "Polygon?crs=EPSG:4326", "Grey Line (Night)", "memory"
            )
            layer.dataProvider().addAttributes([
                QgsField("utc_time", QVariant.String)
            ])
            layer.updateFields()
            # Translucent dark-slate fill + amber terminator outline
            symbol = QgsFillSymbol.createSimple({
                "color": "15,23,42,85",
                "outline_color": "#FFB300",
                "outline_width": "0.6",
            })
            layer.renderer().setSymbol(symbol)
            self.night_layer = _register_layer(layer, "night")

        if not _layer_alive(self.sun_layer):
            layer = QgsVectorLayer("Point?crs=EPSG:4326", "Sun Position", "memory")
            pr = layer.dataProvider()
            pr.addAttributes([
                QgsField("utc_time", QVariant.String),
                QgsField("lat",      QVariant.Double),
                QgsField("lon",      QVariant.Double),
            ])
            layer.updateFields()
            symbol = QgsMarkerSymbol.createSimple({
                "name": "circle",
                "color": "#FFD600",
                "outline_color": "#FF6F00",
                "outline_width": "0.5",
                "size": "4.5",
            })
            layer.renderer().setSymbol(symbol)
            self.sun_layer = _register_layer(layer, "sun")

    # -----------------------------------------------------------------------
    # Band-coloured categorized symbology
    # -----------------------------------------------------------------------

    def _apply_band_symbology(self, layer, is_line=False):
        """Apply a categorized band-colour renderer to a line or point layer."""
        categories = []
        for band, hex_color in BAND_COLORS.items():
            if is_line:
                symbol = QgsLineSymbol.createSimple({
                    "color": hex_color,
                    "width": "0.6",
                    "line_style": "solid",
                })
                symbol.setOpacity(0.8)
            else:
                symbol = QgsMarkerSymbol.createSimple({
                    "name": "circle",
                    "color": hex_color,
                    "outline_color": "#FFFFFF",
                    "outline_width": "0.3",
                    "size": "3.0",
                })
            cat = QgsRendererCategory(band, symbol, band)
            categories.append(cat)
        renderer = QgsCategorizedSymbolRenderer("band", categories)
        layer.setRenderer(renderer)
        layer.triggerRepaint()

    # -----------------------------------------------------------------------
    # Home QTH helpers
    # -----------------------------------------------------------------------

    def _get_home_point(self):
        qth = self.home_qth_edit.text().strip().upper()
        coords = parse_location(qth)
        if coords is None:
            return None
        lat, lon = coords
        return QgsPointXY(lon, lat)

    def has_home_qth(self):
        """True once a valid Home QTH has been saved to settings."""
        return parse_location(self.settings.value(SETTINGS_QTH_KEY, "", type=str)) is not None

    def _on_home_qth_text_changed(self, _text=None):
        self._refresh_home_qth_info()
        self._update_beam_readout()

    def _refresh_home_qth_info(self):
        """Show where the Home QTH resolves to, or a warning if it is unusable."""
        text = self.home_qth_edit.text().strip()
        coords = parse_location(text)
        saved = self.settings.value(SETTINGS_QTH_KEY, "", type=str)
        if coords is None:
            msg = ("⚠ Home QTH not set — needed for beams, paths and rings."
                   if not text else
                   "⚠ Not a valid grid (e.g. IO91wm) or 'lat, lon'.")
            self.home_qth_info.setStyleSheet("color: #C62828; font-weight: bold;")
            self.home_qth_info.setText(msg)
            return
        lat, lon = coords
        unsaved = "" if text.upper() == saved.strip().upper() else "  (not saved)"
        self.home_qth_info.setStyleSheet("color: palette(mid);")
        self.home_qth_info.setText(
            f"{lat:.4f}°, {lon:.4f}°  ·  {latlon_to_maidenhead(lat, lon)}{unsaved}"
        )

    def prompt_home_qth(self):
        """Ask for the operating location (first run). Returns True if saved."""
        prompt = ("Where are you operating from?\n\n"
                  "Enter your Maidenhead locator (e.g. IO91wm) or decimal\n"
                  "latitude, longitude (e.g. 51.5074, -0.1278).\n\n"
                  "Beam headings, great-circle paths, distance rings and the\n"
                  "AEQD projection are all calculated from this point.")
        text = self.home_qth_edit.text().strip()
        while True:
            text, ok = QInputDialog.getText(self, "GridSpot — Home QTH", prompt,
                                            QLineEdit.Normal, text)
            if not ok:
                self._refresh_home_qth_info()
                return False
            if parse_location(text) is not None:
                self.home_qth_edit.setText(text.strip())
                self.save_home_qth()
                return self.has_home_qth()
            prompt = ("❌ '" + text.strip() + "' is not a valid locator or lat, lon.\n\n"
                      "Examples: IO91wm   ·   FN31   ·   51.5074, -0.1278")

    def save_home_qth(self):
        if self.is_import_running():
            self.log_status.setText(self._busy_msg("changing the Home QTH"))
            return
        qth = self.home_qth_edit.text().strip().upper()
        if parse_location(qth) is None:
            self.log_status.setText(
                "❌ Invalid Home QTH — use a 4/6-char grid (IO91wm) or 'lat, lon'."
            )
            return
        self.settings.setValue(SETTINGS_QTH_KEY, qth)
        self.home_qth_edit.setText(qth)
        self._refresh_home_qth_info()
        status_parts = []

        # Re-centre AEQD if active
        if self.aeqd_btn.isChecked():
            self.toggle_aeqd_projection(True)

        # Rebuild rings if visible
        if self.rings_btn.isChecked():
            self.rebuild_distance_rings()
            status_parts.append("Distance rings updated.")

        # Recompute spot bearings locally from the cached spot list
        if any(self._feed_spots.values()):
            self._render_spots()
            status_parts.append("Spot bearings updated.")

        extra = (" " + " ".join(status_parts)) if status_parts else ""
        head = f"✔ Home QTH saved: {qth}."
        if self.start_path_rebuild(done_prefix=head, done_suffix=extra):
            self.log_status.setText(
                f"{head} ⏳ Rebuilding great-circle paths in the background…{extra}")
            return
        # No task needed or possible (no QSO layer, or unsaved edits in it):
        # the synchronous rebuild is quick for those cases.
        count = self.rebuild_paths()
        self.log_status.setText(f"{head} Rebuilt {count} great-circle paths.{extra}")

    # -----------------------------------------------------------------------
    # Great-circle paths
    # -----------------------------------------------------------------------

    def _make_path_feature(self, home_pt, target_pt, callsign, band, mode):
        layer = self._ensure_paths_layer()
        return _path_feature(self.distance_area, layer.fields(), home_pt, target_pt,
                             callsign, band, mode)

    def rebuild_paths(self):
        """Rebuild the QSO Paths layer from every feature in the QSO log,
        synchronously on the main thread; returns the number of paths.

        Save & Rebuild uses start_path_rebuild() (background task) instead;
        this is the fallback when the QSO layer has unsaved edits (only the
        layer itself can see its edit buffer) and the reference the task's
        results are tested against.
        """
        home_pt = self._get_home_point()
        if home_pt is None:
            return 0
        qso_layer = self._ensure_qso_layer()
        if qso_layer is None or not qso_layer.isValid():
            return 0

        paths_layer = self._ensure_paths_layer()
        paths_layer.dataProvider().truncate()
        # Only fetch the three attributes we need (GPKG reads are the hot spot)
        request = QgsFeatureRequest().setSubsetOfAttributes(
            ["callsign", "band", "mode"], qso_layer.fields()
        )
        return self._append_paths(home_pt, qso_layer.getFeatures(request))

    def start_path_rebuild(self, done_prefix="✔", done_suffix=""):
        """Rebuild every QSO path in a background task (PathRebuildTask).

        Returns True if a task was started.  False means nothing to do in the
        background (no Home QTH / QSO layer) or the layer has unsaved edits;
        callers then use rebuild_paths().  The paths layer is only changed
        once the task has finished, so Cancel leaves it as it was.
        """
        if self.is_import_running():
            return False
        home_pt = self._get_home_point()
        layer = self._ensure_qso_layer()
        if home_pt is None or layer is None or not layer.isValid() or layer.isEditable():
            return False
        parts = QgsProviderRegistry.instance().decodeUri("ogr", layer.source())
        gpkg_path = parts.get("path")
        if not gpkg_path:
            return False
        task = PathRebuildTask(gpkg_path, parts.get("layerName") or "qso_log",
                               QgsPointXY(home_pt), self.distance_area,
                               self._on_rebuild_finished)
        task.done_prefix, task.done_suffix = done_prefix, done_suffix
        self._import_task = task
        _ACTIVE_TASKS.add(task)
        self._set_import_busy(True, kind="rebuild")
        QgsApplication.taskManager().addTask(task)
        return True

    def _on_rebuild_finished(self, task):
        """Main thread: swap in the paths a finished PathRebuildTask drew."""
        if task is not self._import_task:
            return
        self._import_task = None
        self._set_import_busy(False)
        if task.cancelled:
            self.log_status.setText(
                f"{task.done_prefix} Path rebuild cancelled — the paths on the map were "
                f"not changed. Press Save & Rebuild to try again.{task.done_suffix}")
            return
        if task.error or task.path_feats is None:
            self.log_status.setText(
                f"{task.done_prefix} ❌ Path rebuild failed ({task.error}) — the paths on "
                f"the map were not changed.{task.done_suffix}")
            return
        paths_layer = self._ensure_paths_layer()
        pr = paths_layer.dataProvider()
        pr.truncate()
        if task.path_feats:
            pr.addFeatures(task.path_feats)
        paths_layer.updateExtents()
        paths_layer.triggerRepaint()
        self.log_status.setText(
            f"{task.done_prefix} Rebuilt {len(task.path_feats)} great-circle paths."
            f"{task.done_suffix}")

    def _append_paths(self, home_pt, qso_features):
        """Add a great-circle path for each QSO feature; return how many."""
        paths_layer = self._ensure_paths_layer()
        new_paths = []
        for f in qso_features:
            geom = f.geometry()
            if geom.isNull() or geom.isEmpty():
                continue
            pf = self._make_path_feature(
                home_pt, geom.asPoint(), f["callsign"], f["band"], f["mode"]
            )
            if pf is not None:
                new_paths.append(pf)

        if new_paths:
            paths_layer.dataProvider().addFeatures(new_paths)
        paths_layer.updateExtents()
        paths_layer.triggerRepaint()
        return len(new_paths)

    # -----------------------------------------------------------------------
    # Quick Log
    # -----------------------------------------------------------------------

    @staticmethod
    def _new_qso_feature(layer, point, values):
        """Build a QSO feature, assigning attributes by field name.

        GeoPackage layers expose an extra leading "fid" field, so positional
        setAttributes() would shift every value by one column.
        """
        feat = QgsFeature(layer.fields())
        feat.setGeometry(QgsGeometry.fromPointXY(point))
        for name, value in values.items():
            if layer.fields().indexOf(name) >= 0:
                feat.setAttribute(name, value)
        return feat

    @staticmethod
    def _provider_error(layer):
        pr = layer.dataProvider()
        return "; ".join(pr.errors()[-3:]) if pr.hasErrors() else "write failed"

    _qso_key = staticmethod(_qso_key)

    IMPORT_BUSY_MSG = ("⏳ {} is running — wait for it to finish "
                       "(or cancel it) before {}.")

    def _busy_msg(self, action):
        task = self._import_task
        what = getattr(task, "busy_what", "An ADIF import")
        return self.IMPORT_BUSY_MSG.format(what, action)

    def log_qso(self):
        if self.is_import_running():
            self.log_status.setText(self._busy_msg("logging a QSO"))
            return
        callsign = self.callsign_edit.text().strip().upper()
        grid = self.grid_edit.text().strip().upper()

        if not callsign:
            self.log_status.setText("❌ Callsign is required.")
            return
        coords = maidenhead_to_latlon(grid)
        if coords is None:
            self.log_status.setText("❌ Enter a valid 4- or 6-char Maidenhead grid.")
            return

        layer = self._ensure_qso_layer()
        if layer is None or not layer.isValid():
            self.log_status.setText("❌ Could not open QSO GeoPackage layer.")
            return

        lat, lon = coords
        target_pt = QgsPointXY(lon, lat)
        band = self.band_combo.currentText()
        mode = self.mode_combo.currentText()

        # Contest mode: a dupe is logged only if the operator says so
        dupe = self.find_dupe(callsign, band, mode)
        if dupe is not None and not self._confirm_dupe(callsign, dupe):
            self.log_status.setText(f"Not logged: {callsign} is a dupe "
                                    f"(worked at {lu.format_utc(dupe.utc)}).")
            return
        # Contest preset: a received exchange that looks wrong is only a warning
        exch_problem = None
        if self.is_contest_on():
            exch_problem = cp.check_received(self.contest_preset(),
                                             self.exch_rcvd_edit.text())
            if exch_problem and not self._confirm_exchange(callsign, exch_problem):
                self.log_status.setText(f"Not logged: check the exchange from {callsign} "
                                        f"({exch_problem}).")
                return

        utc_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        self._add_missing_qso_fields(layer)
        contest = self.is_contest_on()
        exch_sent = self.exch_sent_edit.text().strip().upper() if contest else ""
        exch_rcvd = self.exch_rcvd_edit.text().strip().upper() if contest else ""
        tx = str(self.tx_spin.value()) if self.tx_in_use() else ""

        feat = self._new_qso_feature(layer, target_pt, {
            "callsign":     callsign,
            "utc_datetime": utc_now,
            "freq_khz":     self.freq_edit.text().strip(),
            "band":         band,
            "mode":         mode,
            "rst_sent":     self.rst_sent_edit.text().strip(),
            "rst_rcvd":     self.rst_rcvd_edit.text().strip(),
            "grid":         grid,
            "comment":      self.comment_edit.text().strip(),
            "exch_sent":    exch_sent,
            "exch_rcvd":    exch_rcvd,
            QSO_TX_FIELD:   int(tx) if tx else None,
        })
        if not layer.dataProvider().addFeature(feat):
            err = self._provider_error(layer)
            self.log_status.setText(
                f"❌ QSO NOT saved — GeoPackage write failed ({err}). "
                "Is the file locked or read-only?"
            )
            return
        layer.updateExtents()
        layer.triggerRepaint()
        self._add_logged_record(lu.QsoRecord(
            feat.id(), utc_now, callsign, band, mode, self.freq_edit.text().strip(),
            self.rst_sent_edit.text().strip(), self.rst_rcvd_edit.text().strip(),
            grid, self.comment_edit.text().strip(), lon, lat, exch_sent, exch_rcvd, tx))

        # Add great-circle path
        home_pt = self._get_home_point()
        no_path_note = "" if home_pt is not None else (
            " — no beam path drawn: set your Home QTH, then Save & Rebuild."
        )
        if home_pt is not None:
            pf = self._make_path_feature(home_pt, target_pt, callsign, band, mode)
            if pf is not None:
                pl = self._ensure_paths_layer()
                pl.dataProvider().addFeature(pf)
                pl.updateExtents()
                pl.triggerRepaint()

        dupe_note = " (dupe, logged anyway)" if dupe is not None else ""
        if exch_problem:
            dupe_note += " (exchange queried, logged anyway)"
        self.log_status.setText(
            f"✔ Logged {callsign} ({grid}) at {utc_now}{dupe_note}{no_path_note}")
        self.callsign_edit.clear()
        self.comment_edit.clear()
        if contest:
            self._remember_fixed_sent()
            self.exch_rcvd_edit.clear()
            self._refresh_serial()
        self._update_beam_readout()

    # -----------------------------------------------------------------------
    # Log tab, worked-before and contest dupes
    # -----------------------------------------------------------------------

    def _qso_gpkg_source(self):
        """(gpkg path, layer name) of the QSO log, without creating it."""
        layer = self.qso_layer if _layer_alive(self.qso_layer) else _find_role_layer("qso_log")
        if layer is not None:
            parts = QgsProviderRegistry.instance().decodeUri("ogr", layer.source())
            if parts.get("path"):
                return parts["path"], parts.get("layerName") or "qso_log"
        return (os.path.join(QgsApplication.qgisSettingsDirPath(), NEW_GPKG),
                "qso_log")

    def _hook_log_layer(self):
        """Follow edits made to the QSO layer outside the dock (attribute
        table edits/deletes, layer reloads) so the Log tab stays current."""
        layer = self.qso_layer if _layer_alive(self.qso_layer) else _find_role_layer("qso_log")
        if layer is None or layer is self._log_layer_hooked:
            return
        self._unhook_log_layer()
        layer.afterCommitChanges.connect(self.log_reload_timer.start)
        layer.dataChanged.connect(self.log_reload_timer.start)
        self._log_layer_hooked = layer

    def _unhook_log_layer(self):
        layer, self._log_layer_hooked = self._log_layer_hooked, None
        if layer is None:
            return
        for sig in ("afterCommitChanges", "dataChanged"):
            try:
                getattr(layer, sig).disconnect(self.log_reload_timer.start)
            except (TypeError, RuntimeError):
                pass

    def log_index(self):
        """The worked-before index (reads the log the first time)."""
        if self._log_index is None:
            self.refresh_log()
        return self._log_index

    def refresh_log(self):
        """Re-read every QSO from the GeoPackage into the Log tab, the
        worked-before index and the spot list markers.  Returns the count."""
        self.log_reload_timer.stop()
        path, name = self._qso_gpkg_source()
        try:
            records = read_qso_records(path, name)
        except Exception as exc:   # unreadable file: keep going with an empty log
            records = []
            self.log_count_label.setText(f"❌ Could not read the log ({exc}).")
        self._hook_log_layer()
        self._log_index = lu.LogIndex(records)
        self.log_model.set_records(records, self._contest_dupes(records))
        self._update_tx_column()
        self.apply_log_filter()
        self.update_worked_indicator()
        self._refresh_spot_worked_markers()
        self._refresh_serial()
        return len(records)

    def _add_logged_record(self, rec):
        """A QSO was just logged from the dock: update without re-reading."""
        if self._log_index is None:
            self.refresh_log()          # first look-up reads everything, rec included
            return
        self._log_index.add(rec)
        records = self.log_model.records + [rec]
        self.log_model.set_records(records, self._contest_dupes(records))
        self._update_tx_column()
        self.apply_log_filter()
        self._refresh_spot_worked_markers()

    def _update_tx_column(self):
        """The Tx column is shown only when some QSO has a transmitter number."""
        self.log_view.setColumnHidden(
            LOG_TX_COL, not any(r.tx for r in self.log_model.records))

    def is_contest_on(self):
        return self.contest_check.isChecked()

    # -- multi-operator entry and transmitter number (v0.3.3) ---------------
    def entry_type(self):
        return self.entry_combo.currentData()

    def _entry_from_settings(self):
        st = self.settings
        op = st.value(SETTINGS_CABRILLO_PREFIX + "CATEGORY-OPERATOR",
                      cab.CATEGORY_DEFAULTS["CATEGORY-OPERATOR"], type=str)
        tx = st.value(SETTINGS_CABRILLO_PREFIX + "CATEGORY-TRANSMITTER",
                      cab.CATEGORY_DEFAULTS["CATEGORY-TRANSMITTER"], type=str)
        return entry_from_categories(op, tx)

    def sync_entry_from_settings(self):
        """Show the entry the saved Cabrillo categories describe (after the
        export dialog changed them)."""
        key = self._entry_from_settings()
        i = self.entry_combo.findData(key)
        if i >= 0 and i != self.entry_combo.currentIndex():
            self.entry_combo.blockSignals(True)
            self.entry_combo.setCurrentIndex(i)
            self.entry_combo.blockSignals(False)
        self._update_tx_widgets()

    def _on_entry_changed(self, _index=None):
        """Entry picked on the Log tab: save it as the Cabrillo categories.
        A category the picker cannot show (e.g. CHECKLOG, or LIMITED for a
        multi-multi) is kept while the entry it maps to is unchanged."""
        key = self.entry_type()
        if key != self._entry_from_settings():
            for k, _label, op, tx in ENTRY_TYPES:
                if k == key:
                    self.settings.setValue(SETTINGS_CABRILLO_PREFIX + "CATEGORY-OPERATOR", op)
                    self.settings.setValue(SETTINGS_CABRILLO_PREFIX + "CATEGORY-TRANSMITTER",
                                           tx)
        self._update_tx_widgets()

    def tx_in_use(self):
        """Quick Log records a transmitter number: contest mode with an
        M/S or M/2 entry (the Cabrillo log then needs 0 or 1 per QSO)."""
        return self.is_contest_on() and self.entry_type() in ENTRY_TX

    def _update_tx_widgets(self):
        on = self.tx_in_use()
        for w in self._tx_widgets:
            w.setVisible(on)

    def _on_tx_changed(self, value):
        self.settings.setValue(SETTINGS_CONTEST_TX_KEY, int(value))

    def contest_rule(self):
        return self.contest_rule_combo.currentData() or lu.RULE_BAND

    def contest_start_utc(self):
        """Contest start as the log's ISO text, e.g. '2026-12-18T14:00:00Z'."""
        dt = self.contest_start_edit.dateTime().toUTC()
        return dt.toString("yyyy-MM-ddTHH:mm:00") + "Z"

    def contest_end_utc(self):
        """Contest end (v0.3.2) as the log's ISO text, end minute included:
        start + the duration used for this preset in the export dialogs (or
        the preset's own).  None when no duration is known (open-ended)."""
        duration = self._cabrillo_duration(self.contest_preset())
        return cab.end_from_duration(self.contest_start_utc(), duration)

    def _now_utc(self):
        return QDateTime.currentDateTimeUtc().toString("yyyy-MM-ddTHH:mm:ss") + "Z"

    def contest_over(self):
        """True once the current minute is after the contest end."""
        end = self.contest_end_utc()
        return bool(end) and not lu.in_period(self._now_utc(), None, end)

    def _contest_dupes(self, records=None):
        if not self.is_contest_on():
            return set()
        if records is None:
            records = self.log_model.records
        return lu.find_dupes(records, self.contest_rule(), self.contest_start_utc(),
                             self.contest_end_utc())

    def find_dupe(self, call, band, mode):
        """Earlier QSO in the contest period that makes this one a dupe.
        After the contest end a new QSO is not a contest QSO: no dupe."""
        if not self.is_contest_on() or not lu.normalise_call(call) or self.contest_over():
            return None
        return self.log_index().dupe_of(call, band, mode, self.contest_rule(),
                                        self.contest_start_utc(), self.contest_end_utc())

    def _update_contest_end_label(self):
        end = cab.parse_utc(self.contest_end_utc())
        if end is None:
            text = "No end set"
        else:
            text = (f"Ends {end:%H%M}Z {DAY_NAMES[end.weekday()]} {end.day} "
                    f"{MONTH_NAMES[end.month - 1]}")
            if end.year != cab.parse_utc(self.contest_start_utc()).year:
                text += f" {end.year}"
        self.contest_end_label.setText(text)
        self.log_model.contest_end = self.contest_end_utc() if self.is_contest_on() else None

    def apply_log_filter(self):
        self.log_search_timer.stop()
        band = self.log_band_combo.currentText()
        mode = self.log_mode_combo.currentText()
        only = (self.log_model.dupes
                if self.log_dupes_check.isChecked() and self.is_contest_on() else None)
        self.log_model.set_filter(self.log_search_edit.text(),
                                  "" if band == LOG_ALL_BANDS else band,
                                  "" if mode == LOG_ALL_MODES else mode, only)
        self._update_log_count()

    def _update_log_count(self):
        m = self.log_model
        text = f"{len(m.visible):,} of {len(m.records):,} QSOs"
        if self.is_contest_on():
            n = len(m.dupes)
            text += f" · {n} contest dupe{'' if n == 1 else 's'}"
        self.log_count_label.setText(text)

    def update_worked_indicator(self):
        """Quick Log: worked-before summary and contest DUPE warning."""
        self.worked_timer.stop()
        call = lu.normalise_call(self.callsign_edit.text())
        if not call:
            self.worked_label.setText("")
            self.dupe_label.setVisible(False)
            return
        band, mode = self.band_combo.currentText(), self.mode_combo.currentText()
        info = self.log_index().worked(call, band, mode)
        if info.is_new:
            colour = "#2E7D32"
        elif info.band_count == 0 or info.slot_count == 0:
            colour = "#EF6C00"           # worked, but a new band / band-mode slot
        else:
            colour = "palette(text)"
        self.worked_label.setStyleSheet(f"color: {colour}; font-weight: bold;")
        text = info.text(band, mode)
        if (self.is_contest_on() and not info.is_new and not self.contest_over()
                and not self.log_index().records_since(call, self.contest_start_utc(),
                                                       self.contest_end_utc())):
            text += " · new in this contest"     # worked only before the start
        self.worked_label.setText(text)

        prev = self.find_dupe(call, band, mode)
        if prev is None:
            self.dupe_label.setVisible(False)
            self.dupe_label.setText("")
        else:
            self.dupe_label.setText(self._dupe_text(call, prev))
            self.dupe_label.setVisible(True)

    def _dupe_text(self, call, prev):
        return (f"DUPE — {call} already worked at {lu.format_utc(prev.utc)} "
                f"on {prev.band} {prev.mode} ({self.contest_rule_combo.currentText()})")

    def _confirm_dupe(self, call, prev):
        """Ask before logging a contest dupe.  True = log it anyway."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("GridSpot — dupe")
        box.setText(self._dupe_text(call, prev) + ".")
        box.setInformativeText("Log this QSO anyway?")
        log_btn = box.addButton("Log anyway", QMessageBox.AcceptRole)
        cancel_btn = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        return box.clickedButton() is log_btn

    def _confirm_exchange(self, call, problem):
        """Ask before logging a received exchange the preset does not expect.
        True = log it anyway."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("GridSpot — exchange")
        label = self.contest_preset_combo.currentText()
        rcvd = self.exch_rcvd_edit.text().strip().upper() or "(nothing)"
        box.setText(f"Exchange from {call}: {rcvd} — {problem} ({label}).")
        box.setInformativeText("Log this QSO anyway?")
        log_btn = box.addButton("Log anyway", QMessageBox.AcceptRole)
        cancel_btn = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        return box.clickedButton() is log_btn

    # -- Contest presets ------------------------------------------------------

    def contest_preset(self):
        """Key of the chosen contest preset (cp.CUSTOM for Custom / none)."""
        key = self.contest_preset_combo.currentData()
        return key if key in cp.PRESETS else cp.CUSTOM

    def _preset_sent_value(self, key):
        p = cp.get(key)
        return self.settings.value(SETTINGS_PRESET_SENT_PREFIX + key,
                                   p.get("sent_default", ""), type=str)

    def _remember_fixed_sent(self, key=None):
        """Keep the operator's own fixed exchange (CQ zone, power…) per preset;
        for a serial + fixed part preset (RSGB 1.8 MHz: 001 NL) the part after
        the serial."""
        key = key or self.contest_preset()
        sent = cp.get(key).get("sent")
        text = self.exch_sent_edit.text().strip().upper()
        if sent == cp.SENT_SERIAL_FIXED:
            if text:     # "001" alone = nothing after the serial (e.g. non-UK)
                self.settings.setValue(SETTINGS_PRESET_SENT_PREFIX + key,
                                       " ".join(text.split()[1:]))
        elif sent == "fixed" and text:
            self.settings.setValue(SETTINGS_PRESET_SENT_PREFIX + key, text)

    def _on_preset_changed(self, _index=None):
        prev = getattr(self, "_shown_preset", cp.CUSTOM)
        prev_sent = cp.get(prev).get("sent")
        if prev_sent == "fixed" and not self.exch_auto_check.isChecked():
            text = self.exch_sent_edit.text().strip().upper()   # keep the old preset's
            if text:
                self.settings.setValue(SETTINGS_PRESET_SENT_PREFIX + prev, text)
        elif prev_sent == cp.SENT_SERIAL_FIXED:
            self._remember_fixed_sent(prev)
        self.settings.setValue(SETTINGS_CONTEST_PRESET_KEY, self.contest_preset())
        self._apply_preset()
        self._refresh_contest_window()        # the preset's duration sets the end

    def preset_popup_text_width(self):
        """Width in pixels of the longest preset name in the drop-down list."""
        fm = self.contest_preset_combo.view().fontMetrics()
        combo = self.contest_preset_combo
        return max(fm.horizontalAdvance(combo.itemText(i)) for i in range(combo.count()))

    def _fit_preset_popup(self):
        """Make the drop-down list wide enough to show every preset name in
        full (it may be wider than the closed picker)."""
        view = self.contest_preset_combo.view()
        scroll = view.style().pixelMetric(view.style().PM_ScrollBarExtent)
        width = self.preset_popup_text_width() + scroll + 2 * view.frameWidth() + 24
        view.setMinimumWidth(width)
        self.contest_preset_combo.setProperty("popupMinimumWidth", width)

    def _update_preset_tooltip(self, key):
        general = ("Sets Exch Sent, the received-exchange check, the dupe rule and the "
                   "Cabrillo contest name. Custom / none leaves your own settings alone.")
        self.contest_preset_combo.setToolTip(f"{cp.get(key)['label']}\n\n{general}")

    def _apply_preset(self, initial=False):
        """Put the chosen preset into the Quick Log exchange fields and the
        dupe rule.  On start-up (*initial*) only hints and the fixed exchange
        are restored, so a rule changed by hand stays as it was."""
        key = self.contest_preset()
        p = cp.get(key)
        self._shown_preset = key
        self._update_preset_tooltip(key)
        if cp.is_custom(key):
            self.exch_sent_edit.setPlaceholderText(EXCH_SENT_PLACEHOLDER)
            self.exch_rcvd_edit.setPlaceholderText(EXCH_RCVD_PLACEHOLDER)
            self.contest_preset_info.setText("")
            self.contest_preset_info.setVisible(False)
            return
        self.exch_sent_edit.setPlaceholderText(p.get("sent_hint", EXCH_SENT_PLACEHOLDER))
        self.exch_rcvd_edit.setPlaceholderText(p.get("rcvd_hint", EXCH_RCVD_PLACEHOLDER))
        info = f"{p['label']}: {p.get('summary', '')}"     # full name, word-wrapped
        if p.get("contest"):
            info += f" Cabrillo: {p['contest']}."
        self.contest_preset_info.setText(info)
        self.contest_preset_info.setVisible(True)
        if p["sent"] == "fixed":
            if not initial or not self.exch_auto_check.isChecked():
                self.exch_auto_check.setChecked(False)
                self.exch_sent_edit.setText(self._preset_sent_value(key))
        elif not initial:
            if self.exch_auto_check.isChecked():
                self._refresh_serial()
            else:
                self.exch_auto_check.setChecked(True)   # fills in the serial
        if not initial and p.get("rule") in lu.DUPE_RULE_KEYS:
            self.contest_rule_combo.setCurrentIndex(lu.DUPE_RULE_KEYS.index(p["rule"]))

    def _on_contest_toggled(self, on):
        if on:   # a new contest starts now (adjust the start if joining late)
            self.contest_start_edit.blockSignals(True)
            self.contest_start_edit.setDateTime(QDateTime.currentDateTimeUtc())
            self.contest_start_edit.blockSignals(False)
        self._update_contest_widgets()
        self._on_contest_settings_changed()

    def _refresh_serial(self):
        """Auto serial: put the next serial number in Exch Sent (followed by
        the preset's remembered fixed part, e.g. '004 NL', where it has one)."""
        if self.is_contest_on() and self.exch_auto_check.isChecked():
            key = self.contest_preset()
            both = cp.get(key).get("sent") == cp.SENT_SERIAL_FIXED
            text = lu.next_serial(self._all_records(), self.contest_start_utc(),
                                  leading=both)
            if both:
                text = " ".join([text] + self._preset_sent_value(key).split())
            self.exch_sent_edit.setText(text)

    def _all_records(self):
        if self._log_index is None:
            self.refresh_log()
        return self.log_model.records

    def _on_auto_serial_toggled(self, on):
        self.settings.setValue(SETTINGS_CONTEST_SERIAL_KEY, bool(on))
        if on:
            self._refresh_serial()

    # -- Cabrillo export ------------------------------------------------------

    def _cabrillo_defaults(self):
        """Header values for the export dialog: remembered values, with the
        grid from the Home QTH and the categories' first choices as defaults."""
        values = {}
        for tag in [t for t, _l, _x in CAB_TEXT_FIELDS]:
            values[tag] = self.settings.value(SETTINGS_CABRILLO_PREFIX + tag, "", type=str)
        for tag, default in cab.CATEGORY_DEFAULTS.items():
            key = SETTINGS_CABRILLO_PREFIX + tag
            values[tag] = (self.settings.value(key, default, type=str)
                           if self.settings.contains(key) else default)
        coords = parse_location(self.home_qth_edit.text().strip())
        if coords is not None:
            qth = self.home_qth_edit.text().strip().upper()
            values["GRID-LOCATOR"] = (qth if maidenhead_to_latlon(qth) is not None
                                      else latlon_to_maidenhead(*coords)[:6])
        p = cp.get(self.contest_preset())          # a preset names the contest
        if p.get("contest"):
            values["CONTEST"] = p["contest"]
        values.update(p.get("categories", {}))
        return values

    def _cabrillo_iota_defaults(self):
        """Starting values for the export dialog's IOTA group (RSGB IOTA
        preset only, else None): remembered values; the reference comes from
        the preset's own fixed exchange (001 EU-005) when one is set."""
        if self.contest_preset() != IOTA_PRESET:
            return None
        v = {}
        for key, default in cab.IOTA_DEFAULTS.items():
            full = SETTINGS_CABRILLO_IOTA_PREFIX + key
            if self.settings.contains(full):
                v[key] = self.settings.value(full, default,
                                             type=bool if key == "newcomer" else str)
        if self.is_contest_on():
            self._remember_fixed_sent(IOTA_PRESET)      # Exch Sent as now typed
        fixed = self._preset_sent_value(IOTA_PRESET).strip().upper()
        if fixed and cp.check_iota_ref(fixed) is None:
            v["reference"] = fixed
            if "location" not in v:
                v["location"] = "NON-DXPEDITION"
        return cab.normalise_iota(v)

    def _save_cabrillo_iota(self, iota):
        for key, value in (iota or {}).items():
            self.settings.setValue(SETTINGS_CABRILLO_IOTA_PREFIX + key, value)

    def _save_cabrillo_settings(self, header, path):
        for tag, value in header.items():
            self.settings.setValue(SETTINGS_CABRILLO_PREFIX + tag, value or "")
        if path:
            self.settings.setValue(SETTINGS_CABRILLO_DIR_KEY, os.path.dirname(path))

    def _cabrillo_default_path(self, header):
        folder = self.settings.value(SETTINGS_CABRILLO_DIR_KEY, "", type=str)
        if not folder or not os.path.isdir(folder):
            folder = os.path.expanduser("~")
        parts = [cab.clean_call(header.get("CALLSIGN", "")).replace("/", "-"),
                 cab.to_ascii(header.get("CONTEST", ""))[0].upper().replace(" ", "-")]
        name = "_".join(p for p in parts if p) or "contest"
        return os.path.join(folder, name + ".log")

    def export_cabrillo(self):
        """Log tab → Export Cabrillo…: dialog, then write the log and dupe sheet."""
        if self.is_import_running():
            self.log_status.setText(self._busy_msg("exporting a Cabrillo log"))
            return None
        records = self._all_records()
        values = self._cabrillo_defaults()
        key = self.contest_preset()
        preset_duration = cp.duration_minutes(key) or 0
        duration = self._cabrillo_duration(key)
        start, end, basis = self._cabrillo_period_defaults(records, duration)
        rule = self.contest_rule()

        def count(s, e):
            split = cab.period_split(records, s, e)
            return (len(split.inside), len(cab.dupe_entries(split.inside, rule)),
                    len(split.outside) + len(split.no_time),
                    len(cab.missing_exchange(split.inside)),
                    len(cab.missing_tx(split.inside)))

        dlg = CabrilloExportDialog(self, values, start, end,
                                   self.contest_rule_combo.currentText(),
                                   self._cabrillo_default_path(values), count,
                                   iota=self._cabrillo_iota_defaults(),
                                   duration=duration, preset_duration=preset_duration,
                                   exchange_expected=not cp.is_custom(key))
        if dlg.exec_() != CabrilloExportDialog.Accepted:
            return None
        v = dlg.values()
        self._save_cabrillo_settings(v["header"], v["path"])
        self.sync_entry_from_settings()       # categories may have changed the entry
        self._save_cabrillo_iota(v.get("iota"))
        self._save_cabrillo_period(v, basis, key)
        self._refresh_contest_window()        # the duration may have changed
        return self.write_cabrillo(v)

    def _cabrillo_duration(self, key):
        """Duration (minutes) for the dialog: the one last used with this
        preset, else the preset's nominal duration, else 0 (not set)."""
        full = SETTINGS_CABRILLO_DURATION_PREFIX + key
        if self.settings.contains(full):
            return max(0, self.settings.value(full, 0, type=int))
        return cp.duration_minutes(key) or 0

    def _cabrillo_period_defaults(self, records, duration,
                                  prefix=SETTINGS_CABRILLO_PERIOD_PREFIX):
        """(start, end, basis) for the dialog: QDateTime start/end (UTC) and
        the default start text they are based on.  The last period used is
        offered again while the default start is unchanged (same contest);
        otherwise cab.default_period: contest start, then the latest day with
        exchange data, then the last 24 hours.  *prefix*: settings group of
        the remembered period (Cabrillo or ADIF export)."""
        now = QDateTime.currentDateTimeUtc()
        now = now.addSecs(60 - now.time().second())      # include this minute
        now_py = datetime.fromtimestamp(now.toSecsSinceEpoch(), timezone.utc)
        contest_start = (self.contest_start_utc()
                         if self.is_contest_on()
                         or self.settings.contains(SETTINGS_CONTEST_START_KEY) else None)
        s, e, _reason = cab.default_period(records, contest_start, now_py, duration,
                                           contest_on=self.is_contest_on())
        basis = (s, e)
        st = self.settings
        if st.value(prefix + "basis", "", type=str) == s:
            old_e = st.value(prefix + "end", "", type=str)
            # an end left at its default (e.g. "now") follows the new default
            if old_e and old_e != st.value(prefix + "default_end", "", type=str):
                e = old_e
            s = st.value(prefix + "start", s, type=str) or s

        def qdt(text):
            d = QDateTime.fromString(text[:16] + ":00Z", Qt.ISODate)
            d.setTimeSpec(Qt.UTC)
            return d
        start, end = qdt(s), qdt(e)
        if not start.isValid() or not end.isValid():
            return self.contest_start_edit.dateTime().toUTC(), now, basis
        if e == cab.iso_utc(now_py):
            end = now                    # keep the seconds-free "now + 1 minute"
        return start, end, basis

    def _save_cabrillo_period(self, v, basis, key, prefix=SETTINGS_CABRILLO_PERIOD_PREFIX):
        self.settings.setValue(prefix + "start", v["start_utc"])
        self.settings.setValue(prefix + "end", v["end_utc"])
        self.settings.setValue(prefix + "basis", basis[0])
        self.settings.setValue(prefix + "default_end", cab.iso_utc(cab.parse_utc(basis[1])))
        if "duration" in v:
            self.settings.setValue(SETTINGS_CABRILLO_DURATION_PREFIX + key,
                                   int(v["duration"] or 0))

    def write_cabrillo(self, v):
        """Write the Cabrillo log and dupe sheet for dialog values *v* and
        show the summary.  Returns the ExportResult (None if nothing written)."""
        title = "GridSpot — Cabrillo export"
        records = self._all_records()
        rule = self.contest_rule()
        p = cp.get(self.contest_preset())          # custom: v0.2.9 layout
        result = cab.build_log(records, v["header"], v["start_utc"], v["end_utc"], rule,
                               v["leave_out_dupes"], f"GridSpot {_plugin_version()}",
                               exch_tokens=p.get("exch_tokens", 1),
                               mode_codes=p.get("mode_codes"),
                               exch_pad=p.get("exch_pad", "-"),
                               iota=(v.get("iota") if self.contest_preset() == IOTA_PRESET
                                     else None))
        period = cab.fmt_period(v["start_utc"], v["end_utc"])
        if result.period_count == 0:
            QMessageBox.warning(self, title, f"No QSOs in the period {period}: "
                                "nothing was written.")
            return None
        path = v["path"]
        sheet_path = cab.dupe_sheet_path(path)
        sheet = cab.build_dupe_sheet(records, v["header"], v["start_utc"], v["end_utc"],
                                     rule)
        try:
            with open(path, "w", encoding="ascii", newline="") as fh:
                fh.write(result.text)
            with open(sheet_path, "w", encoding="ascii", errors="replace",
                      newline="") as fh:
                fh.write(sheet)
        except OSError as exc:
            QMessageBox.critical(self, title, f"Could not write the Cabrillo log: {exc}")
            return None

        bands = " · ".join(f"{b} {n}" for b, n in sorted(
            result.per_band.items(), key=lambda kv: cab.band_sort_key(kv[0])))
        if result.dupes and v["leave_out_dupes"]:
            dupe_text = f"{result.dupes} dupe{'s' if result.dupes != 1 else ''} left out"
        elif result.dupes:
            dupe_text = (f"{result.dupes} dupe{'s' if result.dupes != 1 else ''} included; "
                         "the organisers remove them")
        else:
            dupe_text = "no dupes"
        lines = [f"Wrote {result.written} QSO{'' if result.written == 1 else 's'} "
                 f"({dupe_text}) for {period}.",
                 f"Per band: {bands}",
                 "", "Files:", f"  {path}", f"  {sheet_path}"]
        if result.warnings:
            lines += ["", "Warnings:"] + [f"  • {w}" for w in result.warnings]
        text = "\n".join(lines)
        self.log_status.setText(f"✔ Cabrillo log written: {os.path.basename(path)} "
                                f"({result.written} QSOs).")
        (QMessageBox.warning if result.warnings else QMessageBox.information)(
            self, title, text)
        return result

    def _set_contest_start_now(self):
        self.contest_start_edit.setDateTime(QDateTime.currentDateTimeUtc())

    def _update_contest_widgets(self):
        on = self.is_contest_on()
        for w in (self.contest_start_edit, self.contest_now_btn, self.contest_end_label,
                  self.contest_rule_combo, self.log_dupes_check):
            w.setEnabled(on)
        for w in self._exch_widgets:
            w.setVisible(on)
        self._update_tx_widgets()
        if not on and self.log_dupes_check.isChecked():
            self.log_dupes_check.blockSignals(True)
            self.log_dupes_check.setChecked(False)
            self.log_dupes_check.blockSignals(False)

    def _on_contest_settings_changed(self, *_args):
        self.settings.setValue(SETTINGS_CONTEST_ON_KEY, self.is_contest_on())
        self.settings.setValue(SETTINGS_CONTEST_START_KEY,
                               self.contest_start_edit.dateTime().toUTC()
                               .toString(Qt.ISODate))
        self.settings.setValue(SETTINGS_CONTEST_RULE_KEY, self.contest_rule())
        if self.is_contest_on():
            self._refresh_serial()   # reads the log the first time
        self._refresh_contest_window()

    def _refresh_contest_window(self):
        """Start, end or duration changed: end label, dupes and markers."""
        self._update_contest_end_label()
        if self._log_index is None:
            return               # nothing read yet: the first look-up computes dupes
        self.log_model.set_dupes(self._contest_dupes())
        self.apply_log_filter()
        self.update_worked_indicator()
        self._refresh_spot_worked_markers()   # contest mode: start to end

    def _on_tab_changed(self, index):
        if self.tabs.tabText(index) == "Log" and self._log_index is None:
            self.refresh_log()

    def _on_log_row_changed(self, current, _previous):
        """Selecting a QSO in the Log tab selects it on the map and pans there."""
        rec = self.log_model.record_at(current.row()) if current.isValid() else None
        if rec is None:
            return
        layer = self.qso_layer if _layer_alive(self.qso_layer) else self._ensure_qso_layer()
        if layer is not None and rec.fid is not None:
            layer.selectByIds([rec.fid])
        if rec.lon is None:
            return
        try:
            canvas = self.iface.mapCanvas()
            xf = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                        canvas.mapSettings().destinationCrs(),
                                        QgsProject.instance())
            canvas.setCenter(xf.transform(QgsPointXY(rec.lon, rec.lat)))
            canvas.refresh()
        except (TypeError, QgsCsException, RuntimeError):
            pass   # no usable canvas (tests) or point outside the map CRS

    def _refresh_spot_worked_markers(self):
        """Live Spots: 'Worked' column and callsign colour for each row."""
        table = self.spots_table
        if table.rowCount() == 0:
            return
        index = self.log_index()
        # contest mode: only QSOs in the contest (start to end) count as
        # worked; once the contest is over, the whole log again
        live = self.is_contest_on() and not self.contest_over()
        since = self.contest_start_utc() if live else None
        end = self.contest_end_utc() if live else None
        for r in range(table.rowCount()):
            call_item, freq_item = table.item(r, 0), table.item(r, 1)
            if call_item is None:
                continue
            band = freq_khz_to_band(freq_item.text() if freq_item else "")
            status = index.spot_status(call_item.text(), band, since, end)
            item = table.item(r, SPOT_WORKED_COL)
            if item is None:
                item = QTableWidgetItem()
                table.setItem(r, SPOT_WORKED_COL, item)
            item.setText(SPOT_WORKED_TEXT[status])
            item.setData(Qt.UserRole, status)
            colour = SPOT_WORKED_COLOUR[status]
            for it in (call_item, item):
                it.setData(Qt.BackgroundRole, colour)   # None = normal background
                it.setData(Qt.ForegroundRole,
                           QColor("#000000") if colour is not None else None)

    # -----------------------------------------------------------------------
    # Beam heading readout (live, as you type the grid)
    # -----------------------------------------------------------------------

    def _on_freq_changed(self, text):
        """Auto-select the band that matches the typed frequency (kHz)."""
        band = freq_khz_to_band(text)
        if band in BANDS:
            self.band_combo.setCurrentText(band)

    def _bearing_and_distance(self, home_pt, target_pt):
        """Return (short_path_deg, long_path_deg, distance_km) on WGS84."""
        az_rad = self.distance_area.bearing(home_pt, target_pt)
        sp_deg = round((math.degrees(az_rad) + 360.0) % 360.0, 1)
        lp_deg = round((sp_deg + 180.0) % 360.0, 1)
        dist_km = round(self.distance_area.measureLine(home_pt, target_pt) / 1000.0, 1)
        return sp_deg, lp_deg, dist_km

    def _update_beam_readout(self):
        home_pt = self._get_home_point()
        target_coords = maidenhead_to_latlon(self.grid_edit.text())
        if home_pt is None:
            self.beam_label.setText("— (no Home QTH)")
            return
        if target_coords is None:
            self.beam_label.setText("—")
            return
        lat, lon = target_coords
        sp, lp, dist = self._bearing_and_distance(home_pt, QgsPointXY(lon, lat))
        self.beam_label.setText(
            f"SP {sp:05.1f}°  |  LP {lp:05.1f}°  |  {dist:,.0f} km"
        )

    # -----------------------------------------------------------------------
    # ADIF Import / Export
    # -----------------------------------------------------------------------

    def import_adif(self):
        """Ask for an ADIF file and import it in the background (AdifImportTask)."""
        if self.is_import_running():
            self.log_status.setText(self._busy_msg("starting an import"))
            return
        path, _ = QFileDialog.getOpenFileName(
            self, "Import ADIF Log", "",
            "ADIF Files (*.adi *.adif);;All Files (*)"
        )
        if not path:
            return

        try:
            # Bytes in: ADIF field lengths are byte counts, and many Windows
            # loggers write cp1252 rather than UTF-8 — parse_adif handles both.
            # Reading is quick; parsing happens in the task.
            with open(path, "rb") as fh:
                data = fh.read()
        except OSError as exc:
            self.log_status.setText(f"❌ Could not read file: {exc}")
            return

        layer = self._ensure_qso_layer()
        if layer is None or not layer.isValid():
            self.log_status.setText("❌ Could not open QSO GeoPackage layer.")
            return
        parts = QgsProviderRegistry.instance().decodeUri("ogr", layer.source())
        gpkg_path = parts.get("path")
        layer_name = parts.get("layerName") or "qso_log"
        if not gpkg_path or layer.isEditable():
            self.log_status.setText(
                "❌ The QSO Log layer is in edit mode — save or discard your edits first."
                if layer.isEditable() else "❌ Could not locate the QSO GeoPackage file."
            )
            return

        home_pt = self._get_home_point()
        # Existing arcs are unchanged, so only add arcs for the new QSOs —
        # unless the paths layer doesn't exist yet, then build it fully.
        full = not (_layer_alive(self.paths_layer) or _find_role_layer("paths"))
        task = AdifImportTask(data, gpkg_path, layer_name,
                              QgsPointXY(home_pt) if home_pt is not None else None,
                              full, self.distance_area, self._on_import_finished)
        self._import_task = task
        _ACTIVE_TASKS.add(task)
        self._set_import_busy(True, os.path.basename(path))
        QgsApplication.taskManager().addTask(task)

    def is_import_running(self):
        """True while a background task (ADIF import or path rebuild) runs."""
        return self._import_task is not None

    is_task_running = is_import_running

    def is_rebuild_running(self):
        return getattr(self._import_task, "kind", None) == "rebuild"

    def cancel_import(self):
        """Cancel the running background task (import or rebuild)."""
        task = self._import_task
        if task is not None:
            self.log_status.setText("Cancelling path rebuild…" if task.kind == "rebuild"
                                    else "Cancelling ADIF import…")
            task.cancel()

    cancel_task = cancel_import

    def _set_import_busy(self, busy, filename="", kind="import"):
        self.import_adif_btn.setEnabled(not busy)
        self.save_qth_btn.setEnabled(not busy)
        self.import_row.setVisible(busy)
        self.import_cancel_btn.setEnabled(busy)
        if busy:
            self.import_progress.setValue(0)
            if kind == "rebuild":
                self.import_progress.setFormat("Rebuilding paths… %p%")
                self.import_cancel_btn.setText("Cancel rebuild")
                self.import_cancel_btn.setToolTip(
                    "Stop the rebuild — the paths on the map are left unchanged")
            else:
                self.import_progress.setFormat("Importing ADIF… %p%")
                self.import_cancel_btn.setText("Cancel import")
                self.import_cancel_btn.setToolTip(
                    "Stop the ADIF import — nothing is saved "
                    "unless the QSOs were already written")
                self.log_status.setText(f"⏳ Importing {filename} in the background…")
            self.import_poll_timer.start()
        else:
            self.import_poll_timer.stop()

    def _update_import_progress(self):
        task = self._import_task
        if task is None:
            return
        self.import_progress.setValue(int(task.progress()))
        if not task.isCanceled():
            self.log_status.setText(f"⏳ {task.phase}… {int(task.progress())}%")

    def _on_import_finished(self, task):
        """Main thread: apply the results of a finished AdifImportTask."""
        if task is not self._import_task:
            return
        self._import_task = None
        self._set_import_busy(False)

        if task.cancelled:
            self.log_status.setText("Import cancelled — nothing saved.")
            return
        if task.error and not task.imported:
            self.log_status.setText(f"❌ Import failed — nothing saved ({task.error}).")
            return

        home_pt = self._get_home_point()
        if task.imported:
            layer = self._ensure_qso_layer()
            if layer is not None:
                layer.reload()          # rows were written by the task's own connection
                layer.updateExtents()
                layer.triggerRepaint()
            if task.path_feats is not None and home_pt is not None:
                paths_layer = self._ensure_paths_layer()
                pr = paths_layer.dataProvider()
                if task.full_rebuild:
                    pr.truncate()
                if task.path_feats:
                    pr.addFeatures(task.path_feats)
                paths_layer.updateExtents()
                paths_layer.triggerRepaint()
            self.refresh_log()          # Log tab, worked-before and dupes

        msg = (f"✔ Imported {task.imported} QSOs "
               f"({task.duplicates} duplicates skipped, "
               f"{task.skipped} skipped — missing callsign or grid).")
        if home_pt is None:
            msg += " No beam paths drawn: set your Home QTH, then Save & Rebuild."
        elif task.paths_cancelled:
            msg += " Path drawing cancelled — use Save & Rebuild to draw them."
        elif task.error:
            msg += f" ❌ Paths not drawn ({task.error}) — use Save & Rebuild."
        self.log_status.setText(msg)

    def _stop_import_task(self, timeout_ms=15_000):
        """Cancel a running import or rebuild and wait for its worker
        (cleanup/unload).  A rebuild never changes the paths layer here.

        Before the commit the task rolls back, so nothing is saved; if it is
        already past the commit the QSOs stay saved (paths are redrawn by
        Save & Rebuild or the next start).
        """
        task, self._import_task = self._import_task, None
        self.import_poll_timer.stop()
        if task is None:
            return
        task.callback = None          # do not call back into this widget
        task.cancel()
        try:
            task.waitForFinished(timeout_ms)
        except RuntimeError:
            pass

    def adif_default_scope(self):
        """"period" in contest mode or with a contest preset that has a
        duration (as the Cabrillo dialog pre-fills it); else "whole"."""
        key = self.contest_preset()
        if self.is_contest_on() or (not cp.is_custom(key) and cp.duration_minutes(key)):
            return "period"
        return "whole"

    def export_adif(self):
        """Log tab → Export ADIF…: choose the whole log or a period (UTC),
        then the file.  Returns the number of QSOs written (None if none)."""
        layer = self._ensure_qso_layer()
        if layer is None or not layer.isValid():
            self.log_status.setText("❌ No QSO layer to export.")
            return None

        names = ["callsign", "utc_datetime", "freq_khz", "band", "mode",
                 "rst_sent", "rst_rcvd", "grid", "comment"]
        names += [n for n in QSO_EXCH_FIELDS + [QSO_TX_FIELD]
                  if layer.fields().indexFromName(n) >= 0]
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        records = [
            {n: _text(f[n]) for n in names}   # NULL → "" (never "NULL" in ADIF)
            for f in layer.getFeatures(request)
        ]

        # Period defaults exactly as the Cabrillo dialog (contest start and
        # preset duration first), remembered separately for ADIF.
        key = self.contest_preset()
        duration = self._cabrillo_duration(key)
        start, end, basis = self._cabrillo_period_defaults(
            self._all_records(), duration, prefix=SETTINGS_ADIF_PERIOD_PREFIX)

        def count(s, e):
            inside, left_out = cab.period_split_dicts(records, s, e)
            return len(inside), len(left_out)

        dlg = AdifExportDialog(self, start, end, len(records), count,
                               scope=self.adif_default_scope(), duration=duration,
                               preset_duration=cp.duration_minutes(key) or 0)
        if dlg.exec_() != AdifExportDialog.Accepted:
            return None
        v = dlg.values()
        period = v["scope"] == "period"
        left_out = []
        if period:
            self._save_cabrillo_period(v, basis, key, prefix=SETTINGS_ADIF_PERIOD_PREFIX)
            self._refresh_contest_window()    # the duration may have changed
            records, left_out = cab.period_split_dicts(records, v["start_utc"], v["end_utc"])
            if not records:
                self.log_status.setText(
                    "No QSOs in the period " + cab.fmt_period(v["start_utc"], v["end_utc"])
                    + ": nothing was written.")
                return None

        path, _ = QFileDialog.getSaveFileName(
            self, "Export ADIF Log", "gridspot_export.adi",
            "ADIF Files (*.adi *.adif)"
        )
        if not path:
            return None

        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(format_adif(records))
        except OSError as exc:
            self.log_status.setText(f"❌ Could not write ADIF: {exc}")
            return None
        msg = f"✔ Exported {len(records)} QSOs to {os.path.basename(path)}."
        if period:
            msg = (f"✔ Exported {len(records)} QSOs to {os.path.basename(path)} "
                   f"({cab.fmt_period(v['start_utc'], v['end_utc'])}; "
                   f"{len(left_out)} left out).")
        self.log_status.setText(msg)
        return len(records)

    # -----------------------------------------------------------------------
    # AEQD Projection toggle
    # -----------------------------------------------------------------------

    def toggle_aeqd_projection(self, enabled):
        project = QgsProject.instance()
        if enabled:
            qth = self.home_qth_edit.text().strip().upper()
            coords = parse_location(qth)
            if coords is None:
                self.log_status.setText("❌ Set a valid Home QTH before enabling AEQD.")
                self.aeqd_btn.blockSignals(True)
                self.aeqd_btn.setChecked(False)
                self.aeqd_btn.blockSignals(False)
                return

            if self._previous_crs is None:
                self._previous_crs = project.crs()

            lat, lon = coords
            proj_str = (
                f"+proj=aeqd +lat_0={lat:.6f} +lon_0={lon:.6f} "
                "+x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"
            )
            aeqd_crs = QgsCoordinateReferenceSystem.fromProj(proj_str)
            if not aeqd_crs.isValid():
                self.log_status.setText("❌ Failed to create AEQD CRS.")
                return

            project.setCrs(aeqd_crs)
            self.iface.mapCanvas().refresh()
            self.aeqd_btn.setText("Restore CRS")
            self.log_status.setText(
                f"✔ AEQD centred on {qth} ({lat:.2f}°, {lon:.2f}°)."
            )
        else:
            restore = self._previous_crs or QgsCoordinateReferenceSystem("EPSG:4326")
            project.setCrs(restore)
            self._previous_crs = None
            self.iface.mapCanvas().refresh()
            self.aeqd_btn.setText("AEQD Projection")
            self.log_status.setText(
                f"✔ Restored CRS: {restore.authid() or 'custom'}."
            )

    # -----------------------------------------------------------------------
    # Distance rings
    # -----------------------------------------------------------------------

    def _build_geodesic_ring_parts(self, home_pt, radius_km, step_deg=2):
        """Return MultiPolyline parts for a geodesic circle, split at antimeridian."""
        radius_m = radius_km * 1000.0
        parts = []
        current = []
        prev_pt = None

        for deg in range(0, 360 + step_deg, step_deg):
            az_rad = math.radians(deg % 360)
            pt = self.distance_area.computeSpheroidProject(home_pt, radius_m, az_rad)
            if prev_pt is not None and abs(pt.x() - prev_pt.x()) > 180.0:
                if len(current) >= 2:
                    parts.append(current)
                current = [pt]
            else:
                current.append(pt)
            prev_pt = pt

        if len(current) >= 2:
            parts.append(current)
        return parts

    def rebuild_distance_rings(self):
        home_pt = self._get_home_point()
        if home_pt is None:
            return 0

        layer = self._ensure_rings_layer()
        pr = layer.dataProvider()
        pr.truncate()

        features = []
        for km in DISTANCE_RINGS_KM:
            parts = self._build_geodesic_ring_parts(home_pt, km)
            if not parts:
                continue
            feat = QgsFeature(layer.fields())
            feat.setGeometry(QgsGeometry.fromMultiPolylineXY(parts))
            feat.setAttributes([km, f"{km:,} km"])
            features.append(feat)

        if features:
            pr.addFeatures(features)
        layer.updateExtents()
        layer.triggerRepaint()
        return len(features)

    def toggle_distance_rings(self, enabled):
        if enabled:
            qth = self.home_qth_edit.text().strip().upper()
            if parse_location(qth) is None:
                self.log_status.setText(
                    "❌ Set a valid Home QTH before showing distance rings."
                )
                self.rings_btn.blockSignals(True)
                self.rings_btn.setChecked(False)
                self.rings_btn.blockSignals(False)
                return
            count = self.rebuild_distance_rings()
            root = QgsProject.instance().layerTreeRoot()
            node = root.findLayer(self.rings_layer.id())
            if node:
                node.setItemVisibilityChecked(True)
            self.log_status.setText(
                f"✔ Showing {count} geodesic distance rings from {qth}."
            )
        else:
            if _layer_alive(self.rings_layer):
                root = QgsProject.instance().layerTreeRoot()
                node = root.findLayer(self.rings_layer.id())
                if node:
                    node.setItemVisibilityChecked(False)
                self.iface.mapCanvas().refresh()
            self.log_status.setText("Distance rings hidden.")

    # -----------------------------------------------------------------------
    # Highlight beam (selected spot → Home QTH)
    # -----------------------------------------------------------------------

    def _clear_highlight_beam(self):
        if _layer_alive(self.highlight_layer):
            self.highlight_layer.dataProvider().truncate()
            self.highlight_layer.triggerRepaint()

    def _highlight_beam_to(self, target_pt, callsign):
        home_pt = self._get_home_point()
        if home_pt is None:
            return

        layer = self._ensure_highlight_layer()
        pr = layer.dataProvider()
        pr.truncate()

        parts = self.distance_area.geodesicLine(home_pt, target_pt, 250_000, True)
        if not parts:
            layer.triggerRepaint()
            return

        sp, lp, dist = self._bearing_and_distance(home_pt, target_pt)
        label = f"{callsign}  •  SP {sp:05.1f}°  |  {dist:,.0f} km"

        feat = QgsFeature(layer.fields())
        feat.setGeometry(QgsGeometry.fromMultiPolylineXY(parts))
        feat.setAttributes([callsign, sp, lp, dist, label])
        pr.addFeature(feat)
        layer.updateExtents()
        layer.triggerRepaint()

    def on_spot_selection_changed(self):
        row = self.spots_table.currentRow()
        if row < 0:
            self._clear_highlight_beam()
            return

        call_item = self.spots_table.item(row, 0)
        if call_item is None:
            return

        call = call_item.text()
        coords = call_item.data(Qt.UserRole)  # (lat, lon) stored at log time

        if coords is None:
            grid_item = self.spots_table.item(row, 3)
            coords = maidenhead_to_latlon(grid_item.text()) if grid_item else None

        if coords is None:
            self._clear_highlight_beam()
            return

        lat, lon = coords
        self._highlight_beam_to(QgsPointXY(lon, lat), call)

    # -----------------------------------------------------------------------
    # Live Spots — POTA, WWFF and Spothole (SOTA / DX cluster / xOTA / RBN)
    # -----------------------------------------------------------------------

    @property
    def _active_reply(self):
        """Any in-flight spot request (None when idle)."""
        return next(iter(self._replies.values()), None)

    def enabled_sources(self):
        return list(self._enabled_sources)

    def set_enabled_sources(self, keys):
        """Enable exactly *keys* (updates the checkboxes, settings and map)."""
        keys = ss.parse_source_keys(list(keys))
        for k, cb in self.source_checks.items():
            cb.blockSignals(True)
            cb.setChecked(k in keys)
            cb.blockSignals(False)
        self._on_source_toggled()

    def _on_source_toggled(self, _checked=None):
        before = set(self._enabled_sources)
        self._enabled_sources = [k for k in ss.SOURCE_KEYS if self.source_checks[k].isChecked()]
        self.settings.setValue(SETTINGS_SOURCES_KEY, ",".join(self._enabled_sources))
        # Redraw from cache straight away (hides switched-off sources) ...
        self._render_spots()
        # ... and fetch any source that was just switched on.
        added = set(self._enabled_sources) - before
        if added and (self.auto_btn.isChecked() or any(self._feed_spots.values())):
            self.fetch_spots(only_feeds=ss.feeds_for(added))

    def toggle_auto_refresh(self, enabled):
        if enabled:
            self.auto_btn.setText("Stop Auto (60s)")
            self.refresh_timer.start()
            self.fetch_spots()
        else:
            self.auto_btn.setText("Start Auto (60s)")
            self.refresh_timer.stop()
        self._set_spots_status(self._spots_status_base)

    # -- pause while hidden -------------------------------------------------
    PAUSED_NOTE = "⏸ Auto-refresh paused"

    @property
    def refresh_paused(self):
        """True while the panel is closed, tabbed behind another dock or
        QGIS is minimised: no spot requests are made then."""
        return self._panel_hidden or self._app_minimised

    def _on_refresh_tick(self):
        if not self.refresh_paused:
            self.fetch_spots()

    def _on_panel_visibility_changed(self, visible):
        self._set_refresh_paused(hidden=not visible)

    def eventFilter(self, obj, event):
        if obj is self._main_window and event.type() == QEvent.WindowStateChange:
            self._set_refresh_paused(
                minimised=bool(obj.windowState() & Qt.WindowMinimized))
        return super().eventFilter(obj, event)

    def _set_refresh_paused(self, hidden=None, minimised=None):
        was = self.refresh_paused
        if hidden is not None:
            self._panel_hidden = hidden
        if minimised is not None:
            self._app_minimised = minimised
        now = self.refresh_paused
        if was == now:
            return
        # In-flight replies are left to finish (at most SPOTS_TIMEOUT_MS):
        # aborting would record them as failures and reset the Spothole throttle.
        if not now and self.auto_btn.isChecked():
            age = (None if self._spots_fetched_at is None
                   else time.monotonic() - self._spots_fetched_at)
            if age is None or age * 1000 >= self.refresh_timer.interval():
                self.fetch_spots()     # stale: refresh once now (throttle still applies)
                return
        self._set_spots_status(self._spots_status_base)

    def _set_spots_status(self, text):
        """Show *text* in the Live Spots status line, with the paused note
        on top while auto-refresh is paused."""
        self._spots_status_base = text
        if self.refresh_paused and self.auto_btn.isChecked():
            why = ("the GridSpot panel is hidden" if self._panel_hidden
                   else "QGIS is minimised")
            text = f"{self.PAUSED_NOTE} while {why} — resumes when it is shown.\n{text}"
        self.spots_status.setText(text)

    def _feed_url(self, feed, providers=()):
        if feed == "pota":
            return QUrl(POTA_SPOTS_URL)
        if feed == "wwff":
            return QUrl(WWFF_SPOTS_URL)
        url = QUrl(SPOTHOLE_SPOTS_URL)
        if url.scheme() in ("http", "https"):
            url.setQuery(QUrlQuery(ss.spothole_query(providers)))
        return url

    def fetch_spots(self, _checked=False, only_feeds=None):
        """Request every enabled feed (or just *only_feeds*) in parallel."""
        if self._replies:
            return  # previous refresh still in flight
        if self.refresh_paused:
            return  # panel hidden: resumes when it is shown again
        feeds = ss.feeds_for(self._enabled_sources)
        if only_feeds is not None:
            feeds = [f for f in feeds if f in only_feeds]
        if not feeds:
            if not self._enabled_sources:
                self._set_spots_status("No spot sources selected — tick at least one.")
            return

        providers = ss.spothole_providers(self._enabled_sources)
        if "spothole" in feeds:
            last_t, last_p = self._spothole_last
            # Respect Spothole's ~2 minute polling guidance: reuse the cached
            # result unless the set of requested providers has changed.
            if (last_p == providers and "spothole" in self._feed_spots
                    and time.monotonic() - last_t < ss.SPOTHOLE_MIN_INTERVAL_S):
                feeds.remove("spothole")
        self._spots_fetched_at = time.monotonic()
        if not feeds:
            self._render_spots()
            return

        nam = QgsNetworkAccessManager.instance()
        self._timed_out = set()
        for feed in feeds:
            self._feed_errors.pop(feed, None)
            req = QNetworkRequest(self._feed_url(feed, providers))
            req.setRawHeader(b"User-Agent", CLIENT_ID.encode())
            req.setRawHeader(b"Referer", REFERER.encode())
            reply = nam.get(req)
            self._replies[feed] = reply
            reply.finished.connect(lambda f=feed: self._on_feed_reply(f))
            if feed == "spothole":
                self._spothole_last = (time.monotonic(), providers)
        self._set_spots_status(
            "Fetching " + ", ".join(ss.FEED_LABELS[f] for f in feeds) + " spots…"
        )
        # Without a watchdog a stalled connection would block every later refresh.
        self.reply_timer.start()

    def _on_spots_timeout(self):
        for feed, reply in list(self._replies.items()):
            self._timed_out.add(feed)
            reply.abort()   # emits finished → _on_feed_reply reports it

    def _on_feed_reply(self, feed):
        reply = self._replies.pop(feed, None)
        if reply is None:
            return
        label = ss.FEED_LABELS[feed]
        try:
            if feed in self._timed_out:
                self._feed_errors[feed] = (
                    f"{label} request timed out after {SPOTS_TIMEOUT_MS // 1000} s"
                )
            elif reply.error() != QNetworkReply.NoError:
                self._feed_errors[feed] = f"{label} network error: {reply.errorString()}"
            else:
                status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
                if status is not None and status != 200:
                    self._feed_errors[feed] = f"{label} server returned HTTP {status}"
                else:
                    payload = bytes(reply.readAll()).decode("utf-8", errors="replace")
                    try:
                        # Validate before touching the cache so a bad response
                        # never wipes the spots already on screen.
                        self._feed_spots[feed] = ss.NORMALISERS[feed](json.loads(payload))
                    except Exception as exc:
                        self._feed_errors[feed] = f"{label} Parse error: {exc}"
        finally:
            reply.deleteLater()
        if feed in self._feed_errors and feed == "spothole":
            self._spothole_last = (0.0, ())   # allow an immediate retry
        if not self._replies:
            self.reply_timer.stop()
            self._render_spots()

    def _apply_feed_payload(self, feed, payload):
        """Normalise a raw feed payload into the cache and redraw (tests/offline)."""
        self._feed_spots[feed] = ss.NORMALISERS[feed](payload)
        self._feed_errors.pop(feed, None)
        self._render_spots()

    def _render_spots(self):
        """Merge cached feeds for the enabled sources and redraw layer + table."""
        spots, dupes = ss.merge_spots(self._feed_spots, self._enabled_sources)
        self._update_spots_layer_and_table(spots)
        self._set_spots_status(self._spots_summary(spots, dupes))

    def _spots_summary(self, spots, dupes):
        lines = []
        wanted = ss.feeds_for(self._enabled_sources)
        for feed in wanted:
            err = self._feed_errors.get(feed)
            if err:
                kept = " — showing previous spots." if self._feed_spots.get(feed) else "."
                lines.append(f"❌ {err}{kept}")
        counts = {}
        approx = 0
        for s in spots:
            counts[s["source"]] = counts.get(s["source"], 0) + 1
            approx += s["approx"]
        if not self._enabled_sources:
            lines.append("No spot sources selected — tick at least one.")
        elif any(f in self._feed_spots for f in wanted):
            per = " · ".join(f"{src.label} {counts[src.label]}" for src in ss.SOURCES
                             if src.label in counts)
            msg = f"✔ {len(spots)} live spots" + (f" — {per}" if per else "") + "."
            if dupes:
                msg += f" {dupes} duplicate{'s' if dupes != 1 else ''} merged."
            if approx:
                msg += f" ≈ {approx} with approximate location."
            lines.append(msg)
        return "\n".join(lines) or "No spots loaded."

    def _selected_spot_key(self):
        """(callsign, freq) of the selected spot row, or None."""
        row = self.spots_table.currentRow()
        if row < 0 or not self.spots_table.selectionModel().hasSelection():
            return None
        c, f = self.spots_table.item(row, 0), self.spots_table.item(row, 1)
        return (c.text(), f.text()) if c and f else None

    def _update_spots_layer_and_table(self, spots):
        """Replace the spots layer and table with *spots* (normalised dicts)."""
        layer = self._ensure_spots_layer()
        pr = layer.dataProvider()
        pr.truncate()
        fields = layer.fields()

        # Remember the selection so an auto-refresh doesn't drop it
        keep_key = self._selected_spot_key()
        table = self.spots_table
        table.blockSignals(True)          # no per-row selection callbacks
        table.setUpdatesEnabled(False)    # one repaint instead of one per cell
        table.setRowCount(0)

        home_pt = self._get_home_point()
        features = []
        rows = []

        for spot in spots:
            lat, lon = spot["lat"], spot["lon"]
            freq = spot["freq"]
            target_pt = QgsPointXY(lon, lat)

            if home_pt is not None:
                sp, lp, dist = self._bearing_and_distance(home_pt, target_pt)
                sp_str, lp_str = f"{sp:05.1f}", f"{lp:05.1f}"
                dist_str = ("≈" if spot["approx"] else "") + f"{dist:.0f}"
            else:
                sp = lp = dist = None
                sp_str = lp_str = dist_str = "—"

            feat = QgsFeature(fields)
            feat.setGeometry(QgsGeometry.fromPointXY(target_pt))
            for name, value in (
                ("callsign", spot["callsign"]), ("freq_khz", freq),
                ("band", freq_khz_to_band(freq)), ("mode", spot["mode"]),
                ("grid", spot["grid"]), ("source", spot["source"]),
                ("bearing_sp", sp), ("bearing_lp", lp), ("distance_km", dist),
                ("ref", spot["ref"]), ("ref_name", spot["ref_name"]),
                ("comment", spot["comment"]), ("spotter", spot["spotter"]),
                ("spot_time", spot["time_utc"]), ("loc_approx", spot["approx"]),
            ):
                if fields.indexFromName(name) >= 0:
                    feat.setAttribute(name, value)
            features.append(feat)
            rows.append((spot, sp_str, lp_str, dist_str))

        # Fill the table in one pass (row count set once, not insertRow per spot)
        restore_row = -1
        try:
            table.setRowCount(len(rows))
            for r, (spot, sp_str, lp_str, dist_str) in enumerate(rows):
                tip = self._spot_tooltip(spot)
                cells = (spot["callsign"], spot["freq"], spot["mode"], spot["grid"],
                         sp_str, lp_str, dist_str, spot["source"], spot["ref"])
                for c, text in enumerate(cells):
                    item = QTableWidgetItem(text)
                    item.setToolTip(tip)
                    table.setItem(r, c, item)
                # precise coords for the beam, plus whether they are a guess
                table.item(r, 0).setData(Qt.UserRole, (spot["lat"], spot["lon"]))
                table.item(r, 0).setData(Qt.UserRole + 1, spot["approx"])
                if keep_key == (spot["callsign"], spot["freq"]):
                    restore_row = r
            self._refresh_spot_worked_markers()
            if rows:
                table.resizeColumnsToContents()
            if restore_row >= 0:
                table.selectRow(restore_row)
        finally:
            table.setUpdatesEnabled(True)
            table.blockSignals(False)

        if features:
            pr.addFeatures(features)
        layer.updateExtents()
        layer.triggerRepaint()

        # Re-draw the beam for the kept selection (bearings may have changed
        # with a new Home QTH); clear it if that spot has gone.
        if restore_row >= 0:
            self.on_spot_selection_changed()
        else:
            self._clear_highlight_beam()

    @staticmethod
    def _spot_tooltip(spot):
        parts = [f"{spot['callsign']} — {spot['source']}"]
        if spot["ref"]:
            parts.append(spot["ref"] + (f" {spot['ref_name']}" if spot["ref_name"] else ""))
        if spot["comment"]:
            parts.append(f"“{spot['comment']}”")
        meta = " · ".join(x for x in (spot["time_utc"],
                                       f"de {spot['spotter']}" if spot["spotter"] else "") if x)
        if meta:
            parts.append(meta)
        if spot["approx"]:
            parts.append("≈ Location approximate (country centre or home address): "
                         "check the station's grid before relying on the heading.")
        return "\n".join(parts)

    def on_spot_double_clicked(self, row, _col):
        """Pre-fill Quick Log from the double-clicked spot row."""
        call, _freq, _mode, grid = self._fill_from_spot(row, only_empty=False)
        self.tabs.setCurrentIndex(0)   # switch to Quick Log tab
        call_item = self.spots_table.item(row, 0)
        if call_item is not None and call_item.data(Qt.UserRole + 1):
            self.log_status.setText(
                f"≈ {call}'s grid {grid} is approximate (from a DX-cluster spot) — "
                "confirm it with the station before logging."
            )
        self._spot_beam(row)   # keep the highlight beam visible after switching tabs

    def _fill_from_spot(self, row, only_empty):
        """Copy the spot row's call/freq/mode/grid into Quick Log.  With
        *only_empty* a field the operator has already typed in is kept, and
        the mode is only set when the callsign was filled in too.
        Returns (call, freq, mode, grid) of the spot."""
        call, freq, mode, grid = (self.spots_table.item(row, c).text()
                                  for c in range(4))
        filled_call = False
        for edit, value in ((self.callsign_edit, call), (self.freq_edit, freq),
                            (self.grid_edit, grid)):
            if only_empty and edit.text().strip():
                continue
            edit.setText(value)
            filled_call = filled_call or edit is self.callsign_edit
        if mode in MODES and (filled_call or not only_empty):
            self.mode_combo.setCurrentText(mode)
        return call, freq, mode, grid

    def _spot_beam(self, row):
        """Draw the beam to the spot in *row*; returns (sp, lp, km) or None."""
        call_item = self.spots_table.item(row, 0)
        coords = call_item.data(Qt.UserRole) if call_item else None
        if coords is None:
            return None
        lat, lon = coords
        target = QgsPointXY(lon, lat)
        self._highlight_beam_to(target, call_item.text())
        home_pt = self._get_home_point()
        return self._bearing_and_distance(home_pt, target) if home_pt else None

    # -----------------------------------------------------------------------
    # Pick a spot (or QSO) on the map
    # -----------------------------------------------------------------------

    def toggle_pick_tool(self, enabled, source="spots"):
        """Start/stop the pick tool.  Both "Pick spot" buttons (Quick Log and
        Live Spots) share it; *source* says which one, so the result is shown
        on that tab and only that button stays ticked."""
        canvas = self.iface.mapCanvas()
        if enabled:
            if self.pick_tool is None:
                self.pick_tool = SpotPickTool(canvas, self.pick_at, self.cancel_pick)
                self.pick_tool.deactivated.connect(self._on_pick_tool_deactivated)
            self._pick_source = source
            self._set_pick_buttons(source)
            current = canvas.mapTool()
            if current is not self.pick_tool:
                self._prev_map_tool = current
            canvas.setMapTool(self.pick_tool)
            hint = ("Click a spot on the map to show its beam heading. "
                    "Click the button again, press Esc or right-click to stop.")
            self.spots_status.setText(hint)
            if source == "quicklog":
                self._show_ql_pick("Click a spot or QSO on the map "
                                   "(Esc or right-click cancels).")
        else:
            if self._pick_source is not None and source != self._pick_source:
                return   # the other button took over the tool
            self._pick_source = None
            self._restore_previous_map_tool()
            if source == "quicklog" and self.ql_pick_label.text().startswith("Click "):
                self._show_ql_pick("")

    def _set_pick_buttons(self, source):
        """Tick only the button for *source* (None = neither), without
        re-entering toggle_pick_tool."""
        for btn, name in ((self.ql_pick_btn, "quicklog"), (self.pick_btn, "spots")):
            try:
                btn.blockSignals(True)
                btn.setChecked(name == source)
                btn.blockSignals(False)
            except RuntimeError:
                pass

    def _show_ql_pick(self, text):
        self.ql_pick_label.setText(text)

    def cancel_pick(self):
        """Esc / right-click on the map: stop picking, restore the old tool."""
        if self._pick_source is None and self.pick_tool is None:
            return
        self._pick_source = None
        self._set_pick_buttons(None)
        self._restore_previous_map_tool()
        self.spots_status.setText("Pick cancelled.")
        if self.ql_pick_label.text():
            self._show_ql_pick("Pick cancelled.")

    def _restore_previous_map_tool(self):
        """Hand the canvas back to whatever tool was active before picking."""
        tool, prev = self.pick_tool, self._prev_map_tool
        self._prev_map_tool = None
        if tool is None:
            return
        try:
            canvas = tool.canvas()
            if canvas is None or canvas.mapTool() is not tool:
                return
            alive = False
            if prev is not None:
                try:
                    prev.canvas()
                    alive = True
                except RuntimeError:   # previous tool deleted meanwhile
                    pass
            if alive:
                canvas.setMapTool(prev)
            else:
                canvas.unsetMapTool(tool)
        except RuntimeError:           # canvas already gone (QGIS closing)
            pass

    def _on_pick_tool_deactivated(self):
        """User chose another map tool: untick the buttons, keep their tool."""
        try:
            if self.pick_btn.isChecked() or self.ql_pick_btn.isChecked():
                self._prev_map_tool = None
                self._pick_source = None
                self._set_pick_buttons(None)
        except RuntimeError:
            pass

    def _remove_pick_tool(self):
        """Restore the previous map tool and delete ours (cleanup/unload)."""
        tool = self.pick_tool
        if tool is None:
            return
        self._restore_previous_map_tool()
        try:
            tool.deactivated.disconnect(self._on_pick_tool_deactivated)
        except (TypeError, RuntimeError):
            pass
        try:
            tool.deleteLater()
        except RuntimeError:
            pass
        self.pick_tool = None

    def _nearest_feature_px(self, layer, pixel_pos, tolerance_px):
        """(pixel distance, feature) of *layer*'s point nearest the screen
        position, or None if none lies within *tolerance_px*.  Works in any
        map CRS (AEQD included) by projecting each point to screen pixels."""
        if not _layer_alive(layer):
            return None
        canvas = self.iface.mapCanvas()
        settings = canvas.mapSettings()
        m2p = settings.mapToPixel()
        xf = QgsCoordinateTransform(layer.crs(), settings.destinationCrs(),
                                    QgsProject.instance())
        best = None
        for f in layer.getFeatures():
            g = f.geometry()
            if g is None or g.isEmpty():
                continue
            try:
                px = m2p.transform(xf.transform(g.asPoint()))
            except QgsCsException:
                continue
            d = math.hypot(px.x() - pixel_pos.x(), px.y() - pixel_pos.y())
            if d <= tolerance_px and (best is None or d < best[0]):
                best = (d, QgsFeature(f))
        return best

    def _spot_row_for_feature(self, feat):
        """Table row showing the same spot as the spots-layer feature."""
        call, freq = _text(feat["callsign"]), _text(feat["freq_khz"])
        pt = feat.geometry().asPoint()
        for row in range(self.spots_table.rowCount()):
            c, f = self.spots_table.item(row, 0), self.spots_table.item(row, 1)
            if c is None or f is None or c.text() != call or f.text() != freq:
                continue
            coords = c.data(Qt.UserRole)
            if coords is None or (abs(coords[0] - pt.y()) < 1e-6
                                  and abs(coords[1] - pt.x()) < 1e-6):
                return row
        return -1

    def pick_at(self, pixel_pos, tolerance_px=PICK_TOLERANCE_PX):
        """Handle a map click at screen position *pixel_pos*.

        Nearest spot within the tolerance: select its table row and do what a
        double-click on that row does.  Otherwise the nearest logged QSO: show
        its heading and draw the beam.  Returns "spot", "qso" or None.

        Started from Quick Log, a spot pick stays on Quick Log, fills in only
        the empty fields and shows the heading beside the "Pick spot" button.
        """
        quicklog = self._pick_source == "quicklog"
        hit = self._nearest_feature_px(self.spots_layer, pixel_pos, tolerance_px)
        if hit is not None:
            row = self._spot_row_for_feature(hit[1])
            if row >= 0:
                self.spots_table.selectRow(row)
                self.spots_table.scrollToItem(self.spots_table.item(row, 0))
                if quicklog:
                    self._quicklog_spot_pick(row)
                else:
                    self.on_spot_double_clicked(row, 0)
                self.spots_status.setText(
                    f"Picked {self.spots_table.item(row, 0).text()} on the map."
                )
                return "spot"

        hit = self._nearest_feature_px(self.qso_layer, pixel_pos, tolerance_px)
        if hit is not None:
            feat = hit[1]
            call, grid = _text(feat["callsign"]), _text(feat["grid"])
            target = feat.geometry().asPoint()
            home_pt = self._get_home_point()
            if home_pt is None:
                self.log_status.setText("❌ Set your Home QTH to get a beam heading.")
                if quicklog:
                    self._show_ql_pick(f"QSO {call}: set your Home QTH to get a beam heading.")
                return "qso"
            sp, lp, dist = self._bearing_and_distance(home_pt, target)
            self._highlight_beam_to(target, call)
            msg = (f"QSO {call} ({grid}): SP {sp:05.1f}°  |  LP {lp:05.1f}°  |  "
                   f"{dist:,.0f} km")
            self.log_status.setText(msg)
            self.spots_status.setText(msg)
            if quicklog:
                self._show_ql_pick(msg)
            return "qso"

        msg = f"No spot within {tolerance_px} pixels of the click — zoom in or click closer."
        self.spots_status.setText(msg)
        if quicklog:
            self._show_ql_pick(msg)
        return None

    def _quicklog_spot_pick(self, row):
        """Spot picked with the Quick Log button: stay on Quick Log, fill in
        only empty fields and show the heading line beside the button."""
        typed = [name for name, edit in (("call", self.callsign_edit),
                                         ("freq", self.freq_edit),
                                         ("grid", self.grid_edit))
                 if edit.text().strip()]
        call, freq, mode, grid = self._fill_from_spot(row, only_empty=True)
        bearing = self._spot_beam(row)
        parts = [call]
        if freq:
            parts.append(f"{freq} kHz {mode}".strip())
        if grid:
            approx = self.spots_table.item(row, 0).data(Qt.UserRole + 1)
            parts.append(f"{grid} (approx.)" if approx else grid)
        if bearing is None:
            parts.append("set your Home QTH for a heading")
        else:
            sp, lp, dist = bearing
            parts.append(f"SP {sp:05.1f}° | LP {lp:05.1f}° | {dist:,.0f}\u00a0km")
        text = "Picked " + " · ".join(parts)
        if typed:
            text += f" (kept your {', '.join(typed)})"
        self._show_ql_pick(text)

    # -----------------------------------------------------------------------
    # Grey line / sun position
    # -----------------------------------------------------------------------

    def _compute_subsolar_point(self, dt_utc=None):
        """
        Return (sub_lat_deg, sub_lon_deg) using a J2000 solar approximation
        accurate to < 0.5° — more than enough for grey-line HF propagation.
        """
        if dt_utc is None:
            dt_utc = datetime.now(timezone.utc)
        j2000 = datetime(2000, 1, 1, 12, 0, 0, tzinfo=timezone.utc)
        d = (dt_utc - j2000).total_seconds() / 86400.0

        # Solar mean anomaly and mean longitude
        g = math.radians((357.529 + 0.98560028 * d) % 360.0)
        q = (280.459 + 0.98564736 * d) % 360.0
        l_rad = math.radians(
            (q + 1.915 * math.sin(g) + 0.020 * math.sin(2.0 * g)) % 360.0
        )

        # Obliquity of the ecliptic
        eps = math.radians(23.439 - 0.000036 * d)

        # Solar declination and right ascension
        dec_rad = math.asin(math.sin(eps) * math.sin(l_rad))
        ra_deg = (
            math.degrees(
                math.atan2(math.cos(eps) * math.sin(l_rad), math.cos(l_rad))
            ) % 360.0
        )

        # Greenwich Mean Sidereal Time → subsolar longitude
        gmst_deg = (280.46061837 + 360.98564736629 * d) % 360.0
        sub_lon = ((ra_deg - gmst_deg + 540.0) % 360.0) - 180.0
        sub_lat = math.degrees(dec_rad)
        return sub_lat, sub_lon

    def _build_night_polygon(self, sub_lat, sub_lon, step_deg=2):
        """
        Build an EPSG:4326 polygon covering the night hemisphere.
        The terminator latitude at each longitude l is:
            tan(lat_term) = -cos(l - sub_lon) / tan(sub_lat)
        """
        # Avoid division by zero at equinoxes
        eff_lat = sub_lat if abs(sub_lat) >= 0.01 else (0.01 if sub_lat >= 0.0 else -0.01)
        tan_dec = math.tan(math.radians(eff_lat))

        ring = []
        for lon_i in range(-180, 181, step_deg):
            dlon = math.radians(lon_i - sub_lon)
            lat_t = math.degrees(math.atan(-math.cos(dlon) / tan_dec))
            ring.append(QgsPointXY(float(lon_i), lat_t))

        # Close via the pole in the night hemisphere
        pole_lat = -90.0 if eff_lat > 0.0 else 90.0
        ring.append(QgsPointXY(180.0, pole_lat))
        ring.append(QgsPointXY(-180.0, pole_lat))
        ring.append(ring[0])
        return QgsGeometry.fromPolygonXY([ring])

    # Outer edge of the AEQD world disc used for the night shading: just short
    # of the antipode (at least ~20,004 km away on the ellipsoid), because the
    # antipode itself maps to the whole rim and cannot be projected.  The rim
    # is drawn as a plain circle in AEQD metres (radius = true distance), which
    # avoids geodesics that overshoot the antipode and twist the ring.
    AEQD_EDGE_M = 19_960_000.0

    def _build_night_polygon_aeqd(self, sub_lat, sub_lon, crs, step_deg=1):
        """
        Night hemisphere as a polygon in the azimuthal equidistant *crs*.

        The EPSG:4326 polygon from _build_night_polygon() cannot simply be
        reprojected into AEQD: its closing edges run along the antimeridian
        and a pole, which AEQD turns into a zero-width slit and a point, so
        the projected ring is just the terminator curve.  QGIS then fills
        the inside of that curve — the side containing the map centre —
        whatever the time of day.  When the home QTH is in daylight that is
        the day side, i.e. the shading appears reversed.

        Here we work along each azimuth from the centre instead.  A great
        circle leaving the centre crosses the terminator exactly once before
        the antipode, at angular distance d where
            cos(d)·(h·s) + sin(d)·(t·s) = 0
        (h = centre, t = direction of travel, s = subsolar point, as unit
        vectors).  If the centre is at night the night side is everything
        nearer than d: a simple polygon.  If the centre is in daylight the
        night side is everything beyond d out to the antipode, which AEQD
        draws as the rim of the world disc: a ring with a hole.
        """
        centre = _aeqd_centre(crs)
        if centre is None:
            return None
        lat0, lon0 = centre
        la0, lo0 = math.radians(lat0), math.radians(lon0)
        h = _unit_vec(lat0, lon0)
        north = (-math.sin(la0) * math.cos(lo0), -math.sin(la0) * math.sin(lo0),
                 math.cos(la0))
        east = (-math.sin(lo0), math.cos(lo0), 0.0)
        s = _unit_vec(sub_lat, sub_lon)
        h_s = _dot(h, s)                  # > 0: centre is in daylight
        max_d = math.pi - 0.01            # stay clear of the antipode itself
        max_r = self.AEQD_EDGE_M - 30_000.0

        xf = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"),
                                    crs, QgsProject.instance())
        terminator = []
        for az_deg in range(0, 360, step_deg):
            az = math.radians(az_deg)
            t = tuple(math.cos(az) * n + math.sin(az) * e for n, e in zip(north, east))
            d = math.atan2(h_s, -_dot(t, s)) % math.pi
            d = min(d, max_d)
            p = tuple(math.cos(d) * hc + math.sin(d) * tc for hc, tc in zip(h, t))
            lat = math.degrees(math.asin(max(-1.0, min(1.0, p[2]))))
            lon = math.degrees(math.atan2(p[1], p[0]))
            try:
                tp = xf.transform(QgsPointXY(lon, lat))
                # In AEQD the radius is the true distance, so the rim is a
                # circle of AEQD_EDGE_M; keep the terminator just inside it
                # (spherical vs ellipsoidal distances differ by a few km).
                r = math.hypot(tp.x(), tp.y())
                if r > max_r:
                    tp = QgsPointXY(tp.x() * max_r / r, tp.y() * max_r / r)
                terminator.append(tp)
            except QgsCsException:
                continue
        if len(terminator) < 3:
            return None
        terminator.append(terminator[0])
        if h_s > 0.0:
            rim = [QgsPointXY(self.AEQD_EDGE_M * math.sin(math.radians(a)),
                              self.AEQD_EDGE_M * math.cos(math.radians(a)))
                   for a in range(0, 360, step_deg)]
            rim.append(rim[0])
            return QgsGeometry.fromPolygonXY([rim, terminator])
        return QgsGeometry.fromPolygonXY([terminator])

    def update_greyline(self, dt_utc=None):
        """Recompute and render the night polygon + subsolar point.

        In an AEQD project the night polygon is built directly in that CRS
        (see _build_night_polygon_aeqd) and the layer CRS is set to match;
        otherwise it is an EPSG:4326 polygon reprojected on the fly as usual.
        """
        self._ensure_greyline_layers()
        now_utc = dt_utc or datetime.now(timezone.utc)
        utc_str = now_utc.strftime("%Y-%m-%d %H:%MZ")
        sub_lat, sub_lon = self._compute_subsolar_point(now_utc)

        wgs84 = QgsCoordinateReferenceSystem("EPSG:4326")
        project_crs = QgsProject.instance().crs()
        night_geom, night_crs = None, wgs84
        if _aeqd_centre(project_crs) is not None:
            night_geom = self._build_night_polygon_aeqd(sub_lat, sub_lon, project_crs)
            night_crs = project_crs
        if night_geom is None:
            night_geom, night_crs = self._build_night_polygon(sub_lat, sub_lon), wgs84

        # Night hemisphere polygon
        n_pr = self.night_layer.dataProvider()
        n_pr.truncate()
        if self.night_layer.crs() != night_crs:
            self.night_layer.setCrs(night_crs)
        night_feat = QgsFeature(self.night_layer.fields())
        night_feat.setGeometry(night_geom)
        night_feat.setAttributes([utc_str])
        n_pr.addFeature(night_feat)
        self.night_layer.updateExtents()
        self.night_layer.triggerRepaint()

        # Subsolar point
        s_pr = self.sun_layer.dataProvider()
        s_pr.truncate()
        sun_feat = QgsFeature(self.sun_layer.fields())
        sun_feat.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(sub_lon, sub_lat)))
        sun_feat.setAttributes([utc_str, round(sub_lat, 2), round(sub_lon, 2)])
        s_pr.addFeature(sun_feat)
        self.sun_layer.updateExtents()
        self.sun_layer.triggerRepaint()

        return sub_lat, sub_lon, utc_str

    def _on_sun_timer(self):
        """Periodic grey-line refresh.  If the user removed the grey-line
        layers, switch the overlay off instead of silently re-adding them
        every minute."""
        if not (_layer_alive(self.night_layer) and _layer_alive(self.sun_layer)):
            self.greyline_btn.setChecked(False)   # → toggle_greyline(False)
            return
        self.update_greyline()

    def _on_project_crs_changed(self):
        """Rebuild the grey line for the new map CRS (AEQD needs its own polygon)."""
        try:
            if (self.greyline_btn.isChecked() and _layer_alive(self.night_layer)
                    and _layer_alive(self.sun_layer)):
                self.update_greyline()
        except RuntimeError:   # widget already destroyed
            pass

    def _on_project_cleared(self):
        """New/opened project: drop stale layer refs and reset map toggles."""
        try:
            self.sun_timer.stop()
            for btn in (self.aeqd_btn, self.rings_btn, self.greyline_btn,
                        self.basemap_btn):
                btn.blockSignals(True)
                btn.setChecked(False)
                btn.blockSignals(False)
            self.aeqd_btn.setText("AEQD Projection")
        except RuntimeError:   # widget already destroyed
            return
        self._previous_crs = None
        self._unhook_log_layer()
        self.qso_layer = self.paths_layer = self.spots_layer = None
        self.rings_layer = self.highlight_layer = None
        self.night_layer = self.sun_layer = None

    # -----------------------------------------------------------------------
    # Background map (basemap)
    # -----------------------------------------------------------------------

    def _make_basemap_layer(self, choice):
        if choice == BASEMAP_WORLD:
            path = os.path.join(QgsApplication.pkgDataPath(), "resources", "data",
                                "world_map.gpkg")
            layer = QgsVectorLayer(f"{path}|layername=countries",
                                   "Basemap — QGIS world map", "ogr")
            if layer.isValid():
                layer.renderer().setSymbol(QgsFillSymbol.createSimple({
                    "color": "#EFEBE0", "outline_color": "#9E9E9E",
                    "outline_width": "0.2",
                }))
            return layer
        layer = QgsRasterLayer(OSM_XYZ_URI,
                               "Basemap — OpenStreetMap (© OSM contributors)", "wms")
        return layer

    def _remove_basemap_layers(self):
        project = QgsProject.instance()
        ids = [l.id() for l in project.mapLayers().values()
               if _layer_role(l) == "basemap"]
        if ids:
            self._removing_basemap = True
            try:
                project.removeMapLayers(ids)
            finally:
                self._removing_basemap = False

    def _set_basemap_btn(self, checked):
        self.basemap_btn.blockSignals(True)
        self.basemap_btn.setChecked(checked)
        self.basemap_btn.blockSignals(False)

    def toggle_basemap(self, enabled):
        if not enabled:
            self._remove_basemap_layers()
            self.log_status.setText("Basemap off.")
            return
        choice = self.basemap_combo.currentText()
        existing = _find_role_layer("basemap")
        if existing is not None and existing.customProperty("gridspot/basemap") == choice:
            return
        self._remove_basemap_layers()
        layer = self._make_basemap_layer(choice)
        if layer is None or not layer.isValid():
            self._set_basemap_btn(False)
            self.log_status.setText(f"❌ Could not load basemap: {choice}.")
            return
        layer.setCustomProperty(ROLE_PROPERTY, "basemap")
        layer.setCustomProperty("gridspot/basemap", choice)
        project = QgsProject.instance()
        project.addMapLayer(layer, False)
        project.layerTreeRoot().addLayer(layer)   # bottom of the layer list
        msg = f"✔ Basemap on: {choice}."
        if choice == BASEMAP_OSM:
            msg += " Needs internet — switch to the offline world map if tiles don't appear."
        self.log_status.setText(msg)

    def _on_basemap_choice(self, choice):
        self.settings.setValue(SETTINGS_BASEMAP_KEY, choice)
        if self.basemap_btn.isChecked():
            self.toggle_basemap(True)

    def _on_layers_removed(self, _ids):
        if getattr(self, "_removing_basemap", False):
            return
        try:
            if self.basemap_btn.isChecked() and _find_role_layer("basemap") is None:
                self._set_basemap_btn(False)
        except RuntimeError:   # widget already destroyed
            pass

    def toggle_greyline(self, enabled):
        root = QgsProject.instance().layerTreeRoot()
        if enabled:
            sub_lat, sub_lon, utc_str = self.update_greyline()
            for lyr in (self.night_layer, self.sun_layer):
                if _layer_alive(lyr):
                    node = root.findLayer(lyr.id())
                    if node is not None:
                        node.setItemVisibilityChecked(True)
            self.sun_timer.start()
            self.log_status.setText(
                f"✔ Grey line active ({utc_str}) — "
                f"Sun at {sub_lat:.1f}°, {sub_lon:.1f}°."
            )
        else:
            self.sun_timer.stop()
            for lyr in (self.night_layer, self.sun_layer):
                if _layer_alive(lyr):
                    node = root.findLayer(lyr.id())
                    if node is not None:
                        node.setItemVisibilityChecked(False)
            self.iface.mapCanvas().refresh()
            self.log_status.setText("Grey line hidden.")

    # -----------------------------------------------------------------------
    # Cleanup
    # -----------------------------------------------------------------------

    def cleanup(self):
        """Stop timers, the background import and any in-flight network request."""
        self.refresh_timer.stop()
        self.sun_timer.stop()
        self.reply_timer.stop()
        for t in (self.worked_timer, self.log_search_timer, self.log_reload_timer):
            t.stop()
        self._unhook_log_layer()
        self._stop_import_task()
        if self._main_window is not None:
            try:
                self._main_window.removeEventFilter(self)
            except RuntimeError:
                pass
            self._main_window = None
        try:
            self.visibilityChanged.disconnect(self._on_panel_visibility_changed)
        except (TypeError, RuntimeError):
            pass
        try:
            QgsProject.instance().cleared.disconnect(self._on_project_cleared)
        except (TypeError, RuntimeError):
            pass
        for sig, slot in ((QgsProject.instance().layersRemoved, self._on_layers_removed),
                          (QgsProject.instance().crsChanged, self._on_project_crs_changed)):
            try:
                sig.disconnect(slot)
            except (TypeError, RuntimeError):
                pass
        self._remove_pick_tool()
        # abort() emits finished() synchronously, which would re-enter
        # _on_feed_reply; detach every reply first so it is ignored.
        replies, self._replies = self._replies, {}
        for reply in replies.values():
            try:
                reply.finished.disconnect()
            except (TypeError, RuntimeError):
                pass
            reply.abort()
            reply.deleteLater()
