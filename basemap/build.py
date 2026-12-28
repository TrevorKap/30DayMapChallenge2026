"""Writes light.json, dark.json and satellite.json: keyless base maps shared by the pages in this repo.

light/dark draw OpenFreeMap vector tiles (OpenMapTiles schema, OpenStreetMap data). Layer ids follow
the Mapbox light/dark naming (land, water, road-simple, settlement-major-label...) because each page
mutes the base map by matching those names. Run: python build.py
"""
import json

T = "https://tiles.openfreemap.org"
SRC = {"composite": {"type": "vector", "url": T + "/planet"}}
NAME = ["coalesce", ["get", "name_en"], ["get", "name"]]
MAJOR, MID = ["motorway", "trunk", "primary"], ["secondary", "tertiary"]
SMALL = ["minor", "service", "track", "raceway", "busway"]
PATHS = ["path", "pier"]


def z(*stops, base=1):
    return ["interpolate", ["exponential", base] if base != 1 else ["linear"], ["zoom"], *stops]


def road_w(big, mid, small, z0=5, w0=(.45, .06, 0), z18=(19.2, 15.6, 7.2)):
    m = lambda a, b, c: ["match", ["get", "class"], MAJOR, a, MID, b, c]
    return z(z0, m(*w0), 13, m(big, mid, small), 18, m(*z18), 22, m(*[v * 8 for v in z18]), base=1.5)


