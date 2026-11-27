# Antique Map Tools for QGIS

Tools for digitizing hand-drawn, antique and fantasy maps that have no real coordinates.

## Scale Bar Placer
For a scanned map that has a scale bar and nothing else.

1. **Raster ▸ Antique Map Tools ▸ Scale Bar Placer** (or the toolbar icon) opens the panel. Choose the map's raster layer.
2. **Scale bar:** click *Click the two ends of the scale bar*, then click each end on the map. Type what the bar says (km, miles, nautical miles, leagues, metres, feet).
3. **Place on the globe:** type a centre latitude/longitude, or click *Pick the centre on the map*. Set rotation (clockwise; if the map's north arrow leans 20° right, use −20) and a projection:
   - *Azimuthal equidistant* (default): distances from the centre are true.
   - *Oblique stereographic*: true shapes and angles locally.
   - *Lambert azimuthal equal-area*: true areas.
   - *Transverse Mercator*: good for tall north-south maps.
   - *Mercator* and *Equirectangular*: for **world maps** (the panel says so when the image spans 40% or more of the Earth's equator). True scale along the equator. A map-centred projection badly bends a world-sized map.
4. **Place map.** A `<image>.placed.vrt` is written beside the image (the image itself is untouched) and added as a layer. The bare image is hidden.
5. Change the latitude, longitude, rotation or projection to move it. With *Move the placed map as I change these* on, it moves live. The panel shows what the scale bar measures on the ellipsoid.

**Why it stays true:** the map gets its own projection centred where you put it, so its scale is exact at the centre wherever it goes, and QGIS bends it into the project CRS the way the real Earth would. Very large maps can't be exact everywhere (no flat map of a round Earth can be); the panel says so when the bar is drawn far from the centre.

**Measure tool tip:** set *Project ▸ Properties ▸ General ▸ Ellipsoid* to WGS 84 (not *None*), or the Measure tool measures on the flat project CRS.
