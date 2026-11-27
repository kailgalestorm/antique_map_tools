"""Scale Bar Placer: size a drawn map from its scale bar, then move it around the globe.

The raster gets its own projection centred where you put it (see core/placement.py), written as a
<name>.placed.vrt beside the image. The image itself is never changed.
"""

import math
import os

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsDataProvider,
    QgsDistanceArea,
    QgsMapLayerProxyModel,
    QgsPointXY,
    QgsProject,
    QgsProviderRegistry,
    QgsRasterLayer,
    QgsRectangle,
    QgsWkbTypes,
)
from qgis.gui import QgsDockWidget, QgsMapLayerComboBox, QgsMapToolEmitPoint, QgsRubberBand, QgsVertexMarker
from qgis.PyQt.QtCore import Qt, QTimer, pyqtSignal
from qgis.PyQt.QtGui import QColor
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from ..core.placement import EQUATOR_M, PROJECTIONS, UNITS, WORLD_PROJECTIONS, Placement, metres_per_pixel, read_placement, write_placed_vrt

WGS84 = QgsCoordinateReferenceSystem("EPSG:4326")
UNIT_LABELS = {"km": "kilometres", "m": "metres", "mi": "miles", "nmi": "nautical miles",
               "league": "leagues (3 mi)", "ft": "feet"}


def layer_file(layer):
    return layer.source().split("|")[0]


def map_to_pixel(canvas, layer, point):
    """Canvas point -> (col, row) in the layer's image, for georeferenced, rotated or bare images."""
    from osgeo import gdal

    lp = canvas.mapSettings().mapToLayerCoordinates(layer, point)
    try:
        ds = gdal.Open(layer_file(layer))
    except RuntimeError:
        ds = None
    gt = ds.GetGeoTransform(can_return_null=True) if ds is not None else None
    ds = None
    if gt is not None:
        inv = gdal.InvGeoTransform(gt)
        if inv is not None:
            return (inv[0] + inv[1] * lp.x() + inv[2] * lp.y(), inv[3] + inv[4] * lp.x() + inv[5] * lp.y())
    e = layer.extent()  # bare image: QGIS lays it out over its pixel extent
    return ((lp.x() - e.xMinimum()) / e.width() * layer.width(),
            (e.yMaximum() - lp.y()) / e.height() * layer.height())


def measured_bar(placement, crs, project=None):
    """Ellipsoidal length of the placed scale bar, in metres, the way QGIS's Measure tool sees it.

    Returns (metres, ellipsoid_used). Uses the project's ellipsoid, or WGS84 if the project has none.
    """
    project = project or QgsProject.instance()
    da = QgsDistanceArea()
    da.setSourceCrs(crs, project.transformContext())
    ell = project.ellipsoid()
    if not ell or ell.upper() == "NONE":
        ell = "EPSG:7030"
    da.setEllipsoid(ell)
    a, b = (placement.pixel_to_local(*p) for p in placement.scale_bar[:2])
    return da.measureLine(QgsPointXY(*a), QgsPointXY(*b)), ell


class TwoClickTool(QgsMapToolEmitPoint):
    """Collect two clicks, drawing a line between them."""

    picked = pyqtSignal(object, object)

    def __init__(self, canvas):
        super().__init__(canvas)
        self.points = []
        self.band = QgsRubberBand(canvas, QgsWkbTypes.LineGeometry)
        self.band.setColor(QColor(220, 30, 30))
        self.band.setWidth(2)
        self.markers = []
        self.canvasClicked.connect(self._click)

    def _click(self, point, _button):
        if len(self.points) == 2:
            self.clear()
        self.points.append(QgsPointXY(point))
        m = QgsVertexMarker(self.canvas())
        m.setCenter(point)
        m.setColor(QColor(220, 30, 30))
        m.setIconType(QgsVertexMarker.ICON_CROSS)
        m.setIconSize(12)
        self.markers.append(m)
        self.band.addPoint(QgsPointXY(point))
        if len(self.points) == 2:
            self.picked.emit(self.points[0], self.points[1])

    def clear(self):
        self.points = []
        self.band.reset(QgsWkbTypes.LineGeometry)
        for m in self.markers:
            self.canvas().scene().removeItem(m)
        self.markers = []


