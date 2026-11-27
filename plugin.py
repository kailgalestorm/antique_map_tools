"""QGIS plugin entry: menu/toolbar actions for Antique Map Tools."""

import os

from qgis.core import Qgis
from qgis.PyQt.QtCore import Qt
from qgis.PyQt.QtGui import QIcon
from qgis.PyQt.QtWidgets import QAction, QMessageBox

ICON = os.path.join(os.path.dirname(__file__), "icon.svg")
MENU = "&Antique Map Tools"


class AntiqueMapToolsPlugin:
    def __init__(self, iface):
        self.iface = iface
        self.actions = []
        self.dock = None
        self.placer_action = None

    def initGui(self):  # noqa: N802
        self.placer_action = QAction(QIcon(ICON), "Scale Bar Placer", self.iface.mainWindow())
        self.placer_action.setCheckable(True)
        self.placer_action.setToolTip("Size a drawn map from its scale bar, then move it around the globe")
        self.placer_action.toggled.connect(self._toggle_placer)
        about = QAction("About", self.iface.mainWindow())
        about.triggered.connect(self._about)
        for a in (self.placer_action, about):
            self.iface.addPluginToRasterMenu(MENU, a)
            self.actions.append(a)
        self.iface.addToolBarIcon(self.placer_action)

    def unload(self):
        for a in self.actions:
            self.iface.removePluginRasterMenu(MENU, a)
            self.iface.removeToolBarIcon(a)
        self.actions = []
        if self.dock is not None:
            self.dock.cleanup()
            self.iface.removeDockWidget(self.dock)
            self.dock.deleteLater()
            self.dock = None

    def _toggle_placer(self, on):
        try:
            if self.dock is None:
                from .qgis_ui.placer_dock import PlacerDock

                self.dock = PlacerDock(self.iface, self.iface.mainWindow())
                self.dock.visibilityChanged.connect(self.placer_action.setChecked)
                self.iface.addDockWidget(Qt.RightDockWidgetArea, self.dock)
            self.dock.setVisible(on)
        except Exception as exc:  # noqa: BLE001
            self.iface.messageBar().pushMessage("Antique Map Tools", str(exc), Qgis.Critical)

    def _about(self):
        QMessageBox.about(self.iface.mainWindow(), "Antique Map Tools",
                          "Tools for digitizing hand-drawn, antique and fantasy maps.<br><br>"
                          "<b>Scale Bar Placer</b>: size a map from its drawn scale bar and move it around "
                          "the globe in its own map-centred projection, so the scale stays true.")
