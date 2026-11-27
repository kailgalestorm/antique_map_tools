"""Drive the Scale Bar Placer dock and the plugin entry point in an offscreen QGIS. Run: tools\\test.ps1"""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from osgeo import gdal  # noqa: E402
from qgis.core import (  # noqa: E402
    QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY, QgsProject, QgsRasterLayer)
from qgis.gui import QgsMapCanvas  # noqa: E402
from qgis.PyQt.QtCore import Qt  # noqa: E402
from qgis.PyQt.QtWidgets import QMainWindow  # noqa: E402

APP = QgsApplication([], True)
APP.initQgis()

from antique_map_tools.core.placement import UNITS, read_placement  # noqa: E402
from antique_map_tools.qgis_ui.placer_dock import PlacerDock, map_to_pixel, measured_bar  # noqa: E402


class MessageBar:
    def __init__(self):
        self.messages = []

    def pushMessage(self, *a, **k):  # noqa: N802
        self.messages.append(a)


class FakeIface:
    def __init__(self):
        self.win = QMainWindow()
        self.canvas = QgsMapCanvas(self.win)
        self.canvas.resize(800, 600)
        self.bar = MessageBar()
        self.docks, self.menu, self.toolbar = [], [], []

    def mapCanvas(self):  # noqa: N802
        return self.canvas

    def mainWindow(self):  # noqa: N802
        return self.win

    def messageBar(self):  # noqa: N802
        return self.bar

    def addDockWidget(self, area, dock):  # noqa: N802
        self.win.addDockWidget(area, dock)
        self.docks.append(dock)

    def removeDockWidget(self, dock):  # noqa: N802
        self.win.removeDockWidget(dock)
        self.docks.remove(dock)

    def addPluginToRasterMenu(self, menu, action):  # noqa: N802
        self.menu.append(action)

    def removePluginRasterMenu(self, menu, action):  # noqa: N802
        self.menu.remove(action)

    def addToolBarIcon(self, action):  # noqa: N802
        self.toolbar.append(action)

    def removeToolBarIcon(self, action):  # noqa: N802
        if action in self.toolbar:
            self.toolbar.remove(action)


def make_drawn_map(folder, w=2000, h=1500):
    path = os.path.join(folder, "wot world.png")
    mem = gdal.GetDriverByName("MEM").Create("", w, h, 3, gdal.GDT_Byte)
    for b in range(1, 4):
        mem.GetRasterBand(b).Fill(200 - 20 * b)
    gdal.GetDriverByName("PNG").CreateCopy(path, mem)
    return path


def canvas_point_for_pixel(canvas, layer, col, row):
    e = layer.extent()
    x = e.xMinimum() + col / layer.width() * e.width()
    y = e.yMaximum() - row / layer.height() * e.height()
    return canvas.mapSettings().layerToMapCoordinates(layer, QgsPointXY(x, y))


class DockWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        prj = QgsProject.instance()
        prj.clear()
        prj.setCrs(QgsCoordinateReferenceSystem("EPSG:3857"))
        prj.setEllipsoid("EPSG:7030")
        self.iface = FakeIface()
        self.canvas = self.iface.canvas
        self.canvas.setDestinationCrs(prj.crs())
        self.bare = QgsRasterLayer(make_drawn_map(self.tmp), "wot world", "gdal")
        self.assertTrue(self.bare.isValid())
        prj.addMapLayer(self.bare)
        self.canvas.setLayers([self.bare])
        self.canvas.setExtent(self.bare.extent())
        self.dock = PlacerDock(self.iface, self.iface.win)
        self.dock.layer_box.setLayer(self.bare)

    def tearDown(self):
        self.dock.cleanup()
        QgsProject.instance().clear()

    def click_bar(self, a, b):
        self.dock.bar_btn.setChecked(True)
        self.assertIs(self.canvas.mapTool(), self.dock.bar_tool)
        for px in (a, b):
            self.dock.bar_tool._click(canvas_point_for_pixel(self.canvas, self.dock.layer_box.currentLayer(), *px),
                                      Qt.LeftButton)

    def assert_true_at_centre(self, p, crs, miles=300):
        """Scale is exact at the projection centre: a bar-length segment there measures its drawn length."""
        from antique_map_tools.core.placement import Placement

        cx, cy = p.anchor_px()
        half = p.bar_length * UNITS[p.bar_unit] / p.m_per_px / 2
        q = Placement(**{**p.__dict__, "scale_bar": [(cx - half, cy), (cx + half, cy)]})
        metres, _ = measured_bar(q, crs)
        self.assertAlmostEqual(metres / UNITS["mi"], miles, delta=miles * 0.0005)

    def test_scale_place_and_move(self):
        # 1. scale bar: 400 px drawn as 300 miles
        self.click_bar((100, 1400), (500, 1400))
        self.assertFalse(self.dock.bar_btn.isChecked(), "tool should release after two clicks")
        (c1, r1), (c2, r2) = self.dock.bar_px
        self.assertAlmostEqual(c1, 100, places=3)
        self.assertAlmostEqual(r2, 1400, places=3)
        self.dock.length.setValue(300)
        self.dock.unit.setCurrentIndex(self.dock.unit.findData("mi"))
        self.assertAlmostEqual(self.dock._m_per_px(), 300 * 1609.344 / 400)

        # 2. place at 45N 10E
        self.dock.lat.setValue(45)
        self.dock.lon.setValue(10)
        placed = self.dock.apply()
        self.assertIsNotNone(placed, self.dock.result.text())
        self.assertTrue(placed.source().endswith("wot world.placed.vrt"))
        self.assertIn("+proj=aeqd", placed.crs().toProj())
        self.assertIn("lat_0=45", placed.crs().toProj())
        self.assertIs(self.dock.layer_box.currentLayer(), placed)
        node = QgsProject.instance().layerTreeRoot().findLayer(self.bare.id())
        self.assertFalse(node.itemVisibilityChecked(), "bare image should be hidden")
        self.assertIn("✓", self.dock.result.text())
        p = read_placement(placed.source())
        self.assert_true_at_centre(p, placed.crs())
        metres, _ = measured_bar(p, placed.crs())  # bar drawn 1200 km from centre: stretched, within 1%
        self.assertAlmostEqual(metres / UNITS["mi"], 300, delta=3)

        # clicking the scale bar again on the *placed* (rotated later) layer must find the same pixels
        self.canvas.setLayers([placed])
        self.canvas.setExtent(self.canvas.mapSettings().layerExtentToOutputExtent(placed, placed.extent()))
        ms = self.canvas.mapSettings()
        for px in p.scale_bar:
            mp = ms.layerToMapCoordinates(placed, QgsPointXY(*p.pixel_to_local(*px)))
            got = map_to_pixel(self.canvas, placed, mp)
            self.assertAlmostEqual(got[0], px[0], places=3)
            self.assertAlmostEqual(got[1], px[1], places=3)

        # 3. move north and rotate: same layer object, same file, scale still true
        n_layers = len(QgsProject.instance().mapLayers())
        self.dock.lat.setValue(70)
        self.dock.rotation.setValue(25)
        self.dock.projection.setCurrentIndex(self.dock.projection.findData("sterea"))
        self.assertTrue(self.dock.live_timer.isActive(), "live update should be queued")
        self.dock.live_timer.stop()
        self.dock._live_apply()
        self.assertEqual(len(QgsProject.instance().mapLayers()), n_layers)
        self.assertTrue(placed.isValid())
        self.assertIn("+proj=sterea", placed.crs().toProj())
        self.assertIn("lat_0=70", placed.crs().toProj())
        p2 = read_placement(placed.source())
        self.assertEqual((p2.lat, p2.rotation, p2.projection), (70, 25, "sterea"))
        self.assert_true_at_centre(p2, placed.crs())
        metres, _ = measured_bar(p2, placed.crs())
        self.assertAlmostEqual(metres / UNITS["mi"], 300, delta=3)
        ms = self.canvas.mapSettings()
        for px in p2.scale_bar:
            mp = ms.layerToMapCoordinates(placed, QgsPointXY(*p2.pixel_to_local(*px)))
            got = map_to_pixel(self.canvas, placed, mp)
            self.assertAlmostEqual(got[0], px[0], places=2)
            self.assertAlmostEqual(got[1], px[1], places=2)

        # re-selecting the placed layer reloads its settings into the panel
        self.dock.layer_box.setLayer(self.bare)
        self.dock.layer_box.setLayer(placed)
        self.assertEqual(self.dock.lat.value(), 70)
        self.assertEqual(self.dock.unit.currentData(), "mi")
        self.assertEqual(len(self.dock.bar_px), 2)

    def test_pick_centre_on_map(self):
        xf = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), self.canvas.mapSettings().destinationCrs(),
                                    QgsProject.instance())
        self.dock.pick_btn.setChecked(True)
        self.dock._centre_picked(xf.transform(QgsPointXY(-75.5, 39.25)), Qt.LeftButton)
        self.assertAlmostEqual(self.dock.lat.value(), 39.25, places=5)
        self.assertAlmostEqual(self.dock.lon.value(), -75.5, places=5)
        self.assertFalse(self.dock.pick_btn.isChecked())

    def test_apply_without_scale_bar_reports(self):
        self.assertIsNone(self.dock.apply())
        self.assertIn("scale bar", self.dock.result.text())

    def test_planar_project_warns(self):
        QgsProject.instance().setEllipsoid("NONE")
        self.click_bar((0, 0), (100, 0))
        self.dock.length.setValue(10)
        self.assertIsNotNone(self.dock.apply())
        self.assertIn("flat plane", self.dock.result.text())


