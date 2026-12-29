#!/usr/bin/env python3
"""Render a publication-quality static preview of the SZU Yuehai OSM dataset.

The style intentionally uses the soft green / warm beige / muted blue palette
of a campus guide map.  Shuttle lines shown in the user's reference image are
NOT drawn: they are not present in OpenStreetMap (7/9/10/14号车 are a separate
source and must be digitised/overlaid separately).

Requires: Pillow and a Chinese font (Microsoft YaHei on Windows).
"""

from __future__ import annotations

import json
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
LAYER_DIR = DATA_DIR / "geojson" / "layers"
INFO_PATH = DATA_DIR / "download_info.json"
OUTPUT_PATH = ROOT / "preview" / "szu_yuehai_map.png"

WIDTH = 1800
SUPERSAMPLE = 2

BG = "#f2f0e9"
HALO = (248, 246, 240, 235)
TEXT_DARK = (52, 48, 42)
ACCENT = "#9a3f67"
ACCENT_DARK = "#863458"
TRANSIT_COLOR = "#2d6782"
WATER_LABEL = "#376c84"
GREEN_LABEL = "#4e6b43"

KEY_BUILDINGS = {
    "元平体育馆",
    "深圳大学体育馆",
    "汇文楼H1号楼",
    "汇文楼H2号楼",
    "汇文楼H3号楼",
    "汇文楼H4号楼",
    "汇文楼H5号楼",
    "汇研楼",
    "汇意楼",
    "汇语楼",
    "办公楼",
    "科技楼",
    "图书馆北馆",
    "图书馆南馆",
    "校友广场",
    "致信楼",
    "致理楼L1",
    "致理楼L2",
    "致理楼L3",
    "留学生楼",
    "深圳大学幼儿园",
    "实验楼",
    "文科楼办公区",
    "学生活动中心",
    "国际会议厅",
    "深圳大学演会中心",
    "教工餐厅",
    "文山湖餐厅",
    "南区运动广场",
    "实验餐厅",
    "凯风餐厅（新西南餐厅）",
    "晨风餐厅（老西南餐厅）",
    "听山餐厅",
    "荔天餐厅",
    "校医院",
    "海滨游泳池",
    "海边足球场",
    "学生创业园",
    "国际交流学院",
}


def rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return tuple(int(color[i : i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]


def rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    return (*rgb(color), alpha)


def load_geojson(name: str) -> list[dict[str, Any]]:
    path = LAYER_DIR / f"{name}.geojson"
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))["features"]


def load_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    windir = Path("C:/Windows/Fonts")
    candidates = [
        windir / ("msyhbd.ttc" if bold else "msyh.ttc"),
        windir / ("simhei.ttf" if bold else "simsun.ttc"),
        Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    ]
    for candidate in candidates:
        if candidate.exists():
            return ImageFont.truetype(str(candidate), size)
    raise RuntimeError("No usable CJK font found; install Microsoft YaHei or Noto Sans CJK")


class Viewport:
    def __init__(self, bbox: dict[str, float], width: int, height: int) -> None:
        self.west = float(bbox["west"])
        self.east = float(bbox["east"])
        self.south = float(bbox["south"])
        self.north = float(bbox["north"])
        self.width = width
        self.height = height
        mid_lat = math.radians((self.south + self.north) / 2)
        self.meters_per_lon = 111_320.0 * math.cos(mid_lat)
        self.meters_per_lat = 110_574.0
        self.width_m = (self.east - self.west) * self.meters_per_lon
        self.height_m = (self.north - self.south) * self.meters_per_lat

    def point(self, lon: float, lat: float, *, final: bool = False) -> tuple[float, float]:
        scale = 1.0 if final else float(SUPERSAMPLE)
        x = (lon - self.west) / (self.east - self.west) * self.width * scale
        y = (self.north - lat) / (self.north - self.south) * self.height * scale
        return x, y

    def ring(self, ring: list[list[float]], *, final: bool = False) -> list[tuple[float, float]]:
        return [self.point(p[0], p[1], final=final) for p in ring]


