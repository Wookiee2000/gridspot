"""
dock_widget.py — HamLoggerDockWidget

Provides the complete Ham Logger UI:
  • Quick Log tab  — callsign, freq, band, mode, RST, grid, comment,
                     live SP/LP/distance beam readout, Home QTH, map toggles.
  • Live Spots tab — POTA JSON spots with SP°/LP°/distance, auto-refresh,
                     double-click to pre-fill Quick Log, hover-beam highlight.

Layers managed by this widget:
  • QSO Log         — persistent GeoPackage (Points)
  • QSO Paths       — in-memory MultiLineString, great-circle arcs, band-coloured
  • Live Spots      — in-memory Points, band-coloured
  • Distance Rings  — in-memory MultiLineString, labelled geodesic rings
  • Highlight Beam  — in-memory MultiLineString, single bright arc to selected spot
  • Grey Line (Night) — in-memory Polygon, night hemisphere
  • Sun Position    — in-memory Point, subsolar position
"""

import json
import math
import os
from datetime import datetime, timezone

from qgis.PyQt.QtCore import Qt, QTimer, QUrl, QVariant
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtNetwork import QNetworkReply, QNetworkRequest
from qgis.PyQt.QtWidgets import (
    QComboBox,
    QDockWidget,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)
from qgis.core import (
    NULL,
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransformContext,
    QgsDistanceArea,
    QgsFeature,
    QgsFeatureRequest,
    QgsFillSymbol,
    QgsField,
    QgsGeometry,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsNetworkAccessManager,
    QgsPalLayerSettings,
    QgsPointXY,
    QgsProject,
    QgsRasterLayer,
    QgsRendererCategory,
    QgsSettings,
    QgsTextBufferSettings,
    QgsTextFormat,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsVectorLayerSimpleLabeling,
)

from .adif_utils import (
    format_adif, freq_khz_to_band, latlon_to_maidenhead, maidenhead_to_latlon,
    parse_adif, parse_location,
)

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

POTA_SPOTS_URL = "https://api.pota.app/spot/activator"
MODES = ["SSB", "CW", "FT8", "FT4", "FM", "RTTY", "PSK31"]
BANDS = [
    "160m", "80m", "60m", "40m", "30m", "20m",
    "17m", "15m", "12m", "10m", "6m", "2m", "70cm",
]
SETTINGS_QTH_KEY = "ham_logger/home_qth"
ROLE_PROPERTY = "ham_logger/role"   # custom layer property used to re-find our layers
SPOTS_TIMEOUT_MS = 20_000           # abort a hung POTA request after 20 s
DISTANCE_RINGS_KM = [1000, 2500, 5000, 10000, 15000]

# Background map choices: (label, kind).  "osm" needs internet; "world" is
# the Natural Earth world map bundled with every QGIS install (offline).
BASEMAP_OSM = "OpenStreetMap (online)"
BASEMAP_WORLD = "QGIS world map (offline)"
BASEMAPS = [BASEMAP_OSM, BASEMAP_WORLD]
SETTINGS_BASEMAP_KEY = "ham_logger/basemap"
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
        if lyr.customProperty(ROLE_PROPERTY) == role and lyr.isValid():
            return lyr
    return None


def _register_layer(layer, role):
    """Tag *layer* with its plugin role and add it to the project."""
    layer.setCustomProperty(ROLE_PROPERTY, role)
    QgsProject.instance().addMapLayer(layer)
    return layer


# ===========================================================================
# Main dock widget
# ===========================================================================

