"""Scale-bar placement math. Pure Python plus GDAL/OSR, no QGIS imports, so it can be tested headless.

Idea: a drawn map's scale bar gives a ground distance per pixel. Instead of squeezing the image into a
global CRS (where that scale is only right at one latitude), the raster gets its own projection, centred
on the place it represents. In that CRS the image is plain metres, so the scale bar is true. Moving the
map around the globe only changes the projection centre; the image's metre grid never changes, and QGIS
reprojects it on the fly into whatever the project CRS is, distorting it the way the real Earth would.
"""

import math
from dataclasses import asdict, dataclass, field

# Ground length of one unit, in metres. "league" is the English land league (3 statute miles).
UNITS = {
    "km": 1000.0,
    "m": 1.0,
    "mi": 1609.344,
    "nmi": 1852.0,
    "league": 4828.032,
    "ft": 0.3048,
}

# key -> (label, PROJ template). The local ones are centred on the map, so distortion is smallest at the
# centre. The world ones (WORLD_PROJECTIONS) are for maps of a whole world, true to scale along the equator.
PROJECTIONS = {
    "aeqd": ("Azimuthal equidistant (true distances from centre)",
             "+proj=aeqd +lat_0={lat} +lon_0={lon} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"),
    "sterea": ("Oblique stereographic (conformal: true shapes and angles)",
               "+proj=sterea +lat_0={lat} +lon_0={lon} +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"),
    "laea": ("Lambert azimuthal equal-area (true areas)",
             "+proj=laea +lat_0={lat} +lon_0={lon} +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"),
    "tmerc": ("Transverse Mercator (conformal, best for north-south maps)",
              "+proj=tmerc +lat_0={lat} +lon_0={lon} +k=1 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"),
    "merc": ("Mercator (world maps: true scale on the equator)",
             "+proj=merc +lon_0={lon} +lat_ts=0 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"),
    "eqc": ("Equirectangular / plate carrée (world maps: true scale on the equator)",
            "+proj=eqc +lon_0={lon} +lat_ts=0 +x_0=0 +y_0=0 +datum=WGS84 +units=m +no_defs"),
}
WORLD_PROJECTIONS = ("merc", "eqc")
EQUATOR_M = 40075016.686  # WGS84 equator length

METADATA_DOMAIN = "ANTIQUE_MAP_TOOLS"


def metres_per_pixel(p1, p2, length, unit="km"):
    """Ground metres per image pixel, from the two pixel ends of a scale bar and its drawn length."""
    if unit not in UNITS:
        raise ValueError(f"Unknown unit {unit!r}. Use one of {', '.join(UNITS)}.")
    px = math.hypot(p2[0] - p1[0], p2[1] - p1[1])
    if px <= 0:
        raise ValueError("The two scale-bar points are the same pixel.")
    if length <= 0:
        raise ValueError("Scale-bar length must be positive.")
    return length * UNITS[unit] / px


