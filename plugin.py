from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtWidgets import QAction
from .dock_widget import HamLoggerDockWidget


class HamLoggerPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.action = None
        self.dock_widget = None

    def initGui(self):
        self.action = QAction("Ham Logger", self.iface.mainWindow())
        self.action.setCheckable(True)
        self.action.triggered.connect(self.toggle_dock)
        self.iface.addToolBarIcon(self.action)
        self.iface.addPluginToMenu("&Ham Logger", self.action)

    def toggle_dock(self, checked):
        if self.dock_widget is None:
            self.dock_widget = HamLoggerDockWidget(self.iface)
            self.dock_widget.visibilityChanged.connect(self._on_visibility_changed)
            self.iface.addDockWidget(Qt.RightDockWidgetArea, self.dock_widget)
        self.dock_widget.setVisible(checked)

    def _on_visibility_changed(self, visible):
        if self.action is not None:
            self.action.setChecked(visible)

    def unload(self):
        if self.dock_widget is not None:
            self.dock_widget.cleanup()
            self.iface.removeDockWidget(self.dock_widget)
            self.dock_widget.deleteLater()
            self.dock_widget = None
        if self.action is not None:
            self.iface.removePluginMenu("&Ham Logger", self.action)
            self.iface.removeToolBarIcon(self.action)
            self.action = None