class HamLoggerDockWidget(QDockWidget):

    def __init__(self, iface, parent=None):
        super().__init__("Ham Logger", parent)
        self.iface = iface
        self.settings = QgsSettings()

        # Managed vector layers
        self.qso_layer       = None   # persistent GeoPackage
        self.paths_layer     = None   # great-circle paths (memory)
        self.spots_layer     = None   # live spots (memory)
        self.rings_layer     = None   # distance rings (memory)
        self.highlight_layer = None   # single selected-spot beam (memory)
        self.night_layer     = None   # night hemisphere polygon (memory)
        self.sun_layer       = None   # subsolar point (memory)

        # Async network request guard + watchdog for hung requests
        self._active_reply = None
        self._reply_timed_out = False
        self.reply_timer = QTimer(self)
        self.reply_timer.setSingleShot(True)
        self.reply_timer.setInterval(SPOTS_TIMEOUT_MS)
        self.reply_timer.timeout.connect(self._on_spots_timeout)

        # Last successfully parsed spot list (lets a Home QTH change
        # recompute bearings locally instead of re-downloading)
        self._last_spots = []

        # CRS to restore after AEQD toggle
        self._previous_crs = None

        # Distance/bearing engine
        self.distance_area = QgsDistanceArea()
        self.distance_area.setSourceCrs(
            QgsCoordinateReferenceSystem("EPSG:4326"),
            QgsProject.instance().transformContext(),
        )
        self.distance_area.setEllipsoid("WGS84")

        # Timer: live spot auto-refresh (60 s)
        self.refresh_timer = QTimer(self)
        self.refresh_timer.setInterval(60_000)
        self.refresh_timer.timeout.connect(self.fetch_spots)

        # Timer: grey-line update (60 s)
        self.sun_timer = QTimer(self)
        self.sun_timer.setInterval(60_000)
        self.sun_timer.timeout.connect(self._on_sun_timer)

        self._build_ui()

        # New / opened project: our layer references and toggle states are stale
        QgsProject.instance().cleared.connect(self._on_project_cleared)
        # Basemap removed by hand in the Layers panel -> switch toggle off
        QgsProject.instance().layersRemoved.connect(self._on_layers_removed)

    # -----------------------------------------------------------------------
    # UI construction
    # -----------------------------------------------------------------------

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

        self.comment_edit = QLineEdit()

        form.addRow("Home QTH:", qth_row)
        form.addRow("", self.home_qth_info)
        form.addRow("Callsign:", self.callsign_edit)
        form.addRow("Freq (kHz):", self.freq_edit)
        form.addRow("Band:", self.band_combo)
        form.addRow("Mode:", self.mode_combo)
        form.addRow("RST Sent:", self.rst_sent_edit)
        form.addRow("RST Rcvd:", self.rst_rcvd_edit)
        form.addRow("Grid:", self.grid_edit)
        form.addRow("Beam:", self.beam_label)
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
            "Show/hide a background map under the Ham Logger layers"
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
        self.refresh_btn.clicked.connect(self.fetch_spots)
        self.auto_btn = QPushButton("Start Auto (60s)")
        self.auto_btn.setCheckable(True)
        self.auto_btn.toggled.connect(self.toggle_auto_refresh)
        btn_row.addWidget(self.refresh_btn)
        btn_row.addWidget(self.auto_btn)

        self.spots_status = QLabel("No spots loaded.")

        # 7 columns: Callsign | Freq | Mode | Grid | SP° | LP° | Dist (km)
        self.spots_table = QTableWidget(0, 7)
        self.spots_table.setHorizontalHeaderLabels(
            ["Callsign", "Freq", "Mode", "Grid", "SP°", "LP°", "Dist(km)"]
        )
        self.spots_table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.spots_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.spots_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.spots_table.cellDoubleClicked.connect(self.on_spot_double_clicked)
        self.spots_table.itemSelectionChanged.connect(self.on_spot_selection_changed)

        spots_layout.addLayout(btn_row)
        spots_layout.addWidget(self.spots_status)
        spots_layout.addWidget(self.spots_table)

        self.tabs.addTab(log_tab, "Quick Log")
        self.tabs.addTab(spots_tab, "Live Spots")
        self.setWidget(container)
        self._refresh_home_qth_info()
        self._update_beam_readout()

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
            return existing

        gpkg_path = os.path.join(
            QgsApplication.qgisSettingsDirPath(), "ham_logger_qsos.gpkg"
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
            ])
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
        self.qso_layer = _register_layer(layer, "qso_log")
        return self.qso_layer

    def _ensure_paths_layer(self):
        """Return the in-memory great-circle QSO paths layer, creating it if needed."""
        if _layer_alive(self.paths_layer):
            return self.paths_layer
        existing = _find_role_layer("paths")
        if existing is not None:
            self.paths_layer = existing
            return existing

        layer = QgsVectorLayer("MultiLineString?crs=EPSG:4326", "QSO Paths", "memory")
        pr = layer.dataProvider()
        pr.addAttributes([
            QgsField("callsign",    QVariant.String),
            QgsField("band",        QVariant.String),
            QgsField("mode",        QVariant.String),
            QgsField("distance_km", QVariant.Double),
        ])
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
        ])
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
            text, ok = QInputDialog.getText(self, "Ham Logger — Home QTH", prompt,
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
        qth = self.home_qth_edit.text().strip().upper()
        if parse_location(qth) is None:
            self.log_status.setText(
                "❌ Invalid Home QTH — use a 4/6-char grid (IO91wm) or 'lat, lon'."
            )
            return
        self.settings.setValue(SETTINGS_QTH_KEY, qth)
        self.home_qth_edit.setText(qth)
        self._refresh_home_qth_info()
        count = self.rebuild_paths()
        status_parts = [f"✔ Home QTH saved: {qth}. Rebuilt {count} great-circle paths."]

        # Re-centre AEQD if active
        if self.aeqd_btn.isChecked():
            self.toggle_aeqd_projection(True)

        # Rebuild rings if visible
        if self.rings_btn.isChecked():
            self.rebuild_distance_rings()
            status_parts.append("Distance rings updated.")

        # Recompute spot bearings locally from the cached spot list
        if self._last_spots:
            self._update_spots_layer_and_table(self._last_spots)
            status_parts.append("Spot bearings updated.")

        self.log_status.setText(" ".join(status_parts))

    # -----------------------------------------------------------------------
    # Great-circle paths
    # -----------------------------------------------------------------------

    def _make_path_feature(self, home_pt, target_pt, callsign, band, mode):
        layer = self._ensure_paths_layer()
        # 250 km vertex spacing, breakLine=True splits at antimeridian
        parts = self.distance_area.geodesicLine(home_pt, target_pt, 250_000, True)
        if not parts:
            return None
        dist_km = round(self.distance_area.measureLine(home_pt, target_pt) / 1000.0, 1)
        feat = QgsFeature(layer.fields())
        feat.setGeometry(QgsGeometry.fromMultiPolylineXY(parts))
        feat.setAttributes([callsign, band, mode, dist_km])
        return feat

    def rebuild_paths(self):
        """Rebuild the QSO Paths layer from every feature in the QSO log."""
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

    @staticmethod
    def _qso_key(callsign, utc_datetime, band, mode):
        """Identity of a QSO for duplicate detection on ADIF import."""
        return (
            _text(callsign).upper(),
            _text(utc_datetime)[:16],   # minute precision (TIME_ON may lack seconds)
            _text(band).lower(),
            _text(mode).upper(),
        )

    def log_qso(self):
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
        utc_now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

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

        self.log_status.setText(f"✔ Logged {callsign} ({grid}) at {utc_now}{no_path_note}")
        self.callsign_edit.clear()
        self.comment_edit.clear()
        self._update_beam_readout()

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
        path, _ = QFileDialog.getOpenFileName(
            self, "Import ADIF Log", "",
            "ADIF Files (*.adi *.adif);;All Files (*)"
        )
        if not path:
            return

        try:
            # Bytes in: ADIF field lengths are byte counts, and many Windows
            # loggers write cp1252 rather than UTF-8 — parse_adif handles both.
            with open(path, "rb") as fh:
                records = parse_adif(fh.read())
        except OSError as exc:
            self.log_status.setText(f"❌ Could not read file: {exc}")
            return

        layer = self._ensure_qso_layer()
        if layer is None or not layer.isValid():
            self.log_status.setText("❌ Could not open QSO GeoPackage layer.")
            return

        # Existing QSO identities, so re-importing a file does not duplicate it
        key_fields = ["callsign", "utc_datetime", "band", "mode"]
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        request.setSubsetOfAttributes(key_fields, layer.fields())
        seen = {
            self._qso_key(*(f[n] for n in key_fields))
            for f in layer.getFeatures(request)
        }

        new_feats = []
        skipped = 0
        duplicates = 0
        for rec in records:
            call = rec.get("CALL", "").upper()
            grid = rec.get("GRIDSQUARE", "").upper()
            coords = maidenhead_to_latlon(grid)
            if not call or coords is None:
                skipped += 1
                continue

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

            mode = rec.get("MODE", "").upper()
            key = self._qso_key(call, utc_dt, band, mode)
            if utc_dt and key in seen:
                duplicates += 1
                continue
            seen.add(key)

            lat, lon = coords
            feat = self._new_qso_feature(layer, QgsPointXY(lon, lat), {
                "callsign":     call,
                "utc_datetime": utc_dt,
                "freq_khz":     freq_khz,
                "band":         band,
                "mode":         mode,
                "rst_sent":     rec.get("RST_SENT", ""),
                "rst_rcvd":     rec.get("RST_RCVD", ""),
                "grid":         grid,
                "comment":      rec.get("COMMENT", ""),
            })
            new_feats.append(feat)

        if new_feats:
            # Single batched write (the OGR provider wraps it in a transaction)
            ok, _ = layer.dataProvider().addFeatures(new_feats)
            if not ok:
                self.log_status.setText(
                    f"❌ Import failed — nothing saved ({self._provider_error(layer)})."
                )
                return
            layer.updateExtents()
            layer.triggerRepaint()
            # Existing arcs are unchanged, so only add arcs for the new QSOs —
            # unless the paths layer doesn't exist yet, then build it fully.
            home_pt = self._get_home_point()
            if home_pt is not None:
                if _layer_alive(self.paths_layer) or _find_role_layer("paths"):
                    self._append_paths(home_pt, new_feats)
                else:
                    self.rebuild_paths()

        self.log_status.setText(
            f"✔ Imported {len(new_feats)} QSOs "
            f"({duplicates} duplicates skipped, "
            f"{skipped} skipped — missing callsign or grid)."
            + ("" if self._get_home_point() is not None else
               " No beam paths drawn: set your Home QTH, then Save & Rebuild.")
        )

    def export_adif(self):
        layer = self._ensure_qso_layer()
        if layer is None or not layer.isValid():
            self.log_status.setText("❌ No QSO layer to export.")
            return

        path, _ = QFileDialog.getSaveFileName(
            self, "Export ADIF Log", "ham_logger_export.adi",
            "ADIF Files (*.adi *.adif)"
        )
        if not path:
            return

        names = ["callsign", "utc_datetime", "freq_khz", "band", "mode",
                 "rst_sent", "rst_rcvd", "grid", "comment"]
        request = QgsFeatureRequest().setFlags(QgsFeatureRequest.NoGeometry)
        records = [
            {n: _text(f[n]) for n in names}   # NULL → "" (never "NULL" in ADIF)
            for f in layer.getFeatures(request)
        ]

        try:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(format_adif(records))
            self.log_status.setText(
                f"✔ Exported {len(records)} QSOs to {os.path.basename(path)}."
            )
        except OSError as exc:
            self.log_status.setText(f"❌ Could not write ADIF: {exc}")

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
    # Live Spots — POTA JSON feed
    # -----------------------------------------------------------------------

    def toggle_auto_refresh(self, enabled):
        if enabled:
            self.auto_btn.setText("Stop Auto (60s)")
            self.refresh_timer.start()
            self.fetch_spots()
        else:
            self.auto_btn.setText("Start Auto (60s)")
            self.refresh_timer.stop()

    def fetch_spots(self):
        if self._active_reply is not None:
            return  # previous request still in flight
        self.spots_status.setText("Fetching POTA spots…")
        req = QNetworkRequest(QUrl(POTA_SPOTS_URL))
        nam = QgsNetworkAccessManager.instance()
        self._reply_timed_out = False
        self._active_reply = nam.get(req)
        self._active_reply.finished.connect(self._on_spots_reply)
        # Without a watchdog a stalled connection would leave _active_reply
        # set forever and silently block every later refresh.
        self.reply_timer.start()

    def _on_spots_timeout(self):
        reply = self._active_reply
        if reply is not None:
            self._reply_timed_out = True
            reply.abort()   # emits finished → _on_spots_reply reports it

    def _on_spots_reply(self):
        self.reply_timer.stop()
        reply = self._active_reply
        self._active_reply = None
        if reply is None:
            return
        try:
            if self._reply_timed_out:
                self.spots_status.setText(
                    f"❌ POTA request timed out after {SPOTS_TIMEOUT_MS // 1000} s "
                    "— showing previous spots."
                )
                return
            if reply.error() != QNetworkReply.NoError:
                self.spots_status.setText(
                    f"❌ Network error: {reply.errorString()} — showing previous spots."
                )
                return
            status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute)
            if status is not None and status != 200:
                self.spots_status.setText(f"❌ POTA server returned HTTP {status}.")
                return
            payload = bytes(reply.readAll()).decode("utf-8", errors="replace")
            spots = json.loads(payload)
            # Validate before touching the table/layer so a bad response
            # never wipes the spots already on screen.
            if not isinstance(spots, list):
                raise ValueError("expected a JSON list of spots")
            spots = [s for s in spots if isinstance(s, dict)]
            self._last_spots = spots
            self._update_spots_layer_and_table(spots)
        except Exception as exc:
            self.spots_status.setText(f"❌ Parse error: {exc}")
        finally:
            reply.deleteLater()

    def _selected_spot_key(self):
        """(callsign, freq) of the selected spot row, or None."""
        row = self.spots_table.currentRow()
        if row < 0 or not self.spots_table.selectionModel().hasSelection():
            return None
        c, f = self.spots_table.item(row, 0), self.spots_table.item(row, 1)
        return (c.text(), f.text()) if c and f else None

    def _update_spots_layer_and_table(self, spots):
        layer = self._ensure_spots_layer()
        pr = layer.dataProvider()
        pr.truncate()

        # Remember the selection so a 60 s auto-refresh doesn't drop it
        keep_key = self._selected_spot_key()
        table = self.spots_table
        table.blockSignals(True)          # no per-row selection callbacks
        table.setUpdatesEnabled(False)    # one repaint instead of one per cell
        table.setRowCount(0)

        home_pt = self._get_home_point()
        features = []
        rows = []

        for spot in spots:
            call  = spot.get("activator", "")
            freq  = str(spot.get("frequency", ""))
            mode  = spot.get("mode", "")
            grid  = spot.get("grid6") or spot.get("grid4") or ""
            band  = freq_khz_to_band(freq)

            # Prefer exact lat/lon from API; fall back to grid centroid
            raw_lat = spot.get("latitude")
            raw_lon = spot.get("longitude")
            if raw_lat is not None and raw_lon is not None:
                try:
                    lat = float(raw_lat)
                    lon = float(raw_lon)
                except (TypeError, ValueError):
                    lat = lon = None
            else:
                lat = lon = None

            if lat is None or lon is None:
                coords = maidenhead_to_latlon(grid)
                if coords is None:
                    continue
                lat, lon = coords

            target_pt = QgsPointXY(lon, lat)

            # Beam heading from Home QTH
            if home_pt is not None:
                sp, lp, dist = self._bearing_and_distance(home_pt, target_pt)
                sp_str   = f"{sp:05.1f}"
                lp_str   = f"{lp:05.1f}"
                dist_str = f"{dist:.0f}"
            else:
                sp = lp = dist = None
                sp_str = lp_str = dist_str = "—"

            feat = QgsFeature(layer.fields())
            feat.setGeometry(QgsGeometry.fromPointXY(target_pt))
            feat.setAttributes([call, freq, band, mode, grid, "POTA", sp, lp, dist])
            features.append(feat)
            rows.append((call, freq, mode, grid, sp_str, lp_str, dist_str, (lat, lon)))

        # Fill the table in one pass (row count set once, not insertRow per spot)
        restore_row = -1
        try:
            table.setRowCount(len(rows))
            for r, (call, freq, mode, grid, sp_str, lp_str, dist_str, ll) in enumerate(rows):
                call_item = QTableWidgetItem(call)
                call_item.setData(Qt.UserRole, ll)   # precise coords for beam
                table.setItem(r, 0, call_item)
                for c, text in enumerate((freq, mode, grid, sp_str, lp_str, dist_str), 1):
                    table.setItem(r, c, QTableWidgetItem(text))
                if keep_key == (call, freq):
                    restore_row = r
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
        self.spots_status.setText(f"✔ Loaded {len(features)} live POTA spots.")

    def on_spot_double_clicked(self, row, _col):
        """Pre-fill Quick Log from the double-clicked spot row."""
        call = self.spots_table.item(row, 0).text()
        freq = self.spots_table.item(row, 1).text()
        mode = self.spots_table.item(row, 2).text()
        grid = self.spots_table.item(row, 3).text()

        self.callsign_edit.setText(call)
        self.freq_edit.setText(freq)
        if mode in MODES:
            self.mode_combo.setCurrentText(mode)
        self.grid_edit.setText(grid)
        self.tabs.setCurrentIndex(0)   # switch to Quick Log tab

        # Keep the highlight beam visible after switching tabs
        call_item = self.spots_table.item(row, 0)
        coords = call_item.data(Qt.UserRole) if call_item else None
        if coords is not None:
            lat, lon = coords
            self._highlight_beam_to(QgsPointXY(lon, lat), call)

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

    def update_greyline(self):
        """Recompute and render the night polygon + subsolar point."""
        self._ensure_greyline_layers()
        now_utc = datetime.now(timezone.utc)
        utc_str = now_utc.strftime("%Y-%m-%d %H:%MZ")
        sub_lat, sub_lon = self._compute_subsolar_point(now_utc)

        # Night hemisphere polygon
        n_pr = self.night_layer.dataProvider()
        n_pr.truncate()
        night_feat = QgsFeature(self.night_layer.fields())
        night_feat.setGeometry(self._build_night_polygon(sub_lat, sub_lon))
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
               if l.customProperty(ROLE_PROPERTY) == "basemap"]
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
        if existing is not None and existing.customProperty("ham_logger/basemap") == choice:
            return
        self._remove_basemap_layers()
        layer = self._make_basemap_layer(choice)
        if layer is None or not layer.isValid():
            self._set_basemap_btn(False)
            self.log_status.setText(f"❌ Could not load basemap: {choice}.")
            return
        layer.setCustomProperty(ROLE_PROPERTY, "basemap")
        layer.setCustomProperty("ham_logger/basemap", choice)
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
        """Stop timers and abort any in-flight network request."""
        self.refresh_timer.stop()
        self.sun_timer.stop()
        self.reply_timer.stop()
        try:
            QgsProject.instance().cleared.disconnect(self._on_project_cleared)
        except (TypeError, RuntimeError):
            pass
        try:
            QgsProject.instance().layersRemoved.disconnect(self._on_layers_removed)
        except (TypeError, RuntimeError):
            pass
        reply = self._active_reply
        if reply is not None:
            # abort() emits finished() synchronously, which re-enters
            # _on_spots_reply; detach first so that handler ignores it.
            self._active_reply = None
            try:
                reply.finished.disconnect(self._on_spots_reply)
            except (TypeError, RuntimeError):
                pass
            reply.abort()
            reply.deleteLater()