def style(p):
    line = lambda id, sl, f, paint, mn=0, **lay: {
        "id": id, "type": "line", "source": "composite", "source-layer": sl, "minzoom": mn, "filter": f,
        "layout": {"line-join": "round", "line-cap": "round", **lay}, "paint": paint}
    fill = lambda id, sl, paint, mn=0, f=None: {
        "id": id, "type": "fill", "source": "composite", "source-layer": sl, "minzoom": mn,
        **({"filter": f} if f else {}), "paint": paint}

    def label(id, sl, f, color, size, mn=0, mx=24, halo=1, font="Regular", opacity=1, **lay):
        return {"id": id, "type": "symbol", "source": "composite", "source-layer": sl, "minzoom": mn, "maxzoom": mx,
                "filter": f, "layout": {"text-field": NAME, "text-font": ["Noto Sans " + font], "text-size": size,
                                        "text-max-width": 7, **lay},
                "paint": {"text-color": color, "text-halo-color": p["halo"], "text-halo-width": halo, "text-opacity": opacity}}

    cls = lambda *c: ["match", ["get", "class"], list(c), True, False]
    is_line = ["match", ["geometry-type"], ["LineString", "MultiLineString"], True, False]
    drawn = cls(*MAJOR, *MID, *SMALL)
    at = lambda b: ["==", ["coalesce", ["get", "brunnel"], ""], b]
    ground = ["match", ["coalesce", ["get", "brunnel"], ""], ["bridge", "tunnel"], False, True]
    land_border = ["!=", ["get", "maritime"], 1]
    lvl = lambda n: ["all", ["==", ["get", "admin_level"], n], land_border, ["!=", ["get", "disputed"], 1]]
    path_w = z(13, .5, 14, 1, 15, 1, 18, 4, base=1.5)
    road = road_w(2.4, 1.5, .6)
    rank = ["get", "rank"]
    return {"version": 8, "name": p["name"], "sources": SRC,
            "glyphs": T + "/fonts/{fontstack}/{range}.pbf",
            "layers": [
        {"id": "land", "type": "background", "paint": {"background-color": p["land"]}},
        fill("national-park", "park", {"fill-color": p["use"], "fill-opacity": z(5, 0, 6, .6, 12, .2)}, 5),
        fill("landuse", "landuse", {"fill-color": p["use"], "fill-opacity": z(8, .5, 12, .8)}, 5,
             ["match", ["get", "class"], ["residential", "suburb", "neighbourhood", "quarter"], False, True]),
        fill("landcover", "landcover", {"fill-color": p["use"], "fill-opacity": z(8, .2, 12, .8)}, 5),
        line("waterway", "waterway", ["!=", ["get", "brunnel"], "tunnel"],
             {"line-color": p["water"], "line-width": z(9, .1, 20, 8, base=1.3), "line-opacity": z(8, 0, 8.5, 1)}, 8),
        fill("water", "water", {"fill-color": p["water"]}, 0, ["!=", ["get", "brunnel"], "tunnel"]),
        fill("land-structure-polygon", "transportation", {"fill-color": p["land"]}, 13,
             ["match", ["geometry-type"], ["Polygon", "MultiPolygon"], True, False]),
        fill("aeroway-polygon", "aeroway", {"fill-color": p["aero"], "fill-opacity": z(10, 0, 11, 1)}, 11,
             ["all", ["match", ["geometry-type"], ["Polygon", "MultiPolygon"], True, False], cls("runway", "taxiway", "apron", "helipad")]),
        line("aeroway-line", "aeroway", is_line, {"line-color": p["aero"], "line-width": z(9, .5, 18, 50, base=1.5)}, 9),
        fill("building", "building", {"fill-color": p["bldg"], "fill-outline-color": p["bldg_edge"],
                                      "fill-opacity": z(15, 0, 16, 1)}, 15),
        line("tunnel-path", "transportation", ["all", cls(*PATHS), at("tunnel")], {"line-color": p["tunnel"], "line-width": path_w}, 14),
        line("tunnel-simple", "transportation", ["all", drawn, at("tunnel")], {"line-color": p["tunnel"], "line-width": road}, 13),
        line("road-path", "transportation", ["all", is_line, cls(*PATHS), ground], {"line-color": p["road"], "line-width": path_w}, 12),
        {**line("road-simple-low", "transportation", ["all", is_line, drawn, ["!", at("tunnel")]], {"line-color": p["road"], "line-width": road}, 5), "maxzoom": 13},
        line("road-simple", "transportation", ["all", is_line, drawn, ground], {"line-color": p["road"], "line-width": road}, 13),
        line("road-rail", "transportation", cls("rail", "transit"), {"line-color": p["rail"], "line-width": z(14, .5, 20, 1, base=1.5)}, 13),
        line("bridge-path", "transportation", ["all", is_line, cls(*PATHS), at("bridge")], {"line-color": p["road"], "line-width": path_w}, 14),
        line("bridge-case-simple", "transportation", ["all", is_line, drawn, at("bridge")],
             {"line-color": p["land"], "line-width": road_w(3.6, 2.4, 1.5, z18=(21.6, 18, 9.6))}, 13, **{"line-cap": "butt"}),
        line("bridge-simple", "transportation", ["all", is_line, drawn, at("bridge")], {"line-color": p["road"], "line-width": road}, 13),
        line("admin-1-boundary-bg", "boundary", lvl(4), {"line-color": p["edge_bg"], "line-width": z(3, 3, 12, 6), "line-opacity": z(7, 0, 8, .5)}, 7),
        line("admin-0-boundary-bg", "boundary", lvl(2), {"line-color": p["edge_bg"], "line-width": z(3, 5.2, 12, 10.4), "line-opacity": z(3, 0, 4, .5)}, 1),
        line("admin-1-boundary", "boundary", lvl(4), {"line-color": p["edge1"], "line-width": z(3, .3, 12, 1.5),
              "line-dasharray": ["step", ["zoom"], ["literal", [2, 0]], 7, ["literal", [6, 2, 2, 2]]]}, 2),
        line("admin-0-boundary", "boundary", lvl(2), {"line-color": p["edge0"], "line-width": z(3, .65, 12, 2.6)}, 1),
        line("admin-0-boundary-disputed", "boundary",
             ["all", ["==", ["get", "admin_level"], 2], land_border, ["==", ["get", "disputed"], 1]],
             {"line-color": p["edge0"], "line-width": z(3, .65, 12, 2.6), "line-dasharray": [3, 2]}, 1),
        label("road-label-simple", "transportation_name", ["all", is_line, cls(*MAJOR, *MID, *SMALL)], p["t1"],
              z(10, 9, 18, 14), 12, **{"symbol-placement": "line", "text-letter-spacing": .01, "symbol-spacing": 300}),
        label("waterway-label", "waterway", is_line, p["t_water"], z(13, 12, 18, 18), 13, font="Italic", halo=.5, **{"symbol-placement": "line"}),
        label("water-line-label", "water_name", is_line, p["t_water"], z(0, 10, 10, 14), 1, font="Italic", halo=.5,
              **{"symbol-placement": "line", "text-letter-spacing": .1}),
        label("water-point-label", "water_name", ["!", is_line], p["t_water"], z(0, 10, 10, 14), 1, font="Italic", halo=.5),
        label("airport-label", "aerodrome_label", ["has", "iata"], p["t1"], 12, 9, **{"text-field": ["get", "iata"]}),
        label("settlement-subdivision-label", "place", cls("suburb", "quarter"), p["t3"], z(11, 10.5, 15, 15), 11, 15.5,
              **{"text-transform": "uppercase", "text-letter-spacing": .08, "symbol-sort-key": rank, "text-padding": 6}),
        label("settlement-subdivision-label-small", "place", cls("neighbourhood"), p["t3"], z(12, 10.5, 15, 14), 12.5, 15.5,
              **{"text-transform": "uppercase", "text-letter-spacing": .08, "symbol-sort-key": rank, "text-padding": 6}),
        label("settlement-minor-label-village", "place", cls("village"), p["t2"], z(10, 10, 12, 13), 10.5, 14, **{"symbol-sort-key": rank}),
        label("settlement-minor-label", "place", cls("town"), p["t2"], z(6, 10, 12, 14), 6, 14, **{"symbol-sort-key": rank}),
        label("settlement-major-label", "place", cls("city"), ["step", rank, p["t1"], 9, p["t2"]],
              z(3, 10, 6, ["step", rank, 14, 6, 11], 12, ["step", rank, 22, 6, 17]), 3, 11.7, **{"symbol-sort-key": rank}),
        label("state-label", "place", cls("state", "province"), p["t1"], z(4, 9, 8, 14), 4, 9, opacity=.5,
              **{"text-transform": "uppercase", "text-letter-spacing": .12, "symbol-sort-key": rank}),
        label("country-label", "place", cls("country"), p["t0"], z(1, 9, 5, ["step", rank, 17, 3, 14, 5, 12]), 1, 10, halo=1.25, **{"symbol-sort-key": rank}),
    ]}