@dataclass
class Placement:
    """Where and how big a drawn map sits on the globe.

    width, height:  image size in pixels.
    m_per_px:       ground metres per pixel (from the scale bar).
    lat, lon:       where the anchor pixel sits (degrees, WGS84).
    rotation:       degrees the image is turned clockwise on the ground. If the map's north arrow points
                    20 degrees right of straight up, use -20 to bring north to the top.
    projection:     key of PROJECTIONS.
    anchor:         (col, row) pixel placed at lat/lon. None = image centre.
    scale_bar:      the two clicked scale-bar pixels, kept so the check can be re-run.
    bar_length, bar_unit: the scale bar's drawn length.
    """

    width: int
    height: int
    m_per_px: float
    lat: float = 0.0
    lon: float = 0.0
    rotation: float = 0.0
    projection: str = "aeqd"
    anchor: tuple = None
    scale_bar: list = field(default_factory=list)
    bar_length: float = 0.0
    bar_unit: str = "km"

    def anchor_px(self):
        if self.anchor is None:
            return (self.width / 2.0, self.height / 2.0)
        return tuple(self.anchor)

    def geotransform(self):
        """GDAL geotransform from pixel (col, row) to metres in the map's own CRS."""
        s = self.m_per_px
        t = math.radians(self.rotation)
        c, sn = math.cos(t), math.sin(t)
        gt1, gt2 = s * c, -s * sn
        gt4, gt5 = -s * sn, -s * c
        ac, ar = self.anchor_px()
        xc, yc = self.centre_xy()
        gt0 = xc - (gt1 * ac + gt2 * ar)
        gt3 = yc - (gt4 * ac + gt5 * ar)
        return (gt0, gt1, gt2, gt3, gt4, gt5)

    def centre_xy(self):
        """Where lat/lon lands in the map's CRS. (0, 0) for the map-centred projections; for world
        projections (no lat_0) it is the latitude's distance from the equator."""
        if self.projection not in WORLD_PROJECTIONS or self.lat == 0:
            return (0.0, 0.0)
        from osgeo import osr

        src = osr.SpatialReference()
        src.ImportFromEPSG(4326)
        src.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        dst = osr.SpatialReference()
        dst.ImportFromProj4(self.proj4())
        dst.SetAxisMappingStrategy(osr.OAMS_TRADITIONAL_GIS_ORDER)
        lon = ((self.lon + 180.0) % 360.0) - 180.0
        x, y, _ = osr.CoordinateTransformation(src, dst).TransformPoint(lon, self.lat)
        return (x, y)

    def equator_fraction(self):
        """Image width on the ground as a share of the Earth's equator. Near 1 means a whole-world map."""
        return self.width * self.m_per_px / EQUATOR_M

    def proj4(self):
        if self.projection not in PROJECTIONS:
            raise ValueError(f"Unknown projection {self.projection!r}.")
        if not -90.0 <= self.lat <= 90.0:
            raise ValueError("Latitude must be between -90 and 90.")
        lon = ((self.lon + 180.0) % 360.0) - 180.0
        return PROJECTIONS[self.projection][1].format(lat=repr(float(self.lat)), lon=repr(float(lon)))

    def pixel_to_local(self, col, row):
        g = self.geotransform()
        return (g[0] + g[1] * col + g[2] * row, g[3] + g[4] * col + g[5] * row)

    # Stored as GDAL metadata strings in the VRT, so a placed map can be re-opened and moved again.
    def to_metadata(self):
        d = asdict(self)
        out = {}
        for k, v in d.items():
            if k == "anchor":
                out[k] = "" if v is None else f"{v[0]},{v[1]}"
            elif k == "scale_bar":
                out[k] = ";".join(f"{p[0]},{p[1]}" for p in v)
            else:
                out[k] = str(v)
        return out

    @classmethod
    def from_metadata(cls, md):
        def pt(s):
            a, b = s.split(",")
            return (float(a), float(b))

        return cls(
            width=int(md["width"]), height=int(md["height"]), m_per_px=float(md["m_per_px"]),
            lat=float(md.get("lat", 0)), lon=float(md.get("lon", 0)), rotation=float(md.get("rotation", 0)),
            projection=md.get("projection", "aeqd"),
            anchor=pt(md["anchor"]) if md.get("anchor") else None,
            scale_bar=[pt(s) for s in md.get("scale_bar", "").split(";") if s],
            bar_length=float(md.get("bar_length", 0) or 0), bar_unit=md.get("bar_unit", "km"),
        )


def placed_vrt_path(source_path):
    """Where the placed copy of an image goes: next to it, as <name>.placed.vrt."""
    import os

    stem, _ = os.path.splitext(source_path)
    if stem.endswith(".placed"):
        return source_path
    return stem + ".placed.vrt"


def read_placement(path):
    """The Placement stored in a placed VRT, or None if the file isn't one."""
    import os

    from osgeo import gdal

    if not path or not os.path.isfile(path):  # tile services, databases, etc. are never placed maps
        return None
    try:
        ds = gdal.Open(path)
    except RuntimeError:
        return None
    if ds is None:
        return None
    md = ds.GetMetadata(METADATA_DOMAIN) or {}
    ds = None
    if "m_per_px" not in md:
        return None
    return Placement.from_metadata(md)


def write_placed_vrt(source_path, placement, vrt_path=None):
    """Write (or update) a VRT that wraps the source image with the placement's geotransform and CRS.

    The image itself is never modified or copied. Returns the VRT path.
    """
    import os

    from osgeo import gdal, osr

    gdal.UseExceptions()
    vrt_path = vrt_path or placed_vrt_path(source_path)
    srs = osr.SpatialReference()
    srs.ImportFromProj4(placement.proj4())
    wkt = srs.ExportToWkt()

    if os.path.abspath(vrt_path) == os.path.abspath(source_path) or (
        os.path.exists(vrt_path) and read_placement(vrt_path) is not None
    ):
        ds = gdal.Open(vrt_path, gdal.GA_Update)  # move an existing placement in place
    else:
        src = gdal.Open(source_path)
        # Drop any world file / georef the image had; ours replaces it.
        ds = gdal.Translate(vrt_path, src, format="VRT")
        src = None
    ds.SetGeoTransform(placement.geotransform())
    ds.SetProjection(wkt)
    ds.SetMetadata(placement.to_metadata(), METADATA_DOMAIN)
    ds.FlushCache()
    ds = None
    return vrt_path