def polygons_of(geometry: dict[str, Any]) -> list[list[list[list[float]]]]:
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    return []


def fill_polygon(
    image: Image.Image,
    draw: ImageDraw.ImageDraw,
    view: Viewport,
    geometry: dict[str, Any],
    fill: tuple[int, int, int] | str,
    outline: tuple[int, int, int] | str | None = None,
    outline_width: int = 1,
) -> None:
    for polygon in polygons_of(geometry):
        outer = view.ring(polygon[0])
        holes = [view.ring(ring) for ring in polygon[1:]]
        if len(outer) < 3:
            continue
        if holes:
            xs = [p[0] for p in outer]
            ys = [p[1] for p in outer]
            min_x = max(0, math.floor(min(xs)) - 1)
            min_y = max(0, math.floor(min(ys)) - 1)
            max_x = min(image.width, math.ceil(max(xs)) + 1)
            max_y = min(image.height, math.ceil(max(ys)) + 1)
            if max_x <= min_x or max_y <= min_y:
                continue
            mask = Image.new("L", (max_x - min_x, max_y - min_y), 0)
            mask_draw = ImageDraw.Draw(mask)
            mask_draw.polygon([(x - min_x, y - min_y) for x, y in outer], fill=255)
            for hole in holes:
                mask_draw.polygon([(x - min_x, y - min_y) for x, y in hole], fill=0)
            image.paste(fill, (min_x, min_y), mask)
        else:
            draw.polygon(outer, fill=fill)
        if outline is not None:
            draw.line(outer, fill=outline, width=outline_width, joint="curve")
            for hole in holes:
                draw.line(hole, fill=outline, width=outline_width, joint="curve")


def draw_geometry_line(
    draw: ImageDraw.ImageDraw,
    view: Viewport,
    geometry: dict[str, Any],
    fill: str | tuple[int, int, int],
    width: int,
) -> None:
    if geometry["type"] == "LineString":
        lines = [geometry["coordinates"]]
    elif geometry["type"] == "MultiLineString":
        lines = geometry["coordinates"]
    else:
        return
    for line in lines:
        points = view.ring(line)
        if len(points) >= 2:
            draw.line(points, fill=fill, width=width, joint="curve")


def dashed_polyline(
    draw: ImageDraw.ImageDraw,
    points: list[tuple[float, float]],
    fill: tuple[int, int, int, int] | tuple[int, int, int] | str,
    width: int,
    dash: float,
    gap: float,
) -> None:
    if len(points) < 2:
        return
    drawing = True
    remaining = dash
    for (x1, y1), (x2, y2) in zip(points, points[1:]):
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        if length < 1e-9:
            continue
        position = 0.0
        while position < length - 1e-9:
            step = min(remaining, length - position)
            t1 = position / length
            t2 = (position + step) / length
            if drawing:
                draw.line(
                    [(x1 + dx * t1, y1 + dy * t1), (x1 + dx * t2, y1 + dy * t2)],
                    fill=fill,
                    width=width,
                )
            position += step
            remaining -= step
            if remaining <= 1e-9:
                drawing = not drawing
                remaining = dash if drawing else gap


def dashed_polygon(
    draw: ImageDraw.ImageDraw,
    view: Viewport,
    geometry: dict[str, Any],
    fill: str,
    width: int,
    dash: float,
    gap: float,
) -> None:
    for polygon in polygons_of(geometry):
        for ring in polygon:
            dashed_polyline(draw, view.ring(ring), fill=fill, width=width, dash=dash, gap=gap)


# ------------------------------------------------------------------------- styling
def landuse_style(props: dict[str, Any]) -> tuple[str, str]:
    landuse = props.get("landuse")
    mapping = {
        "residential": ("#e9e2d7", "#d8d0c3"),
        "commercial": ("#ebe8e1", "#dad5cb"),
        "retail": ("#ebe8e1", "#dad5cb"),
        "construction": ("#eddfd1", "#d8c5b4"),
        "industrial": ("#e8e3dc", "#d7d0c6"),
        "military": ("#e6e7d9", "#d4d5c5"),
        "cemetery": ("#e1e6d5", "#cdd4bf"),
    }
    return mapping.get(str(landuse), ("#ebe7df", "#dbd5ca"))


