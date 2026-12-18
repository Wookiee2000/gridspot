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
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from . import cabrillo as cab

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


def to_log_utc(dt):
    """QDateTime → the log's ISO text, to the minute."""
    return dt.toUTC().toString("yyyy-MM-ddTHH:mm:00") + "Z"


class CabrilloExportDialog(QDialog):

    def __init__(self, parent, values, start, end, rule_label, path, count_fn=None):
        """*values*: header tag → text; *start*/*end*: QDateTime (UTC);
        *count_fn(start_utc, end_utc)* → (QSOs, dupes) for the info line."""
        super().__init__(parent)
        self.setWindowTitle("Ham Logger — Export Cabrillo log")
        self.count_fn = count_fn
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

        # Export options: below the scrolling header fields, always visible
        opts_box = QGroupBox("Export")
        opts = QFormLayout(opts_box)
        opts.setFieldGrowthPolicy(QFormLayout.ExpandingFieldsGrow)
        self.start_edit = self._dt_edit(start)
        self.end_edit = self._dt_edit(end)
        period_row = QHBoxLayout()
        period_row.addWidget(self.start_edit, 1)
        period_row.addWidget(QLabel("to"))
        period_row.addWidget(self.end_edit, 1)
        opts.addRow("Period:", period_row)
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

        scroll = QScrollArea()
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

        self.start_edit.dateTimeChanged.connect(self._update_count)
        self.end_edit.dateTimeChanged.connect(self._update_count)
        self._update_count()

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
                "path": self.output_path()}

    def output_path(self):
        p = self.path_edit.text().strip()
        if p and not os.path.splitext(p)[1]:
            p += ".log"
        return p

    # -- behaviour ---------------------------------------------------------
    def _update_count(self, *_a):
        if self.count_fn is None:
            return
        n, d = self.count_fn(to_log_utc(self.start_edit.dateTime()),
                             to_log_utc(self.end_edit.dateTime()))
        self.count_label.setText(f"{n} QSO{'' if n == 1 else 's'} in the period, "
                                 f"{d} dupe{'' if d == 1 else 's'}")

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
        super().accept()
