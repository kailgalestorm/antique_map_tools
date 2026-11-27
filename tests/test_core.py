"""Headless tests for the placement math and VRT writing. Run: tools\test.ps1"""
import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from osgeo import gdal, osr  # noqa: E402

from antique_map_tools.core.placement import (  # noqa: E402
    WORLD_PROJECTIONS, Placement, metres_per_pixel, read_placement, write_placed_vrt, placed_vrt_path)

gdal.UseExceptions()


def geodesic_m(lat1, lon1, lat2, lon2):
    """Ellipsoidal distance on WGS84 (via PROJ's geod through OSR is not exposed, so use Vincenty)."""
    a, f = 6378137.0, 1 / 298.257223563
    b = a * (1 - f)
    L = math.radians(lon2 - lon1)
    U1, U2 = math.atan((1 - f) * math.tan(math.radians(lat1))), math.atan((1 - f) * math.tan(math.radians(lat2)))
    sU1, cU1, sU2, cU2 = math.sin(U1), math.cos(U1), math.sin(U2), math.cos(U2)
    lam = L
    for _ in range(200):
        sl, cl = math.sin(lam), math.cos(lam)
        ss = math.hypot(cU2 * sl, cU1 * sU2 - sU1 * cU2 * cl)
        if ss == 0:
            return 0.0
        cs = sU1 * sU2 + cU1 * cU2 * cl
        sig = math.atan2(ss, cs)
        sa = cU1 * cU2 * sl / ss
        c2a = 1 - sa * sa
        c2sm = cs - 2 * sU1 * sU2 / c2a if c2a else 0
        C = f / 16 * c2a * (4 + f * (4 - 3 * c2a))
        lp = lam
        lam = L + (1 - C) * f * sa * (sig + C * ss * (c2sm + C * cs * (-1 + 2 * c2sm * c2sm)))
        if abs(lam - lp) < 1e-12:
            break
    u2 = c2a * (a * a - b * b) / (b * b)
    A = 1 + u2 / 16384 * (4096 + u2 * (-768 + u2 * (320 - 175 * u2)))
    B = u2 / 1024 * (256 + u2 * (-128 + u2 * (74 - 47 * u2)))
    ds = B * ss * (c2sm + B / 4 * (cs * (-1 + 2 * c2sm * c2sm) - B / 6 * c2sm * (-3 + 4 * ss * ss) * (-3 + 4 * c2sm * c2sm)))
    return b * A * (sig - ds)


def to_lonlat(placement, col, row):
    src = osr.SpatialReference()
    src.ImportFromProj4(placement.proj4())
    dst = osr.SpatialReference()
    dst.ImportFromEPSG(4326)
    dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
    x, y = placement.pixel_to_local(col, row)
    lon, lat, _ = osr.CoordinateTransformation(src, dst).TransformPoint(x, y)
    return lat, lon


class PlacementMath(unittest.TestCase):
    def test_metres_per_pixel(self):
        self.assertAlmostEqual(metres_per_pixel((100, 900), (400, 900), 300, "km"), 1000.0)
        self.assertAlmostEqual(metres_per_pixel((0, 0), (3, 4), 5, "mi"), 1609.344)
        with self.assertRaises(ValueError):
            metres_per_pixel((1, 1), (1, 1), 10)

    def test_geotransform_unrotated_centre_at_origin(self):
        p = Placement(width=1000, height=800, m_per_px=500.0)
        self.assertEqual(p.pixel_to_local(500, 400), (0.0, 0.0))
        x, y = p.pixel_to_local(600, 300)  # right and up
        self.assertAlmostEqual(x, 50000.0)
        self.assertAlmostEqual(y, 50000.0)

    def test_rotation_clockwise(self):
        p = Placement(width=1000, height=1000, m_per_px=1.0, rotation=90)
        x, y = p.pixel_to_local(600, 500)  # image-right should point south after a 90 deg clockwise turn
        self.assertAlmostEqual(x, 0.0, places=6)
        self.assertAlmostEqual(y, -100.0, places=6)

    def test_metadata_round_trip(self):
        p = Placement(width=10, height=20, m_per_px=3.5, lat=41.2, lon=-12.0, rotation=7, projection="sterea",
                      anchor=(2.0, 3.0), scale_bar=[(1.0, 2.0), (5.0, 2.0)], bar_length=100, bar_unit="league")
        self.assertEqual(Placement.from_metadata(p.to_metadata()), p)

    def test_scale_bar_true_at_any_latitude(self):
        """The core promise: the scale bar measures its drawn length on the ellipsoid wherever the map goes."""
        bar = [(200.0, 1700.0), (700.0, 1700.0)]  # 500 px = 300 mi on a 2000x1800 image
        m = metres_per_pixel(bar[0], bar[1], 300, "mi")
        for proj in ("aeqd", "sterea", "laea", "tmerc"):
            for lat, lon, rot in ((0, 0, 0), (45, 10, 0), (68, -150, 30), (-40, 170, -15)):
                p = Placement(2000, 1800, m, lat=lat, lon=lon, rotation=rot, projection=proj, anchor=bar[0])
                a, b = to_lonlat(p, *bar[0]), to_lonlat(p, *bar[1])
                d = geodesic_m(a[0], a[1], b[0], b[1])
                self.assertAlmostEqual(d / (300 * 1609.344), 1.0, delta=0.002, msg=f"{proj} at {lat},{lon}")