def green_style(props: dict[str, Any]) -> tuple[str, str]:
    natural = props.get("natural")
    leisure = props.get("leisure")
    landuse = props.get("landuse")
    if natural == "wood":
        return "#c4d5b8", "#b3c6a6"
    if natural == "scrub":
        return "#cdddc0", "#bccdaa"
    if natural == "wetland":
        return "#c9dcd1", "#b3cbbf"
    if leisure == "golf_course":
        return "#c9d9bd", "#b5c8a7"
    if leisure in ("garden",):
        return "#d4e0c5", "#c1d0b2"
    if landuse == "grass" or natural == "grassland":
        return "#d7e3c9", "#c5d3b6"
    if leisure == "park":
        return "#cfdfc3", "#bdcdaf"
    return "#d2dfc5", "#c0d0b1"


def sports_style(props: dict[str, Any]) -> tuple[str, str]:
    leisure = props.get("leisure")
    sport = str(props.get("sport", ""))
    if leisure == "swimming_pool":
        return "#afd1de", "#8eb9c9"
    if leisure == "track":
        return "#dbcdbc", "#c7b6a2"
    if leisure == "pitch":
        if "tennis" in sport or "basketball" in sport:
            return "#d4dcc7", "#bcc9ad"
        return "#cbdbbc", "#b7c9a6"
    return "#d7e0cc", "#c1ceb5"


def road_style(props: dict[str, Any]) -> tuple[str, str, float, str]:
    highway = str(props.get("highway", ""))
    motor = {
        "motorway": (12.0, "#fffdf9", "#cbc7be"),
        "trunk": (11.5, "#fffdf9", "#cbc7be"),
        "primary": (10.0, "#fffdf9", "#c9c5bc"),
        "primary_link": (6.2, "#fffdf9", "#cbc7be"),
        "secondary": (8.0, "#fffdf9", "#cdc9c0"),
        "secondary_link": (5.4, "#fffdf9", "#cdc9c0"),
        "tertiary": (6.8, "#fffdf9", "#d0ccc3"),
        "tertiary_link": (4.8, "#fffdf9", "#d0ccc3"),
        "unclassified": (5.0, "#fffefb", "#d5d0c6"),
        "residential": (4.8, "#fffefb", "#d5d0c6"),
        "living_street": (4.6, "#fffefb", "#d5d0c6"),
        "service": (4.1, "#fffefb", "#d6d1c7"),
        "busway": (5.2, "#fffefb", "#d5d0c6"),
        "pedestrian": (4.0, "#fbf9f4", "#d7d2c8"),
        "footway": (2.5, "#fbf9f3", "#d7d2c8"),
        "steps": (2.4, "#f8f4ed", "#d3cdc2"),
        "path": (2.1, "#f6f2e9", "#d7d1c6"),
        "track": (3.2, "#f5f0e5", "#cfc6b6"),
    }
    if highway == "construction":
        return "#f9f2e8", "#cdb9a7", 4.2, "construction"
    if highway in motor:
        width, fill, casing = motor[highway]
        group = (
            "major"
            if highway.startswith(("motorway", "trunk", "primary"))
            else "secondary"
            if highway.startswith("secondary")
            else "tertiary"
            if highway.startswith("tertiary")
            else "local"
        )
        return fill, casing, width, group
    return "#fbf9f4", "#d5d0c6", 3.0, "local"


def building_style(props: dict[str, Any]) -> tuple[str, str]:
    building = str(props.get("building", ""))
    if props.get("campus"):
        mapping = {
            "university": ("#d8cfc1", "#bcb09f"),
            "commercial": ("#dcd8d0", "#c2bbb0"),
            "dormitory": ("#dbd0c0", "#c0b29f"),
            "apartments": ("#dbd0c0", "#c0b29f"),
            "kindergarten": ("#dbd3c3", "#bfb39f"),
            "stadium": ("#d7d1c4", "#b9af9f"),
        }
        return mapping.get(building, ("#d9d1c5", "#beb3a3"))
    mapping = {
        "commercial": ("#dedbd5", "#c6c1b8"),
        "dormitory": ("#ded6ca", "#c7bbab"),
        "apartments": ("#ded6ca", "#c7bbab"),
        "university": ("#dad3c8", "#c1b7a8"),
    }
    return mapping.get(building, ("#ddd8d0", "#c8c1b7"))