g = lambda v: "hsl(220, 1%%, %d%%)" % v
k = lambda v: "hsl(0, 0%%, %d%%)" % v
LIGHT = dict(name="Light", land=g(97), use="hsl(220, 5%, 92%)", water=g(86), aero=g(100), bldg=g(91), bldg_edge=g(85), tunnel=g(87),
             road=g(100), rail=g(90), edge_bg=g(87), edge1=g(71), edge0=g(70), halo=g(100), t0=g(49), t1=g(49), t2=g(62), t3=g(69), t_water=g(58))
DARK = dict(name="Dark", land=k(16), use=k(15), water=k(12), aero=k(25), bldg=k(12), bldg_edge=k(9), tunnel=k(12),
            road=k(24), rail=k(13), edge_bg=k(12), edge1=k(38), edge0=k(41), halo=k(3), t0=k(40), t1=k(66), t2=k(53), t3=k(54), t_water=k(35))
SAT = {"version": 8, "name": "Satellite", "sources": {"satellite": {
    "type": "raster", "tileSize": 256, "maxzoom": 19, "attribution": "Imagery © Esri, Maxar, Earthstar Geographics",
    "tiles": ["https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}"]}},
    "layers": [{"id": "satellite", "type": "raster", "source": "satellite"}]}

for name, s in (("light", style(LIGHT)), ("dark", style(DARK)), ("satellite", SAT)):
    with open(name + ".json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(s, f, ensure_ascii=False, indent=1)
    print(name, len(s["layers"]), "layers")