class WorldMaps(unittest.TestCase):
    # Michael's Randland world map (1000 x 680 px): scale bar "0-3000 MILES" clicked at these pixels.
    BAR = [(333.0488024530548, 277.86690762635857), (457.8362355936362, 277.86690762635857)]

    def randland(self, unit, projection):
        m = metres_per_pixel(self.BAR[0], self.BAR[1], 3000, unit)
        return Placement(1000, 680, m, lat=0, lon=0, projection=projection, scale_bar=list(self.BAR),
                         bar_length=3000, bar_unit=unit)

    def test_randland_in_miles_and_mercator_spans_the_world(self):
        p = self.randland("mi", "merc")
        self.assertAlmostEqual(p.equator_fraction(), 0.965, delta=0.01)
        left, right = to_lonlat(p, 0, 340), to_lonlat(p, 1000, 340)
        self.assertAlmostEqual(left[0], 0, places=6)  # equator row stays on the equator
        self.assertAlmostEqual(left[1], -173.8, delta=0.5)
        self.assertAlmostEqual(right[1], 173.8, delta=0.5)
        top = to_lonlat(p, 500, 0)
        self.assertTrue(74 < top[0] < 77, top)  # top border ~75.6N; the icecaps sit just inside it

    def test_km_entry_shrinks_it_to_three_fifths(self):
        self.assertAlmostEqual(self.randland("km", "merc").equator_fraction() /
                               self.randland("mi", "merc").equator_fraction(), 1000 / 1609.344)

    def test_world_projection_centre_latitude(self):
        for proj in WORLD_PROJECTIONS:
            p = Placement(1000, 500, 20000.0, lat=30, lon=-60, projection=proj)
            lat, lon = to_lonlat(p, 500, 250)
            self.assertAlmostEqual(lat, 30, places=6, msg=proj)
            self.assertAlmostEqual(lon, -60, places=6, msg=proj)

    def test_world_projection_true_on_equator(self):
        for proj in WORLD_PROJECTIONS:
            p = Placement(1000, 500, 20000.0, projection=proj)
            a, b = to_lonlat(p, 400, 250), to_lonlat(p, 600, 250)
            self.assertAlmostEqual(geodesic_m(*a, *b) / 4_000_000, 1, delta=0.001, msg=proj)


class VrtFile(unittest.TestCase):
    def test_write_move_read(self):
        tmp = tempfile.mkdtemp()
        png = os.path.join(tmp, "drawn map.png")
        drv = gdal.GetDriverByName("MEM")
        mem = drv.Create("", 300, 200, 3, gdal.GDT_Byte)
        gdal.GetDriverByName("PNG").CreateCopy(png, mem)
        mem = None
        p = Placement(300, 200, 1000.0, lat=50, lon=5, scale_bar=[(10, 190), (110, 190)], bar_length=100)
        vrt = write_placed_vrt(png, p)
        self.assertEqual(vrt, placed_vrt_path(png))
        self.assertTrue(vrt.endswith("drawn map.placed.vrt"))
        ds = gdal.Open(vrt)
        self.assertEqual(ds.RasterXSize, 300)
        self.assertEqual(ds.GetGeoTransform(), p.geotransform())
        self.assertIn("+proj=aeqd", ds.GetSpatialRef().ExportToProj4())
        ds = None
        with open(vrt, encoding="utf-8") as fh:
            self.assertIn('relativeToVRT="1"', fh.read())
        # move: same file is updated, not re-created
        p.lat, p.lon, p.rotation = -20.0, 120.0, 12.0
        self.assertEqual(write_placed_vrt(vrt, p), vrt)
        self.assertEqual(read_placement(vrt), p)
        self.assertEqual(gdal.Open(vrt).GetGeoTransform(), p.geotransform())
        self.assertIsNone(read_placement(png))


if __name__ == "__main__":
    unittest.main(verbosity=2)
