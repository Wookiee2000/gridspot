"""
cabrillo_dialog.py — "Export Cabrillo…" dialog: header fields, contest
period, "Leave out dupes" and the output file.  The writing itself is in
cabrillo.py (pure Python) and HamLoggerDockWidget.write_cabrillo().
"""

import os

from qgis.PyQt.QtCore import QDateTime, Qt
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from . import cabrillo as cab
from . import contest_presets as cp

# (tag, label, tooltip) for the free-text header fields, in dialog order
TEXT_FIELDS = [
    ("CALLSIGN", "Callsign:", "The callsign you used in the contest (required)"),
    ("CONTEST", "Contest:", "Contest name as the organisers spell it, e.g. RSGB-80M-CC, "
                            "ARRL-DX-CW, CQ-WW-SSB (A-Z, 0-9 and '-', required)"),
    ("GRID-LOCATOR", "Grid locator:", "Maidenhead locator you operated from (default: "
                                      "your Home QTH)"),
    ("LOCATION", "Location:", "ARRL/RAC section, 'DX' outside the USA and Canada, IOTA "
                              "island name or RDA number, if the contest asks for one"),
    ("CLUB", "Club:", "Club to credit your score to"),
    ("NAME", "Name:", "Your name (up to 75 characters)"),
    ("ADDRESS", "Address:", "Postal address: up to 6 lines of 45 characters"),
    ("EMAIL", "Email:", "Contact email address"),
    ("OPERATORS", "Operators:", "Operator callsigns, separated by spaces; @CALL for the "
                                "host station"),
    ("SOAPBOX", "Soapbox:", "Comments for the organisers (wrapped to 75-character lines)"),
    ("CLAIMED-SCORE", "Claimed score:", "Optional: your claimed score as a whole number"),
]
MULTILINE = {"ADDRESS", "SOAPBOX"}
DATETIME_FMT = "yyyy-MM-dd HH:mm 'UTC'"
IOTA_CONTEST = "RSGB-IOTA"
# IOTA group: CATEGORY-LOCATION values (RSGB Cabrillo page, IOTA note 2)
IOTA_LOCATION_LABELS = [
    ("NON-DXPEDITION", "Island station – fixed"),
    ("DXPEDITION", "Island station – DXpedition"),
    ("WORLD", "World station"),
]


PERIOD_TIP = ("Contest period in UTC (not local time). Both ends are included, to "
              "the minute: a QSO logged during the end minute is exported.")


def fmt_duration(minutes):
    """90 → '1 h 30 min', 2880 → '48 h', 45 → '45 min'."""
    h, m = divmod(int(minutes or 0), 60)
    return " ".join(x for x in (f"{h} h" if h else "", f"{m} min" if m else "") if x) \
        or "0 min"


def to_log_utc(dt):
    """QDateTime → the log's ISO text, to the minute."""
    return dt.toUTC().toString("yyyy-MM-ddTHH:mm:00") + "Z"