def panel_text(
    draw: ImageDraw.ImageDraw,
    xy: tuple[float, float],
    text: str,
    font: ImageFont.FreeTypeFont,
    fill: tuple[int, int, int, int],
    *,
    anchor: str = "la",
    spacing: int = 2,
) -> None:
    draw.multiline_text(xy, text, font=font, fill=fill, anchor=anchor, align="center", spacing=spacing)


def rects_intersect(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> bool:
    return not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1] or a[1] >= b[3])


def wrap_label(text: str, max_chars: int) -> list[str]:
    if len(text) <= max_chars:
        return [text]
    for opening, closing in (("（", "）"), ("(", ")")):
        if opening in text and closing in text:
            cut = text.index(opening)
            left, right = text[:cut].strip(), text[cut:].strip()
            if left and right:
                return [left, right]
    if len(text) > max_chars:
        ascii_space = [i for i, ch in enumerate(text) if ch == " " and 0 < i < len(text) - 1]
        if ascii_space:
            cut = min(ascii_space, key=lambda i: abs(i - len(text) / 2))
            return [text[:cut].strip(), text[cut + 1 :].strip()]
    cut = (len(text) + 1) // 2
    return [text[:cut], text[cut:]]


def draw_marker(
    draw: ImageDraw.ImageDraw,
    x: float,
    y: float,
    *,
    color: str,
    radius: float,
    square: bool = False,
) -> None:
    border = radius + 1.6
    if square:
        draw.rounded_rectangle(
            (x - border, y - border, x + border, y + border), radius=3, fill=(251, 249, 244, 255)
        )
        draw.rounded_rectangle(
            (x - radius, y - radius, x + radius, y + radius), radius=2, fill=rgba(color)
        )
        draw.ellipse((x - 1.5, y - 1.5, x + 1.5, y + 1.5), fill=(255, 255, 255, 255))
    else:
        draw.ellipse(
            (x - border, y - border, x + border, y + border), fill=(251, 249, 244, 255)
        )
        draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill=rgba(color))
        draw.ellipse((x - 1.6, y - 1.6, x + 1.6, y + 1.6), fill=(255, 255, 255, 255))