class WebLayersIgnored(unittest.TestCase):
    def test_xyz_basemap_is_not_offered_and_does_not_crash(self):
        """Regression: an XYZ basemap in the project made the panel try to open its URL as a file."""
        import antique_map_tools

        prj = QgsProject.instance()
        prj.clear()
        uri = "type=xyz&zmin=0&zmax=18&url=https://a.tile.opentopomap.org/{z}/{x}/{y}.png"
        xyz = QgsRasterLayer(uri, "OpenTopoMap", "wms")
        prj.addMapLayer(xyz)
        self.assertIsNone(read_placement(uri))
        iface = FakeIface()
        plugin = antique_map_tools.classFactory(iface)
        plugin.initGui()
        plugin.placer_action.setChecked(True)
        self.assertEqual(iface.bar.messages, [])
        dock = iface.docks[0]
        self.assertIsNone(dock.layer_box.currentLayer(), "the tile layer must not be offered")
        bare = QgsRasterLayer(make_drawn_map(tempfile.mkdtemp()), "drawn", "gdal")
        prj.addMapLayer(bare)
        dock.layer_box.setLayer(bare)
        self.assertIs(dock.layer_box.currentLayer(), bare)
        self.assertEqual(dock.layer_box.count(), 1)
        plugin.unload()
        prj.clear()


class PluginEntry(unittest.TestCase):
    def test_load_toggle_unload(self):
        import antique_map_tools

        iface = FakeIface()
        plugin = antique_map_tools.classFactory(iface)
        plugin.initGui()
        self.assertEqual(len(iface.menu), 2)
        plugin.placer_action.setChecked(True)
        self.assertEqual(len(iface.docks), 1)
        self.assertEqual(iface.bar.messages, [])
        plugin.unload()
        self.assertEqual((iface.menu, iface.toolbar, iface.docks), ([], [], []))


if __name__ == "__main__":
    ok = unittest.main(verbosity=2, exit=False).result.wasSuccessful()
    QgsProject.instance().clear()
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(0 if ok else 1)  # skip QGIS teardown, which can crash offscreen