class PlacerDock(QgsDockWidget):
    def __init__(self, iface, parent=None):
        super().__init__("Scale Bar Placer", parent)
        self.setObjectName("AntiqueMapToolsScaleBarPlacer")
        self.iface = iface
        self.canvas = iface.mapCanvas()
        self.bar_px = []  # two (col, row) pixels
        self._loading = False

        self.bar_tool = TwoClickTool(self.canvas)
        self.bar_tool.picked.connect(self._bar_picked)
        self.pick_tool = QgsMapToolEmitPoint(self.canvas)
        self.pick_tool.canvasClicked.connect(self._centre_picked)
        self.live_timer = QTimer(self)
        self.live_timer.setSingleShot(True)
        self.live_timer.setInterval(250)
        self.live_timer.timeout.connect(self._live_apply)

        w = QWidget()
        root = QVBoxLayout(w)

        top = QFormLayout()
        self.layer_box = QgsMapLayerComboBox()
        self.layer_box.setFilters(QgsMapLayerProxyModel.RasterLayer)
        # Only image files can be placed: hide tile services (XYZ/WMS), databases, etc.
        self.layer_box.setExcludedProviders([p for p in QgsProviderRegistry.instance().providerList() if p != "gdal"])
        top.addRow("Drawn map", self.layer_box)
        root.addLayout(top)

        g1 = QGroupBox("1 · Scale bar")
        f1 = QFormLayout(g1)
        self.bar_btn = QPushButton("Click the two ends of the scale bar")
        self.bar_btn.setCheckable(True)
        f1.addRow(self.bar_btn)
        self.bar_label = QLabel("Not measured yet")
        f1.addRow("Bar in image", self.bar_label)
        row = QHBoxLayout()
        self.length = QDoubleSpinBox()
        self.length.setRange(0.0, 1e9)
        self.length.setDecimals(3)
        self.length.setValue(100.0)
        self.unit = QComboBox()
        for k in UNITS:
            self.unit.addItem(UNIT_LABELS[k], k)
        row.addWidget(self.length, 1)
        row.addWidget(self.unit, 1)
        f1.addRow("Bar says", row)
        self.scale_label = QLabel("")
        self.scale_label.setWordWrap(True)
        f1.addRow("Ground size", self.scale_label)
        root.addWidget(g1)

        g2 = QGroupBox("2 · Place on the globe")
        f2 = QFormLayout(g2)
        self.lat = QDoubleSpinBox()
        self.lat.setRange(-89.999999, 89.999999)
        self.lat.setDecimals(6)
        self.lon = QDoubleSpinBox()
        self.lon.setRange(-540.0, 540.0)
        self.lon.setDecimals(6)
        self.lon.setWrapping(True)
        for sb in (self.lat, self.lon):
            sb.setSingleStep(0.5)
        f2.addRow("Centre latitude", self.lat)
        f2.addRow("Centre longitude", self.lon)
        self.pick_btn = QPushButton("Pick the centre on the map")
        self.pick_btn.setCheckable(True)
        f2.addRow(self.pick_btn)
        self.rotation = QDoubleSpinBox()
        self.rotation.setRange(-360.0, 360.0)
        self.rotation.setDecimals(2)
        self.rotation.setWrapping(True)
        self.rotation.setSuffix("° clockwise")
        f2.addRow("Rotation", self.rotation)
        self.projection = QComboBox()
        for k, (label, _) in PROJECTIONS.items():
            self.projection.addItem(label, k)
        f2.addRow("Projection", self.projection)
        self.live = QCheckBox("Move the placed map as I change these")
        self.live.setChecked(True)
        f2.addRow(self.live)
        root.addWidget(g2)

        self.apply_btn = QPushButton("Place map")
        self.apply_btn.setDefault(True)
        root.addWidget(self.apply_btn)
        self.result = QLabel("")
        self.result.setWordWrap(True)
        self.result.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.result)
        help_ = QLabel(
            "<small>The map gets its own projection centred on the point you choose, so its scale bar "
            "stays true wherever you move it, and QGIS bends it correctly into the project CRS. "
            "A <i>.placed.vrt</i> is written beside the image; the image is not changed.</small>")
        help_.setWordWrap(True)
        root.addWidget(help_)
        root.addStretch(1)
        self.setWidget(w)

        self.bar_btn.toggled.connect(self._toggle_bar_tool)
        self.pick_btn.toggled.connect(self._toggle_pick_tool)
        self.length.valueChanged.connect(self._update_scale_label)
        self.unit.currentIndexChanged.connect(self._update_scale_label)
        self.projection.currentIndexChanged.connect(self._update_scale_label)
        self.apply_btn.clicked.connect(self.apply)
        self.layer_box.layerChanged.connect(self._layer_changed)
        for sig in (self.lat.valueChanged, self.lon.valueChanged, self.rotation.valueChanged,
                    self.projection.currentIndexChanged, self.length.valueChanged, self.unit.currentIndexChanged):
            sig.connect(self._maybe_live)
        self.canvas.mapToolSet.connect(self._tool_changed)
        self._layer_changed(self.layer_box.currentLayer())

    # ---- map tools -------------------------------------------------------------------------------
    def _toggle_bar_tool(self, on):
        if on:
            self.pick_btn.setChecked(False)
            self.bar_tool.clear()
            self.canvas.setMapTool(self.bar_tool)
        elif self.canvas.mapTool() is self.bar_tool:
            self.canvas.unsetMapTool(self.bar_tool)

    def _toggle_pick_tool(self, on):
        if on:
            self.bar_btn.setChecked(False)
            self.canvas.setMapTool(self.pick_tool)
        elif self.canvas.mapTool() is self.pick_tool:
            self.canvas.unsetMapTool(self.pick_tool)

    def _tool_changed(self, new, _old=None):
        if new is not self.bar_tool:
            self.bar_btn.setChecked(False)
        if new is not self.pick_tool:
            self.pick_btn.setChecked(False)

    def _bar_picked(self, p1, p2):
        layer = self.layer_box.currentLayer()
        if layer is None:
            return
        self.set_scale_bar_pixels(map_to_pixel(self.canvas, layer, p1), map_to_pixel(self.canvas, layer, p2))
        self.bar_btn.setChecked(False)

    def _centre_picked(self, point, _button):
        xf = QgsCoordinateTransform(self.canvas.mapSettings().destinationCrs(), WGS84, QgsProject.instance())
        ll = xf.transform(point)
        self._loading = True
        self.lat.setValue(ll.y())
        self.lon.setValue(ll.x())
        self._loading = False
        self.pick_btn.setChecked(False)
        self._maybe_live()

    # ---- state -----------------------------------------------------------------------------------
    def set_scale_bar_pixels(self, a, b):
        self.bar_px = [tuple(map(float, a)), tuple(map(float, b))]
        self.bar_label.setText(f"{math.dist(a, b):.1f} px  (from {a[0]:.0f},{a[1]:.0f} to {b[0]:.0f},{b[1]:.0f})")
        self._update_scale_label()
        self._maybe_live()

    def _m_per_px(self):
        if len(self.bar_px) != 2:
            return None
        try:
            return metres_per_pixel(self.bar_px[0], self.bar_px[1], self.length.value(), self.unit.currentData())
        except ValueError:
            return None

    def _update_scale_label(self):
        m = self._m_per_px()
        layer = self.layer_box.currentLayer()
        if m is None or layer is None:
            self.scale_label.setText("")
            return
        u = self.unit.currentData()
        w, h = layer.width() * m / UNITS[u], layer.height() * m / UNITS[u]
        text = f"{m:,.1f} m per pixel · whole image {w:,.0f} × {h:,.0f} {u}"
        share = layer.width() * m / EQUATOR_M
        if share >= 0.4:
            text += f" ({share:.0%} of the Earth's equator)"
            if self.projection.currentData() not in WORLD_PROJECTIONS:
                text += ("<br><b>This is a world-sized map.</b> Choose a world projection (Mercator or "
                         "Equirectangular) below; a map-centred one will bend it badly.")
        self.scale_label.setText(text)

    def _layer_changed(self, layer):
        self.bar_tool.clear()
        self.result.setText("")
        p = read_placement(layer_file(layer)) if layer is not None else None
        if p is None:
            self.bar_px = []
            self.bar_label.setText("Not measured yet")
            self._update_scale_label()
            return
        self._loading = True
        self.lat.setValue(p.lat)
        self.lon.setValue(p.lon)
        self.rotation.setValue(p.rotation)
        self.projection.setCurrentIndex(max(0, self.projection.findData(p.projection)))
        if p.bar_length:
            self.length.setValue(p.bar_length)
            self.unit.setCurrentIndex(max(0, self.unit.findData(p.bar_unit)))
        if len(p.scale_bar) == 2:
            self.set_scale_bar_pixels(*p.scale_bar)
        self._loading = False
        self._report(layer, p)

    def placement(self, layer):
        m = self._m_per_px()
        if m is None:
            raise ValueError("Measure the scale bar first (step 1), and give it a length.")
        return Placement(
            width=layer.width(), height=layer.height(), m_per_px=m, lat=self.lat.value(), lon=self.lon.value(),
            rotation=self.rotation.value(), projection=self.projection.currentData(), anchor=None,
            scale_bar=list(self.bar_px), bar_length=self.length.value(), bar_unit=self.unit.currentData())

    # ---- apply -----------------------------------------------------------------------------------
    def _maybe_live(self, *_):
        if self._loading or not self.live.isChecked():
            return
        layer = self.layer_box.currentLayer()
        if layer is not None and read_placement(layer_file(layer)) is not None:
            self.live_timer.start()

    def _live_apply(self):
        try:
            self.apply(zoom=False)
        except Exception:  # noqa: BLE001 - live updates stay quiet; the Place button reports errors
            pass

    def apply(self, zoom=True):
        """Write the placement and show it. Returns the placed layer."""
        layer = self.layer_box.currentLayer()
        try:
            if layer is None:
                raise ValueError("Choose the drawn map's raster layer.")
            p = self.placement(layer)
            src = layer_file(layer)
            already = read_placement(src) is not None
        except Exception as exc:  # noqa: BLE001
            self.result.setText(f"<span style='color:#c0392b'>{exc}</span>")
            return None

        opts = QgsDataProvider.ProviderOptions()
        opts.transformContext = QgsProject.instance().transformContext()
        renderer = None
        if already:
            # QGIS keeps the VRT open and would keep showing (or write back) the old placement,
            # so let go of the file while it is rewritten.
            renderer = layer.renderer().clone() if layer.renderer() else None
            layer.setDataSource("", layer.name(), "gdal", opts)
        try:
            vrt = write_placed_vrt(src, p)
        except Exception as exc:  # noqa: BLE001
            if already:
                layer.setDataSource(src, layer.name(), "gdal", opts)
                if renderer is not None:
                    layer.setRenderer(renderer)
            self.result.setText(f"<span style='color:#c0392b'>{exc}</span>")
            return None

        if already:
            layer.setDataSource(vrt, layer.name(), "gdal", opts)
            if renderer is not None:
                layer.setRenderer(renderer)
            placed = layer
            zoom = False
        else:
            placed = QgsRasterLayer(vrt, f"{layer.name()} (placed)", "gdal")
            if not placed.isValid():
                self.result.setText(f"<span style='color:#c0392b'>QGIS could not open {vrt}</span>")
                return None
            QgsProject.instance().addMapLayer(placed)
            node = QgsProject.instance().layerTreeRoot().findLayer(layer.id())
            if node is not None:
                node.setItemVisibilityChecked(False)  # the bare image is in pixel units; hide it
            self._loading = True
            self.layer_box.setLayer(placed)
            self._loading = False
        self.bar_tool.clear()
        placed.triggerRepaint()
        if zoom:
            self._zoom_to(placed)
        self._report(placed, p)
        return placed

    def _zoom_to(self, layer):
        xf = QgsCoordinateTransform(layer.crs(), self.canvas.mapSettings().destinationCrs(), QgsProject.instance())
        try:
            ext = xf.transformBoundingBox(layer.extent())
        except Exception:  # noqa: BLE001
            return
        ext.scale(1.1)
        self.canvas.setExtent(QgsRectangle(ext))
        self.canvas.refresh()

    def _report(self, layer, p):
        if len(p.scale_bar) != 2 or not p.bar_length:
            return
        metres, ell = measured_bar(p, layer.crs())
        got = metres / UNITS[p.bar_unit]
        err = abs(got / p.bar_length - 1) * 100
        tick = "✓" if err < 0.5 else "⚠"
        msg = (f"{tick} The scale bar measures <b>{got:,.2f} {p.bar_unit}</b> on the {ell} ellipsoid "
               f"(drawn: {p.bar_length:g}, off by {err:.2f}%).<br>"
               f"Centre {p.lat:.4f}, {p.lon:.4f} · <small>{os.path.basename(layer_file(layer))}</small>")
        if err >= 0.5:
            where = "along the equator" if p.projection in WORLD_PROJECTIONS else "at the map centre"
            msg += (f"<br><small>The scale is exact {where}. Your bar is drawn away from that, and on a round "
                    "Earth every projection stretches distances elsewhere, so a large map's bar can't be exact "
                    "everywhere.</small>")
            if p.projection not in WORLD_PROJECTIONS and p.equator_fraction() >= 0.4:
                msg += ("<br><b>This map is world-sized: try Mercator or Equirectangular.</b>")
        proj_ell = QgsProject.instance().ellipsoid()
        if not proj_ell or proj_ell.upper() == "NONE":
            msg += ("<br><small>Your project measures on a flat plane (Project ▸ Properties ▸ General ▸ "
                    "Ellipsoid = None), so the Measure tool won't show this. Pick an ellipsoid such as WGS 84.</small>")
        self.result.setText(msg)

    def cleanup(self):
        self.live_timer.stop()
        for tool in (self.bar_tool, self.pick_tool):
            if self.canvas.mapTool() is tool:
                self.canvas.unsetMapTool(tool)
        self.bar_tool.clear()
        self.canvas.scene().removeItem(self.bar_tool.band)
        try:
            self.canvas.mapToolSet.disconnect(self._tool_changed)
        except TypeError:
            pass