class CabrilloExportDialog(QDialog):

    def __init__(self, parent, values, start, end, rule_label, path, count_fn=None,
                 iota=None, duration=None, preset_duration=None,
                 exchange_expected=False):
        """*values*: header tag → text; *start*/*end*: QDateTime (UTC);
        *count_fn(start_utc, end_utc)* → (QSOs, dupes) or (QSOs, dupes,
        outside, missing exchange) for the info line;
        *iota*: starting values for the IOTA group (RSGB IOTA preset only;
        None = no IOTA group); *duration*: minutes in the Duration fields
        (0/None = not set); *preset_duration*: the preset's nominal duration
        (shown as a hint); *exchange_expected*: warn about QSOs in the period
        with no received exchange even if none has one (a preset is in use)."""
        super().__init__(parent)
        self.setWindowTitle("Ham Logger — Export Cabrillo log")
        self.count_fn = count_fn
        self.exchange_expected = exchange_expected
        self.preset_duration = preset_duration or 0
        self.counts = None            # (in period, dupes, outside, missing exchange)
        self.edits, self.combos = {}, {}

        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)

        for tag, label, tip in TEXT_FIELDS:
            if tag == "CONTEST":
                w = QComboBox()
                w.setEditable(True)
                w.addItems(cab.CONTEST_EXAMPLES)
                w.setEditText(values.get(tag, ""))
                w.lineEdit().setPlaceholderText("e.g. RSGB-80M-CC")
            elif tag in MULTILINE:
                w = QPlainTextEdit(values.get(tag, ""))
                w.setFixedHeight(self.fontMetrics().height() * 3 + 12)
                w.setTabChangesFocus(True)
            else:
                w = QLineEdit(values.get(tag, ""))
            w.setToolTip(tip)
            self.edits[tag] = w
            form.addRow(label, w)
            if tag == "CONTEST":
                for ctag, choices in cab.CATEGORY_CHOICES.items():
                    c = QComboBox()
                    for choice in choices:
                        c.addItem(choice or "(not given)", choice)
                    current = values.get(ctag, cab.CATEGORY_DEFAULTS[ctag])
                    c.setCurrentIndex(max(0, c.findData(current)))
                    self.combos[ctag] = c
                    nice = ctag.replace("CATEGORY-", "").capitalize()
                    form.addRow(f"Category {nice.lower()}:", c)
        self.combos["CATEGORY-TRANSMITTER"].setToolTip(
            "Required for multi-operator entries; '(not given)' leaves the tag out")
        self.iota_enabled = iota is not None
        self.iota_box = self._build_iota_group(iota)
        form.addRow(self.iota_box)
        self.edits["CONTEST"].editTextChanged.connect(self._update_iota_visible)
        self._update_iota_visible()

        # Export options: below the scrolling header fields, always visible
        opts_box = QGroupBox("Export")
        opts = QFormLayout(opts_box)
        opts.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        self.start_edit = self._dt_edit(start)
        self.end_edit = self._dt_edit(end)
        self.start_edit.setToolTip("Contest start (UTC), included. " + PERIOD_TIP)
        self.end_edit.setToolTip("Contest end (UTC), included to the minute. " + PERIOD_TIP)
        opts.addRow("Start (UTC):", self.start_edit)
        # Duration helper: end = start + duration − 1 minute (the end minute
        # is included).  Preset durations come from the official rules; type
        # your own for a club or new contest.  0 h 0 min = not linked.
        self.dur_hours = QSpinBox()
        self.dur_hours.setRange(0, 999)
        self.dur_hours.setSuffix(" h")
        self.dur_mins = QSpinBox()
        self.dur_mins.setRange(0, 59)
        self.dur_mins.setSuffix(" min")
        h, m = divmod(int(duration or 0), 60)
        self.dur_hours.setValue(h)
        self.dur_mins.setValue(m)
        dur_tip = ("Contest length. Changing the start or the duration sets the end "
                   "(start + duration, ending on the last included minute); you can "
                   "still edit the end. Enter your own for a club or new contest; "
                   "0 h 0 min leaves the end alone.")
        for w in (self.dur_hours, self.dur_mins):
            w.setToolTip(dur_tip)
        self.duration_hint = QLabel(
            f"(preset: {fmt_duration(self.preset_duration)})" if self.preset_duration
            else "(enter your own)")
        dur_row = QHBoxLayout()
        dur_row.addWidget(self.dur_hours)
        dur_row.addWidget(self.dur_mins)
        dur_row.addWidget(self.duration_hint)
        dur_row.addStretch(1)
        opts.addRow("Duration:", dur_row)
        opts.addRow("End (UTC):", self.end_edit)
        self.period_note = QLabel("UTC. Start and end minutes are both included.")
        self.period_note.setToolTip(PERIOD_TIP)
        opts.addRow("", self.period_note)
        opts.addRow("Dupe rule:", QLabel(f"{rule_label} (from Contest mode)"))
        self.dupes_check = QCheckBox("Leave out dupes")
        self.dupes_check.setChecked(False)
        self.dupes_check.setToolTip(
            "Off (recommended): dupes are written to the log and the organisers' "
            "checking software removes them without penalty. Many contests ask "
            "for dupes to be left in, and removing one wrongly costs a QSO. "
            "Tick only if the contest rules ask you to remove dupes.")
        self.count_label = QLabel("")
        dupes_row = QHBoxLayout()
        dupes_row.addWidget(self.dupes_check)
        dupes_row.addStretch(1)
        dupes_row.addWidget(self.count_label)
        opts.addRow("", dupes_row)
        self.period_info_label = QLabel("")
        self.period_info_label.setWordWrap(True)
        opts.addRow(self.period_info_label)       # spans the row: room for the text

        self.path_edit = QLineEdit(path)
        self.browse_btn = QPushButton("Browse…")
        self.browse_btn.clicked.connect(self._browse)
        path_row = QHBoxLayout()
        path_row.addWidget(self.path_edit, 1)
        path_row.addWidget(self.browse_btn)
        opts.addRow("Save as:", path_row)
        note = QLabel("A dupe sheet is saved alongside: <name>_dupes.txt")
        note.setTextFormat(Qt.PlainText)
        opts.addRow("", note)

        self.scroll = scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setWidget(form_widget)
        scroll.setMinimumWidth(form_widget.sizeHint().width()
                               + scroll.verticalScrollBar().sizeHint().width() + 4)

        self.error_label = QLabel("")
        self.error_label.setStyleSheet("color: #C62828; font-weight: bold;")
        self.error_label.setWordWrap(True)
        self.buttons = QDialogButtonBox()
        self.export_btn = self.buttons.addButton("Export", QDialogButtonBox.AcceptRole)
        self.buttons.addButton(QDialogButtonBox.Cancel)
        self.buttons.accepted.connect(self.accept)
        self.buttons.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addWidget(scroll, 1)
        lay.addWidget(opts_box)
        lay.addWidget(self.error_label)
        lay.addWidget(self.buttons)
        self.resize(600, 860)

        self.start_edit.dateTimeChanged.connect(self._apply_duration)
        self.dur_hours.valueChanged.connect(self._apply_duration)
        self.dur_mins.valueChanged.connect(self._apply_duration)
        self.start_edit.dateTimeChanged.connect(self._update_count)
        self.end_edit.dateTimeChanged.connect(self._update_count)
        self._update_count()

    def _build_iota_group(self, iota):
        """Compact IOTA group: only the header lines the RSGB documents."""
        v = cab.normalise_iota(iota)
        box = QGroupBox("IOTA header lines")
        box.setToolTip("Written for the RSGB IOTA Contest as the RSGB Cabrillo page "
                       "documents (IOTA-ISLAND-NAME, CATEGORY-LOCATION, CATEGORY-TIME, "
                       "CATEGORY-OVERLAY)")
        f = QFormLayout(box)
        f.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        self.iota_location_combo = QComboBox()
        for data, label in IOTA_LOCATION_LABELS:
            self.iota_location_combo.addItem(label, data)
        self.iota_location_combo.setCurrentIndex(
            max(0, self.iota_location_combo.findData(v["location"])))
        self.iota_location_combo.setToolTip(
            "CATEGORY-LOCATION: NON-DXPEDITION (island, fixed), DXPEDITION (island "
            "reached only by boat or air, operators non-resident) or WORLD")
        f.addRow("Station:", self.iota_location_combo)
        self.iota_island_edit = QLineEdit(v["island_name"])
        self.iota_island_edit.setPlaceholderText("e.g. Great Britain")
        self.iota_island_edit.setToolTip(
            "IOTA-ISLAND-NAME: the island's name, not its reference "
            "(left out for World stations)")
        f.addRow("Island name:", self.iota_island_edit)
        self.iota_ref_edit = QLineEdit(v["reference"])
        self.iota_ref_edit.setPlaceholderText("e.g. EU-005")
        self.iota_ref_edit.setToolTip(
            "Your IOTA reference. It has no header line: it is sent in the QSO "
            "lines (Exch Sent, e.g. 001 EU-005); the export checks they match.")
        self.iota_ref_hint = QLabel("")
        self.iota_ref_hint.setStyleSheet("color: #B26A00;")
        self.iota_ref_hint.setWordWrap(True)
        f.addRow("IOTA reference:", self.iota_ref_edit)
        f.addRow("", self.iota_ref_hint)
        self.iota_time_combo = QComboBox()
        for t in cab.IOTA_TIMES:
            self.iota_time_combo.addItem(t.replace("-HOURS", " hours"), t)
        self.iota_time_combo.setCurrentIndex(max(0, self.iota_time_combo.findData(v["time"])))
        self.iota_time_combo.setToolTip("CATEGORY-TIME: 24-HOURS or 12-HOURS "
                                        "(multi-operator entries: 24 hours)")
        f.addRow("Operating time:", self.iota_time_combo)
        self.iota_newcomer_check = QCheckBox("Newcomer (licensed under 3 years)")
        self.iota_newcomer_check.setChecked(v["newcomer"])
        self.iota_newcomer_check.setToolTip(
            "CATEGORY-OVERLAY: NEWCOMER — single operators first licensed less than "
            "3 years before the contest")
        f.addRow("", self.iota_newcomer_check)
        self.iota_location_combo.currentIndexChanged.connect(self._update_iota_fields)
        self.iota_ref_edit.textChanged.connect(self._update_iota_hint)
        self._update_iota_fields()
        return box

    def iota_active(self):
        """IOTA group in use: RSGB IOTA preset and the contest still RSGB-IOTA."""
        return self.iota_enabled and self.text("CONTEST").upper() == IOTA_CONTEST

    def _update_iota_visible(self, *_a):
        self.iota_box.setVisible(self.iota_active())

    def _update_iota_fields(self, *_a):
        island = self.iota_location_combo.currentData() != "WORLD"
        self.iota_island_edit.setEnabled(island)
        self.iota_ref_edit.setEnabled(island)
        self._update_iota_hint()

    def _update_iota_hint(self, *_a):
        ref = self.iota_ref_edit.text().strip()
        island = self.iota_location_combo.currentData() != "WORLD"
        msg = cp.check_iota_ref(ref) if (island and ref) else None
        self.iota_ref_hint.setText(f"Check: {msg}." if msg else "")
        self.iota_ref_hint.setVisible(bool(msg))

    def iota_values(self):
        """IOTA group values, or None when it is not in use."""
        if not self.iota_active():
            return None
        return cab.normalise_iota({
            "location": self.iota_location_combo.currentData(),
            "island_name": self.iota_island_edit.text(),
            "reference": self.iota_ref_edit.text(),
            "time": self.iota_time_combo.currentData(),
            "newcomer": self.iota_newcomer_check.isChecked(),
        })

    def confirm_iota(self, warnings):
        """Ask about doubtful IOTA values: True = export anyway."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Ham Logger — IOTA header lines")
        box.setText("\n".join(warnings))
        box.setInformativeText("Export anyway?")
        export_btn = box.addButton("Export anyway", QMessageBox.AcceptRole)
        cancel_btn = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        return box.clickedButton() is export_btn

    def _dt_edit(self, dt):
        e = QDateTimeEdit()
        e.setTimeSpec(Qt.UTC)
        e.setDisplayFormat(DATETIME_FMT)
        e.setCalendarPopup(True)
        e.setDateTime(dt)
        return e

    # -- values ------------------------------------------------------------
    def text(self, tag):
        w = self.edits[tag]
        if isinstance(w, QComboBox):
            return w.currentText().strip()
        if isinstance(w, QPlainTextEdit):
            return w.toPlainText().strip()
        return w.text().strip()

    def set_text(self, tag, value):
        w = self.edits[tag]
        if isinstance(w, QComboBox):
            w.setEditText(value)
        else:
            w.setPlainText(value) if isinstance(w, QPlainTextEdit) else w.setText(value)

    def header(self):
        h = {tag: self.text(tag) for tag, _l, _t in TEXT_FIELDS}
        h["CALLSIGN"] = h["CALLSIGN"].upper()
        h["CONTEST"] = h["CONTEST"].upper()
        for tag, c in self.combos.items():
            h[tag] = c.currentData()
        return h

    def values(self):
        return {"header": self.header(),
                "start_utc": to_log_utc(self.start_edit.dateTime()),
                "end_utc": to_log_utc(self.end_edit.dateTime()),
                "leave_out_dupes": self.dupes_check.isChecked(),
                "path": self.output_path(),
                "iota": self.iota_values(),
                "duration": self.duration_minutes()}

    def duration_minutes(self):
        return self.dur_hours.value() * 60 + self.dur_mins.value()

    def set_duration(self, minutes):
        h, m = divmod(int(minutes or 0), 60)
        self.dur_mins.setValue(m)
        self.dur_hours.setValue(h)

    def output_path(self):
        p = self.path_edit.text().strip()
        if p and not os.path.splitext(p)[1]:
            p += ".log"
        return p

    # -- behaviour ---------------------------------------------------------
    def _apply_duration(self, *_a):
        """Start or duration changed: end = start + duration (inclusive)."""
        minutes = self.duration_minutes()
        if minutes > 0:
            self.end_edit.setDateTime(self.start_edit.dateTime().addSecs(minutes * 60 - 60))

    def _update_count(self, *_a):
        if self.count_fn is None:
            return
        got = tuple(self.count_fn(to_log_utc(self.start_edit.dateTime()),
                                  to_log_utc(self.end_edit.dateTime())))
        n, d = got[0], got[1]
        outside, missing = (got[2], got[3]) if len(got) >= 4 else (None, 0)
        self.counts = (n, d, outside, missing)
        self.count_label.setText(f"{n} QSO{'' if n == 1 else 's'} in the period, "
                                 f"{d} dupe{'' if d == 1 else 's'}")
        info = []
        if outside is not None:
            info.append(f"{n} to export; {outside} outside the period left out.")
        if self._warn_missing():
            info.append(f"{missing} in the period with no received exchange.")
        if n == 0:
            info.append("No QSOs in the period: check the start and end (UTC).")
        self.period_info_label.setText(" ".join(info))
        self.period_info_label.setStyleSheet(
            "color: #C62828;" if n == 0 else ("color: #B26A00;" if self._warn_missing()
                                              else ""))

    def _warn_missing(self):
        """Missing-exchange warning applies: some QSOs in the period have no
        received exchange, and either others do or a preset expects one."""
        if not self.counts:
            return False
        n, _d, _o, missing = self.counts
        return missing > 0 and (missing < n or self.exchange_expected)

    def confirm_missing_exchange(self, missing, total):
        """Ask about QSOs with no received exchange: True = export anyway."""
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Warning)
        box.setWindowTitle("Ham Logger — missing exchange")
        box.setText(f"{missing} of the {total} QSOs in the period have no received "
                    "exchange. The organisers' checking may not credit them.")
        box.setInformativeText("Export anyway?")
        export_btn = box.addButton("Export anyway", QMessageBox.AcceptRole)
        cancel_btn = box.addButton(QMessageBox.Cancel)
        box.setDefaultButton(cancel_btn)
        box.exec_()
        return box.clickedButton() is export_btn

    def _browse(self):
        p, _ = QFileDialog.getSaveFileName(self, "Save Cabrillo log", self.output_path(),
                                           "Cabrillo logs (*.log);;All files (*)")
        if p:
            self.path_edit.setText(p)

    def problems(self):
        out = []
        if not self.text("CALLSIGN"):
            out.append("Enter your callsign.")
        if not self.text("CONTEST"):
            out.append("Enter the contest name (e.g. RSGB-80M-CC).")
        if self.start_edit.dateTime() >= self.end_edit.dateTime():
            out.append("The period must end after it starts.")
        elif self.counts is not None and self.counts[0] == 0:
            out.append("No QSOs in the period (UTC): nothing to export.")
        if not self.output_path():
            out.append("Choose where to save the log.")
        elif not os.path.isdir(os.path.dirname(os.path.abspath(self.output_path()))):
            out.append("The folder to save in does not exist.")
        return out

    def accept(self):
        problems = self.problems()
        if problems:
            self.error_label.setText(" ".join(problems))
            return
        iota = self.iota_values()
        if iota is not None:
            warnings = cab.iota_warnings(iota, self.header())
            if warnings and not self.confirm_iota(warnings):
                return                      # Cancel: back to the dialog
        if self._warn_missing():
            n, _d, _o, missing = self.counts
            if not self.confirm_missing_exchange(missing, n):
                return                      # Cancel: back to the dialog
        super().accept()