def main() -> None:
    info = json.loads(INFO_PATH.read_text(encoding="utf-8"))
    bbox = info["extraction_bbox"]
    view = Viewport(bbox, WIDTH, 0)
    height = round(WIDTH * view.height_m / view.width_m)
    view = Viewport(bbox, WIDTH, height)
    super_w, super_h = WIDTH * SUPERSAMPLE, height * SUPERSAMPLE

    layers = {
        name: load_geojson(name)
        for name in (
            "landuse",
            "green",
            "sports",
            "water",
            "pedestrian_areas",
            "buildings",
            "roads",
            "barriers",
            "campus_boundary",
            "gates",
            "transit",
            "pois",
        )
    }

    base = Image.new("RGB", (super_w, super_h), BG)
    draw = ImageDraw.Draw(base)
    s = SUPERSAMPLE

    # 1) Broad background polygons.
    for feature in layers["landuse"]:
        if feature["geometry"]["type"] not in ("Polygon", "MultiPolygon"):
            continue
        fill, outline = landuse_style(feature["properties"])
        fill_polygon(base, draw, view, feature["geometry"], fill, outline, max(1, s // 2))
    for feature in layers["green"]:
        fill, outline = green_style(feature["properties"])
        if feature["geometry"]["type"] in ("Polygon", "MultiPolygon"):
            fill_polygon(base, draw, view, feature["geometry"], fill, outline, max(1, s // 2))
        else:
            draw_geometry_line(draw, view, feature["geometry"], outline, max(1, s))
    for feature in layers["sports"]:
        fill, outline = sports_style(feature["properties"])
        fill_polygon(base, draw, view, feature["geometry"], fill, outline, max(1, s // 2))
    for feature in layers["water"]:
        if feature["geometry"]["type"] in ("Polygon", "MultiPolygon"):
            fill_polygon(base, draw, view, feature["geometry"], "#a8cedd", "#84b6ca", max(1, s))
        else:
            draw_geometry_line(draw, view, feature["geometry"], "#84b6ca", max(1, 2 * s))
    for feature in layers["pedestrian_areas"]:
        fill_polygon(base, draw, view, feature["geometry"], "#f7f4ed", "#e1dcd2", max(1, s // 2))

    # 2) Buildings.
    for feature in layers["buildings"]:
        fill, outline = building_style(feature["properties"])
        fill_polygon(base, draw, view, feature["geometry"], fill, outline, max(1, s))

    # 3) Roads: casings first, then fills, so junctions merge cleanly.
    styled_roads: list[tuple[float, int, dict[str, Any], str, str, str]] = []
    for feature in layers["roads"]:
        fill, casing, width, group = road_style(feature["properties"])
        styled_roads.append((width, int(round(width * s)), feature, fill, casing, group))
    for width, px_width, feature, fill, casing, group in sorted(styled_roads, key=lambda r: r[0]):
        casing_width = px_width + (2 * s if width >= 5 else 2 * s)
        draw_geometry_line(draw, view, feature["geometry"], casing, casing_width)
    for width, px_width, feature, fill, casing, group in sorted(styled_roads, key=lambda r: r[0]):
        draw_geometry_line(draw, view, feature["geometry"], fill, px_width)

    # 4) Subtle walls/fences and campus boundary.
    for feature in layers["barriers"]:
        draw_geometry_line(draw, view, feature["geometry"], "#b4a797", max(1, int(1.2 * s)))
    for feature in layers["campus_boundary"]:
        dashed_polygon(
            draw,
            view,
            feature["geometry"],
            ACCENT,
            max(2, int(2.4 * s)),
            20 * s,
            11 * s,
        )

    final = base.resize((WIDTH, height), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(final, "RGBA")

    # ---- map furniture rectangles (reserved before placing labels) -------------
    legend_x, legend_y = 42, 40
    legend_w, legend_h = 548, 184
    legend_rect = (legend_x, legend_y, legend_x + legend_w, legend_y + legend_h)
    north_rect = (WIDTH - 126, 36, WIDTH - 36, 126)
    scale_w = 286
    scale_rect = (38, height - 106, 38 + scale_w, height - 34)
    attribution_font = load_font(15)
    attribution_text = "© OpenStreetMap contributors · ODbL 1.0"
    attribution_bbox = draw.textbbox((0, 0), attribution_text, font=attribution_font)
    attr_w = attribution_bbox[2] - attribution_bbox[0] + 28
    attr_h = attribution_bbox[3] - attribution_bbox[1] + 20
    attribution_rect = (WIDTH - 34 - attr_w, height - 32 - attr_h, WIDTH - 34, height - 32)
    reserved = [legend_rect, north_rect, scale_rect, attribution_rect]

    # ---- gates and transit markers -------------------------------------------
    for feature in layers["gates"]:
        props = feature["properties"]
        if not props.get("campus") and not props.get("name"):
            continue
        x, y = view.point(feature["geometry"]["coordinates"][0], feature["geometry"]["coordinates"][1], final=True)
        draw_marker(draw, x, y, color=ACCENT, radius=4.2)

    for feature in layers["transit"]:
        x, y = view.point(feature["geometry"]["coordinates"][0], feature["geometry"]["coordinates"][1], final=True)
        category = feature["properties"].get("category")
        draw_marker(
            draw,
            x,
            y,
            color=TRANSIT_COLOR,
            radius=3.7,
            square=category in ("station", "subway_entrance"),
        )

    # ---- labels ---------------------------------------------------------------
    candidates: list[dict[str, Any]] = []

    def add_candidate(
        feature: dict[str, Any],
        *,
        priority: int,
        size: float,
        color: tuple[int, int, int],
        bold: bool = False,
        max_chars: int = 8,
        layer: str = "",
    ) -> None:
        props = feature["properties"]
        name = props.get("name")
        if not name:
            return
        lon, lat = props.get("center_lon"), props.get("center_lat")
        if lon is None or lat is None:
            return
        candidates.append(
            {
                "feature": feature,
                "layer": layer or props.get("layer", ""),
                "name": name,
                "priority": priority,
                "size": max(10, round(size)),
                "bold": bold,
                "max_chars": max_chars,
                "color": color,
                "x": lon,
                "y": lat,
                "area": float(props.get("area_m2") or 0),
            }
        )

    # Campus names: the main one sits in the title card, the sub-campus is labelled on the map.
    for feature in layers["campus_boundary"]:
        props = feature["properties"]
        if props.get("boundary_role") == "subcampus":
            add_candidate(
                feature,
                priority=8,
                size=19,
                color=(112, 100, 83),
                bold=True,
                max_chars=12,
                layer="campus_boundary",
            )

    for feature in layers["water"]:
        if feature["geometry"]["type"] in ("Polygon", "MultiPolygon"):
            add_candidate(feature, priority=10, size=18, color=rgb(WATER_LABEL), bold=True, max_chars=7, layer="water")
    for feature in layers["green"]:
        if feature["geometry"]["type"] in ("Polygon", "MultiPolygon"):
            add_candidate(feature, priority=16, size=17, color=rgb(GREEN_LABEL), bold=True, max_chars=8, layer="green")
    for feature in layers["sports"]:
        add_candidate(feature, priority=18, size=16, color=rgb(GREEN_LABEL), bold=True, max_chars=8, layer="sports")
    for feature in layers["buildings"]:
        props = feature["properties"]
        if props.get("name") in KEY_BUILDINGS:
            add_candidate(feature, priority=22, size=15, color=TEXT_DARK, bold=True, max_chars=8, layer="buildings")
    for feature in layers["pedestrian_areas"]:
        add_candidate(feature, priority=25, size=14, color=TEXT_DARK, max_chars=8, layer="pedestrian_areas")

    # Named gates first (they help people orient themselves), then named transit stops.
    for feature in layers["gates"]:
        if feature["properties"].get("name") and feature["properties"].get("campus"):
            add_candidate(feature, priority=32, size=13, color=rgb(ACCENT_DARK), bold=True, max_chars=7, layer="gates")
    for feature in layers["transit"]:
        if feature["properties"].get("name") and feature["properties"].get("campus"):
            add_candidate(feature, priority=36, size=12.5, color=rgb(TRANSIT_COLOR), max_chars=8, layer="transit")

    # Remaining named buildings, largest first.
    remaining_buildings = [
        feature
        for feature in layers["buildings"]
        if feature["properties"].get("name")
        and feature["properties"].get("name") not in KEY_BUILDINGS
        and not (
            not feature["properties"].get("campus")
            and float(feature["properties"].get("area_m2") or 0) < 4500
        )
        and not (
            feature["properties"].get("campus")
            and re.fullmatch(r"\d+栋", str(feature["properties"].get("name")))
        )
    ]
    remaining_buildings.sort(key=lambda f: float(f["properties"].get("area_m2") or 0), reverse=True)
    for feature in remaining_buildings:
        add_candidate(
            feature,
            priority=46,
            size=14,
            color=TEXT_DARK,
            max_chars=9,
            layer="buildings",
        )

    # Named POI nodes inside the campuses last; polygons are usually facilities already covered.
    poi_nodes = [
        feature
        for feature in layers["pois"]
        if feature["geometry"]["type"] == "Point" and feature["properties"].get("campus") and feature["properties"].get("name")
    ]
    poi_nodes.sort(key=lambda f: str(f["properties"].get("category", "")))
    for feature in poi_nodes:
        add_candidate(feature, priority=55, size=12.5, color=(92, 80, 68), max_chars=8, layer="pois")

    candidates.sort(key=lambda c: (c["priority"], -c["area"]))
    placed_rects: list[tuple[float, float, float, float]] = list(reserved)
    placed_names: list[tuple[str, float, float]] = []
    label_count = 0

    for candidate in candidates:
        name = candidate["name"]
        x, y = view.point(candidate["x"], candidate["y"], final=True)
        near_same = any(
            n == name and math.hypot(px - x, py - y) < 55 for n, px, py in placed_names
        )
        if near_same:
            continue
        font = load_font(candidate["size"], candidate["bold"])
        lines = wrap_label(name, candidate["max_chars"])
        text = "\n".join(lines)
        spacing = max(1, round(candidate["size"] * 0.10))
        stroke_width = 2
        offsets = [(0, 0), (0, -4), (0, 4), (8, 0), (-8, 0)]
        for dx, dy in offsets:
            tx, ty = x + dx, y + dy
            bbox = draw.multiline_textbbox(
                (tx, ty),
                text,
                font=font,
                anchor="mm",
                align="center",
                spacing=spacing,
                stroke_width=stroke_width,
            )
            padded = (bbox[0] - 4, bbox[1] - 3, bbox[2] + 4, bbox[3] + 3)
            if padded[0] < 6 or padded[1] < 6 or padded[2] > WIDTH - 6 or padded[3] > height - 6:
                continue
            if any(rects_intersect(padded, other) for other in placed_rects):
                continue
            draw.multiline_text(
                (tx, ty),
                text,
                font=font,
                fill=rgba("#%02x%02x%02x" % candidate["color"]),
                anchor="mm",
                align="center",
                spacing=spacing,
                stroke_width=stroke_width,
                stroke_fill=HALO,
            )
            placed_rects.append(padded)
            placed_names.append((name, x, y))
            label_count += 1
            break

    # ---- translucent UI panels ------------------------------------------------
    panel = Image.new("RGBA", final.size, (0, 0, 0, 0))
    pd = ImageDraw.Draw(panel)

    # Legend / title card.
    pd.rounded_rectangle(
        legend_rect,
        radius=20,
        fill=(252, 250, 245, 236),
        outline=(218, 212, 201, 235),
        width=1,
    )
    title_font = load_font(35, True)
    subtitle_font = load_font(16)
    legend_font = load_font(16)
    panel_text(pd, (legend_x + 28, legend_y + 18), "深圳大学 · 粤海校区", title_font, (52, 48, 41, 255))
    snapshot = ""
    osm_base = info.get("osm_xml", {}).get("osm_base_utc")
    if osm_base:
        try:
            local_date = (
                datetime.fromisoformat(osm_base.replace("Z", "+00:00")) + timedelta(hours=8)
            ).strftime("%Y-%m-%d")
            snapshot = f" · 快照 {local_date}"
        except ValueError:
            snapshot = ""
    panel_text(
        pd,
        (legend_x + 29, legend_y + 66),
        "OpenStreetMap 基础地图数据" + snapshot,
        subtitle_font,
        (112, 105, 94, 255),
    )

    legend_row_1 = [
        ("建筑", "building"),
        ("道路", "road"),
        ("绿地", "green"),
        ("水域", "water"),
    ]
    legend_row_2 = [
        ("校门/出入口", "gate"),
        ("公交/地铁站", "transit"),
        ("校区边界", "boundary"),
    ]

    def draw_legend_item(draw_obj: ImageDraw.ImageDraw, x: float, y: float, label: str, kind: str) -> float:
        swatch_y = y + 8
        if kind == "building":
            draw_obj.rounded_rectangle((x, swatch_y, x + 22, swatch_y + 14), radius=2, fill=(216, 207, 193, 255), outline=(188, 176, 159, 255))
        elif kind == "road":
            draw_obj.line((x, swatch_y + 7, x + 24, swatch_y + 7), fill=(201, 197, 188, 255), width=7)
            draw_obj.line((x, swatch_y + 7, x + 24, swatch_y + 7), fill=(255, 253, 249, 255), width=4)
        elif kind == "green":
            draw_obj.rounded_rectangle((x, swatch_y, x + 22, swatch_y + 14), radius=2, fill=(207, 223, 195, 255), outline=(189, 205, 175, 255))
        elif kind == "water":
            draw_obj.rounded_rectangle((x, swatch_y, x + 22, swatch_y + 14), radius=2, fill=(168, 206, 221, 255), outline=(132, 182, 202, 255))
        elif kind == "gate":
            draw_obj.ellipse((x + 6, swatch_y + 2, x + 17, swatch_y + 13), fill=rgba(ACCENT), outline=(250, 248, 242, 255), width=2)
        elif kind == "transit":
            draw_obj.rounded_rectangle((x + 5, swatch_y + 1, x + 18, swatch_y + 14), radius=3, fill=rgba(TRANSIT_COLOR), outline=(250, 248, 242, 255), width=2)
            draw_obj.ellipse((x + 9.5, swatch_y + 6, x + 13.5, swatch_y + 10), fill=(255, 255, 255, 255))
        elif kind == "boundary":
            for start, end in ((0, 8), (13, 21)):
                draw_obj.line((x + start, swatch_y + 7, x + end, swatch_y + 7), fill=rgba(ACCENT), width=3)
        text_x = x + 30
        panel_text(draw_obj, (text_x, y), label, legend_font, (74, 69, 61, 255), anchor="la")
        return text_x + draw_obj.textlength(label, font=legend_font) + 24

    cursor_x = legend_x + 28
    for label, kind in legend_row_1:
        cursor_x = draw_legend_item(pd, cursor_x, legend_y + 105, label, kind)
    cursor_x = legend_x + 28
    for label, kind in legend_row_2:
        cursor_x = draw_legend_item(pd, cursor_x, legend_y + 139, label, kind)

    # North arrow.
    cx, cy = (north_rect[0] + north_rect[2]) / 2, (north_rect[1] + north_rect[3]) / 2
    pd.ellipse(north_rect, fill=(252, 250, 245, 226), outline=(218, 212, 201, 230), width=1)
    pd.polygon([(cx, cy - 25), (cx - 10, cy + 4), (cx, cy - 2)], fill=(70, 64, 56, 255))
    pd.polygon([(cx, cy - 25), (cx + 10, cy + 4), (cx, cy - 2)], fill=(130, 122, 109, 255))
    panel_text(pd, (cx, cy + 20), "N", load_font(17, True), (70, 64, 56, 255), anchor="mm")

    # Scale bar.
    pd.rounded_rectangle(scale_rect, radius=14, fill=(252, 250, 245, 230), outline=(218, 212, 201, 225), width=1)
    scale_m = 200
    scale_px = scale_m / view.width_m * WIDTH
    bar_x, bar_y = scale_rect[0] + 24, scale_rect[1] + 43
    pd.line((bar_x, bar_y, bar_x + scale_px, bar_y), fill=(72, 66, 58, 255), width=4)
    pd.line((bar_x, bar_y - 8, bar_x, bar_y + 7), fill=(72, 66, 58, 255), width=3)
    pd.line((bar_x + scale_px, bar_y - 8, bar_x + scale_px, bar_y + 7), fill=(72, 66, 58, 255), width=3)
    panel_text(pd, (bar_x + scale_px + 14, bar_y - 1), f"{scale_m} m", load_font(16, True), (72, 66, 58, 255), anchor="lm")

    # Attribution.
    pd.rounded_rectangle(attribution_rect, radius=12, fill=(252, 250, 245, 222), outline=(218, 212, 201, 215), width=1)
    panel_text(
        pd,
        ((attribution_rect[0] + attribution_rect[2]) / 2, (attribution_rect[1] + attribution_rect[3]) / 2),
        attribution_text,
        attribution_font,
        (83, 77, 68, 255),
        anchor="mm",
    )

    final = Image.alpha_composite(final.convert("RGBA"), panel).convert("RGB")
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    final.save(OUTPUT_PATH, format="PNG", optimize=True)
    print(f"[done] preview: {OUTPUT_PATH} ({WIDTH}x{height}px), labels={label_count}")


if __name__ == "__main__":
    main()
