#!/usr/bin/env python3
"""Convert the downloaded SZU Yuehai OSM extract into navigation-friendly GeoJSON.

Outputs:
- one FeatureCollection per thematic layer in data/geojson/layers/
- a combined FeatureCollection in data/geojson/szu_yuehai_all.geojson
- data/metadata.json describing source, extent, layers and counts

Requires: lxml (only for parsing the OSM XML).
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lxml import etree


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
GEOJSON_DIR = DATA_DIR / "geojson"
LAYER_DIR = GEOJSON_DIR / "layers"
RAW_PATH = DATA_DIR / "osm" / "szu_yuehai_campus.osm"
DOWNLOAD_INFO_PATH = DATA_DIR / "download_info.json"
METADATA_PATH = DATA_DIR / "metadata.json"
COMBINED_PATH = GEOJSON_DIR / "szu_yuehai_all.geojson"

RELATION_ID = 13900447
CANGHAI_WAY_ID = 1037951940
LAT_M = 110_574.0
LON_M = 111_320.0

LAYER_ORDER = [
    "campus_boundary",
    "buildings",
    "building_parts",
    "roads",
    "pedestrian_areas",
    "water",
    "green",
    "sports",
    "landuse",
    "barriers",
    "gates",
    "transit",
    "pois",
    "misc",
]

LAYER_INFO = {
    "campus_boundary": "校园范围：粤海校区主边界（relation 13900447）及沧海校区范围（way 1037951940）。",
    "buildings": "建筑主体轮廓（含带名称的多边形建筑）；不含 building:part 和重复的 type=building 轮廓成员。",
    "building_parts": "OSM building:part 建筑细部轮廓，供三维或精细化展示使用，默认不要叠画在建筑主体上。",
    "roads": "道路和步行线路，包括车行道、人行道、台阶、路径等 highway=* 线要素。",
    "pedestrian_areas": "面状步行广场/步行区（highway=pedestrian + area=yes 或对应 multipolygon）。",
    "water": "湖泊、水池、喷泉等面要素及 waterway 线要素。",
    "green": "林地、草地、公园、花园等绿地。",
    "sports": "运动场、球场、跑道、游泳馆/池、体育场馆等体育设施。",
    "landuse": "其他土地利用面，如住宅、商业、施工、军事用地等。",
    "barriers": "围墙、栅栏等线状 barrier=* 要素。",
    "gates": "校门、出入口、门禁节点（barrier=gate / entrance=*）。",
    "transit": "公交站、地铁站、地铁出入口、站台等公共交通节点。",
    "pois": "有名称或 POI 标签的兴趣点（点/面混合几何），如停车场、餐厅、服务设施。",
    "misc": "未能归入以上专题图层、但带有标签的要素（辅助完整性检查）。",
}

WATER_LANDUSE = {"reservoir", "basin"}
GREEN_LANDUSE = {
    "forest",
    "grass",
    "meadow",
    "village_green",
    "recreation_ground",
    "greenfield",
    "flowerbed",
    "plant_nursery",
    "orchard",
    "allotments",
}
GREEN_LEISURE = {"park", "garden", "golf_course", "nature_reserve"}
GREEN_NATURAL = {"wood", "scrub", "heath", "grassland", "wetland", "tree_row"}
SPORTS_LEISURE = {
    "pitch",
    "stadium",
    "track",
    "sports_centre",
    "sports_hall",
    "swimming_pool",
    "fitness_station",
    "playground",
}
POI_KEYS = {
    "amenity",
    "shop",
    "tourism",
    "leisure",
    "historic",
    "office",
    "healthcare",
    "craft",
    "emergency",
}
TRANSIT_TAGS = {
    ("highway", "bus_stop"),
    ("amenity", "bus_station"),
    ("railway", "station"),
    ("railway", "halt"),
    ("railway", "tram_stop"),
    ("railway", "subway_entrance"),
}
TRANSIT_PT = {"platform", "stop_position", "station"}


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def tags_of(element: etree._Element) -> dict[str, str]:
    return {tag.get("k"): tag.get("v") for tag in element.findall("tag")}


def close_ring(ring: list[list[float]]) -> list[list[float]]:
    if not ring:
        return ring
    if ring[0] != ring[-1]:
        ring = ring + [ring[0][:]]
    return ring


def signed_cross_sum(ring: list[list[float]]) -> float:
    return sum(
        x1 * y2 - x2 * y1
        for (x1, y1), (x2, y2) in zip(ring, ring[1:])
    )


def orient_ring(ring: list[list[float]], *, ccw: bool) -> list[list[float]]:
    ring = close_ring(ring)
    is_ccw = signed_cross_sum(ring) > 0
    if is_ccw != ccw:
        ring = list(reversed(ring))
    return ring


def point_in_ring(point: tuple[float, float] | list[float], ring: list[list[float]]) -> bool:
    x, y = point[0], point[1]
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y):
            x_cross = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < x_cross:
                inside = not inside
    return inside


def point_in_polygon(point: tuple[float, float] | list[float], polygon: list[list[list[float]]]) -> bool:
    if not point_in_ring(point, polygon[0]):
        return False
    for hole in polygon[1:]:
        if point_in_ring(point, hole):
            return False
    return True


def _orientation(a: list[float], b: list[float], c: list[float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def _on_segment(a: list[float], b: list[float], p: list[float]) -> bool:
    return (
        min(a[0], b[0]) - 1e-12 <= p[0] <= max(a[0], b[0]) + 1e-12
        and min(a[1], b[1]) - 1e-12 <= p[1] <= max(a[1], b[1]) + 1e-12
    )


def _segments_intersect(a: list[float], b: list[float], c: list[float], d: list[float]) -> bool:
    o1, o2 = _orientation(a, b, c), _orientation(a, b, d)
    o3, o4 = _orientation(c, d, a), _orientation(c, d, b)
    eps = 1e-14
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    return (
        (abs(o1) <= eps and _on_segment(a, b, c))
        or (abs(o2) <= eps and _on_segment(a, b, d))
        or (abs(o3) <= eps and _on_segment(c, d, a))
        or (abs(o4) <= eps and _on_segment(c, d, b))
    )


def ring_is_simple(ring: list[list[float]]) -> bool:
    """Return False for a ring with non-adjacent intersecting edges."""
    segments = list(zip(ring, ring[1:]))
    count = len(segments)
    for i in range(count):
        a, b = segments[i]
        if a == b:
            continue
        for j in range(i + 1, count):
            if j == i + 1 or (i == 0 and j == count - 1):
                continue
            c, d = segments[j]
            if c == d:
                continue
            if _segments_intersect(a, b, c, d):
                return False
    return True


def geometry_polygons(geometry: dict[str, Any]) -> list[list[list[list[float]]]]:
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    return []


def geometry_bbox(geometry: dict[str, Any]) -> list[float] | None:
    xs: list[float] = []
    ys: list[float] = []

    def visit(value: Any) -> None:
        if isinstance(value, list) and value and isinstance(value[0], (int, float)):
            xs.append(value[0])
            ys.append(value[1])
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(geometry.get("coordinates"))
    if not xs:
        return None
    return [min(xs), min(ys), max(xs), max(ys)]


class Converter:
    def __init__(self, xml_bytes: bytes, download_info: dict[str, Any]) -> None:
        self.root = etree.fromstring(xml_bytes)
        self.download_info = download_info
        self.meta_el = self.root.find("meta")
        self.osm_base = None if self.meta_el is None else self.meta_el.get("osm_base")

        self.nodes: dict[int, tuple[float, float]] = {}
        self.node_tags: dict[int, dict[str, str]] = {}
        self.ways: dict[int, dict[str, Any]] = {}
        self.relations: dict[int, dict[str, Any]] = {}
        self._relation_geometry_cache: dict[int, dict[str, Any] | None] = {}
        self.warnings: list[str] = []

        for node in self.root.findall("node"):
            node_id = int(node.get("id"))
            self.nodes[node_id] = (float(node.get("lon")), float(node.get("lat")))
            self.node_tags[node_id] = tags_of(node)
        for way in self.root.findall("way"):
            way_id = int(way.get("id"))
            self.ways[way_id] = {
                "nodes": [int(nd.get("ref")) for nd in way.findall("nd")],
                "tags": tags_of(way),
            }
        for relation in self.root.findall("relation"):
            rel_id = int(relation.get("id"))
            self.relations[rel_id] = {
                "tags": tags_of(relation),
                "members": [dict(m.attrib) for m in relation.findall("member")],
            }

        self.main_boundary = self.build_multipolygon_relation(RELATION_ID)
        if self.main_boundary is None:
            raise RuntimeError("Campus relation 13900447 has no usable polygon geometry")
        self.canghai_geometry = self.way_as_polygon(CANGHAI_WAY_ID)
        self.campus_polygons: list[tuple[str, list[list[list[float]]]]] = []
        for polygon in geometry_polygons(self.main_boundary):
            self.campus_polygons.append(("yuehai", polygon))
        if self.canghai_geometry is not None:
            for polygon in geometry_polygons(self.canghai_geometry):
                self.campus_polygons.append(("canghai", polygon))
        self.mid_lat = (
            float(download_info["extraction_bbox"]["south"])
            + float(download_info["extraction_bbox"]["north"])
        ) / 2

    # ------------------------------------------------------------------ geometry
    def way_coords(self, way_id: int) -> list[list[float]] | None:
        way = self.ways.get(way_id)
        if way is None:
            return None
        try:
            return [[self.nodes[ref][0], self.nodes[ref][1]] for ref in way["nodes"]]
        except KeyError:
            return None

    def way_as_polygon(self, way_id: int) -> dict[str, Any] | None:
        way = self.ways.get(way_id)
        if way is None:
            return None
        refs = way["nodes"]
        if len(refs) < 4 or refs[0] != refs[-1]:
            return None
        coords = self.way_coords(way_id)
        if not coords:
            return None
        return {"type": "Polygon", "coordinates": [orient_ring(coords, ccw=True)]}

    def assemble_rings(self, way_ids: list[int]) -> list[list[int]]:
        """Join closed ways, or open way segments sharing endpoints, into rings."""
        rings: list[list[int]] = []
        open_segments: list[list[int]] = []
        for way_id in way_ids:
            way = self.ways.get(way_id)
            if way is None or len(way["nodes"]) < 2:
                continue
            seq = list(way["nodes"])
            if seq[0] == seq[-1]:
                if len(seq) >= 4:
                    rings.append(seq)
            else:
                open_segments.append(seq)

        while open_segments:
            chain = open_segments.pop(0)
            while chain[0] != chain[-1]:
                joined = False
                for index, segment in enumerate(open_segments):
                    if segment[0] == chain[-1]:
                        chain.extend(segment[1:])
                        open_segments.pop(index)
                        joined = True
                        break
                    if segment[-1] == chain[-1]:
                        chain.extend(reversed(segment[:-1]))
                        open_segments.pop(index)
                        joined = True
                        break
                if not joined:
                    break
            if chain[0] == chain[-1] and len(chain) >= 4:
                rings.append(chain)
            else:
                self.warnings.append(f"Could not close multipolygon ring starting at node {chain[0]}")
        return rings

    def rings_to_polygons(
        self,
        outer_refs: list[list[int]],
        inner_refs: list[list[int]],
    ) -> dict[str, Any] | None:
        outer_rings = [
            orient_ring([[self.nodes[n][0], self.nodes[n][1]] for n in refs], ccw=True)
            for refs in outer_refs
        ]
        inner_rings = [
            orient_ring([[self.nodes[n][0], self.nodes[n][1]] for n in refs], ccw=False)
            for refs in inner_refs
        ]
        if not outer_rings:
            return None
        holes: list[list[list[list[float]]]] = [[] for _ in outer_rings]
        for inner in inner_rings:
            for index, outer in enumerate(outer_rings):
                if point_in_ring(inner[0], outer):
                    holes[index].append(inner)
                    break
            else:
                self.warnings.append("Discarded an inner ring that is not inside any outer ring")
        polygons = [[outer, *holes[index]] for index, outer in enumerate(outer_rings)]
        if len(polygons) == 1:
            return {"type": "Polygon", "coordinates": polygons[0]}
        return {"type": "MultiPolygon", "coordinates": polygons}

    def build_multipolygon_relation(self, rel_id: int) -> dict[str, Any] | None:
        if rel_id in self._relation_geometry_cache:
            return self._relation_geometry_cache[rel_id]
        self._relation_geometry_cache[rel_id] = None  # cycle guard
        relation = self.relations.get(rel_id)
        if relation is None:
            return None
        outer_refs: list[list[int]] = []
        inner_refs: list[list[int]] = []
        for member in relation["members"]:
            if member.get("type") != "way":
                continue
            role = member.get("role", "")
            way_id = int(member["ref"])
            if role == "inner":
                inner_refs.extend(self.assemble_rings([way_id]))
            elif role in ("outer", ""):
                outer_refs.extend(self.assemble_rings([way_id]))
            # Roles such as "subarea" / "part" are not part of a multipolygon ring.
        geometry = self.rings_to_polygons(outer_refs, inner_refs)
        self._relation_geometry_cache[rel_id] = geometry
        return geometry

    def build_building_relation(self, rel_id: int) -> dict[str, Any] | None:
        relation = self.relations.get(rel_id)
        if relation is None:
            return None
        polygons: list[list[list[list[float]]]] = []
        for member in relation["members"]:
            role = member.get("role", "")
            if role not in ("outline", "outer"):
                continue
            member_type = member.get("type")
            member_id = int(member["ref"])
            geometry = None
            if member_type == "way":
                geometry = self.way_as_polygon(member_id)
            elif member_type == "relation":
                geometry = self.build_multipolygon_relation(member_id)
            if geometry:
                polygons.extend(geometry_polygons(geometry))
        if not polygons:
            return None
        if len(polygons) == 1:
            return {"type": "Polygon", "coordinates": polygons[0]}
        return {"type": "MultiPolygon", "coordinates": polygons}

    def relation_with_outline_tags(self, rel_id: int) -> dict[str, str]:
        """Keep relation tags authoritative, but inherit missing fields from its outline.

        Several OSM building relations are intentionally tag-sparse (for example an
        unnamed ``type=building`` relation whose outline way carries the name).
        Filling only missing keys makes the exported building/search record useful
        without overwriting anything on the relation itself.
        """
        relation = self.relations[rel_id]
        merged: dict[str, str] = {}
        for member in relation["members"]:
            if member.get("role") not in ("outline", "outer"):
                continue
            member_type = member.get("type")
            member_id = int(member["ref"])
            if member_type == "way" and member_id in self.ways:
                merged.update(self.ways[member_id]["tags"])
            elif member_type == "relation" and member_id in self.relations:
                merged.update(self.relations[member_id]["tags"])
        merged.update(relation["tags"])
        return merged

    # --------------------------------------------------------------- measurements
    def _project_xy(self, lon: float, lat: float) -> tuple[float, float]:
        return (
            lon * LON_M * math.cos(math.radians(self.mid_lat)),
            lat * LAT_M,
        )

    def area_m2(self, geometry: dict[str, Any]) -> float | None:
        polygons = geometry_polygons(geometry)
        if not polygons:
            return None
        total = 0.0
        for polygon in polygons:
            for index, ring in enumerate(polygon):
                projected = [self._project_xy(x, y) for x, y in ring]
                cross_sum = sum(
                    x1 * y2 - x2 * y1
                    for (x1, y1), (x2, y2) in zip(projected, projected[1:])
                )
                ring_area = abs(cross_sum) / 2
                total += ring_area if index == 0 else -ring_area
        return total

    def line_length_m(self, geometry: dict[str, Any]) -> float | None:
        if geometry["type"] == "LineString":
            lines = [geometry["coordinates"]]
        elif geometry["type"] == "MultiLineString":
            lines = geometry["coordinates"]
        else:
            return None
        total = 0.0
        for line in lines:
            projected = [self._project_xy(x, y) for x, y in line]
            total += sum(
                math.hypot(x2 - x1, y2 - y1)
                for (x1, y1), (x2, y2) in zip(projected, projected[1:])
            )
        return total

    def representative_point(self, geometry: dict[str, Any]) -> tuple[float, float] | None:
        geom_type = geometry["type"]
        if geom_type == "Point":
            return geometry["coordinates"][0], geometry["coordinates"][1]
        if geom_type in ("Polygon", "MultiPolygon"):
            best_centroid: tuple[float, float] | None = None
            best_area = -1.0
            for polygon in geometry_polygons(geometry):
                net_area = 0.0
                weighted_x = 0.0
                weighted_y = 0.0
                for ring in polygon:
                    projected = [self._project_xy(x, y) for x, y in ring]
                    cross_sum = 0.0
                    cx_sum = 0.0
                    cy_sum = 0.0
                    for (x1, y1), (x2, y2) in zip(projected, projected[1:]):
                        cross = x1 * y2 - x2 * y1
                        cross_sum += cross
                        cx_sum += (x1 + x2) * cross
                        cy_sum += (y1 + y2) * cross
                    if abs(cross_sum) < 1e-12:
                        continue
                    signed_area = cross_sum / 2
                    net_area += signed_area
                    weighted_x += (cx_sum / (3 * cross_sum)) * signed_area
                    weighted_y += (cy_sum / (3 * cross_sum)) * signed_area
                if abs(net_area) < 1e-9:
                    continue
                x = weighted_x / net_area
                y = weighted_y / net_area
                lon = x / (LON_M * math.cos(math.radians(self.mid_lat)))
                lat = y / LAT_M
                if abs(net_area) > best_area:
                    best_area = abs(net_area)
                    best_centroid = (lon, lat)
            if best_centroid is not None:
                return best_centroid
        if geom_type in ("LineString", "MultiLineString"):
            lines = (
                [geometry["coordinates"]]
                if geom_type == "LineString"
                else geometry["coordinates"]
            )
            segments: list[tuple[tuple[float, float], tuple[float, float], float]] = []
            total = 0.0
            for line in lines:
                for a, b in zip(line, line[1:]):
                    pa = self._project_xy(*a)
                    pb = self._project_xy(*b)
                    length = math.hypot(pb[0] - pa[0], pb[1] - pa[1])
                    segments.append(((a[0], a[1]), (b[0], b[1]), length))
                    total += length
            half = total / 2
            travelled = 0.0
            for a, b, length in segments:
                if travelled + length >= half and length > 0:
                    fraction = (half - travelled) / length
                    return (
                        a[0] + (b[0] - a[0]) * fraction,
                        a[1] + (b[1] - a[1]) * fraction,
                    )
                travelled += length
        if geom_type == "MultiPoint":
            coords = geometry["coordinates"]
            return sum(p[0] for p in coords) / len(coords), sum(p[1] for p in coords) / len(coords)
        return None

    # --------------------------------------------------------------- classification
    def campus_at(self, point: tuple[float, float] | None) -> str | None:
        if point is None:
            return None
        for campus, polygon in self.campus_polygons:
            if point_in_polygon(point, polygon):
                return campus
        return None

    def resolve_name(self, tags: dict[str, str]) -> str | None:
        return (
            tags.get("name")
            or tags.get("name:zh")
            or tags.get("name:zh-Hans")
            or tags.get("name:en")
        )

    def make_feature(
        self,
        osm_type: str,
        osm_id: int,
        tags: dict[str, str],
        geometry: dict[str, Any],
        layer: str,
        category: str,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        point = self.representative_point(geometry)
        campus = self.campus_at(point)
        props: dict[str, Any] = dict(tags)
        props["osm_type"] = osm_type
        props["osm_id"] = osm_id
        props["layer"] = layer
        props["category"] = category
        props["name"] = self.resolve_name(tags)
        props["label"] = props["name"]
        props["in_campus"] = campus is not None
        props["campus"] = campus
        if point is not None:
            props["center_lon"] = round(point[0], 7)
            props["center_lat"] = round(point[1], 7)
        if geometry["type"] in ("Polygon", "MultiPolygon"):
            area = self.area_m2(geometry)
            if area is not None:
                props["area_m2"] = round(area, 1)
        if geometry["type"] in ("LineString", "MultiLineString"):
            length = self.line_length_m(geometry)
            if length is not None:
                props["length_m"] = round(length, 1)
        if extra:
            props.update(extra)
        return {
            "type": "Feature",
            "id": f"{osm_type}/{osm_id}",
            "geometry": geometry,
            "properties": props,
        }

    def classify_area(self, tags: dict[str, str], osm_type: str) -> tuple[str, str] | None:
        leisure = tags.get("leisure")
        natural = tags.get("natural")
        landuse = tags.get("landuse")

        if "highway" in tags:
            if tags.get("area") == "yes" or osm_type == "relation":
                return "pedestrian_areas", "pedestrian_area"
            return None
        if (
            natural in ("water", "spring")
            or "water" in tags
            or "waterway" in tags
            or landuse in WATER_LANDUSE
            or tags.get("amenity") == "fountain"
        ):
            return "water", "water"
        if natural in GREEN_NATURAL or leisure in GREEN_LEISURE or landuse in GREEN_LANDUSE:
            return "green", "green"
        if leisure in SPORTS_LEISURE or "sport" in tags:
            return "sports", "sports"
        if landuse:
            return "landuse", "landuse"
        if "barrier" in tags:
            return "barriers", "barrier"
        if any(key in tags for key in POI_KEYS) or "man_made" in tags:
            return "pois", "poi"
        if "place" in tags:
            return "landuse", "place"
        return "misc", "misc"

    def class_for_highway_line(self, tags: dict[str, str]) -> tuple[str, str]:
        return "roads", "road"

    # -------------------------------------------------------------------- building
    def build_buildings(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]], set[int], set[int], set[int]]:
        building_features: list[dict[str, Any]] = []
        part_features: list[dict[str, Any]] = []
        outline_way_ids: set[int] = set()
        outline_rel_ids: set[int] = set()
        canonical_relation_ids: set[int] = set()

        # type=building relations are authoritative for their outline members.
        for rel_id, relation in self.relations.items():
            tags = relation["tags"]
            if tags.get("type") != "building":
                continue
            geometry = self.build_building_relation(rel_id)
            if geometry is None:
                self.warnings.append(f"Building relation {rel_id} has no outline geometry")
                continue
            canonical_relation_ids.add(rel_id)
            for member in relation["members"]:
                if member.get("role") in ("outline", "outer"):
                    if member.get("type") == "way":
                        outline_way_ids.add(int(member["ref"]))
                    elif member.get("type") == "relation":
                        outline_rel_ids.add(int(member["ref"]))
            building_features.append(
                self.make_feature(
                    "relation",
                    rel_id,
                    self.relation_with_outline_tags(rel_id),
                    geometry,
                    "buildings",
                    "building",
                )
            )

        # Ordinary building ways (not a building part, not an outline of a building relation).
        for way_id, way in self.ways.items():
            tags = way["tags"]
            if "building" not in tags or "building:part" in tags or way_id in outline_way_ids:
                continue
            geometry = self.way_as_polygon(way_id)
            if geometry is None:
                self.warnings.append(f"Building way {way_id} is not a closed polygon")
                continue
            building_features.append(
                self.make_feature("way", way_id, tags, geometry, "buildings", "building")
            )

        # Multipolygon buildings that are not outline members of a type=building relation.
        for rel_id, relation in self.relations.items():
            tags = relation["tags"]
            if (
                tags.get("type") == "building"
                or tags.get("type") != "multipolygon"
                or "building" not in tags
                or "building:part" in tags
                or rel_id in outline_rel_ids
            ):
                continue
            geometry = self.build_multipolygon_relation(rel_id)
            if geometry is None:
                self.warnings.append(f"Building multipolygon {rel_id} has no geometry")
                continue
            building_features.append(
                self.make_feature(
                    "relation",
                    rel_id,
                    self.relation_with_outline_tags(rel_id),
                    geometry,
                    "buildings",
                    "building",
                )
            )

        # building:part ways and multipolygons.
        for way_id, way in self.ways.items():
            tags = way["tags"]
            if "building:part" not in tags:
                continue
            geometry = self.way_as_polygon(way_id)
            if geometry is not None:
                if not all(ring_is_simple(ring) for ring in geometry["coordinates"]):
                    self.warnings.append(
                        f"Skipped building part way/{way_id}: self-intersecting ring in the OSM source"
                    )
                else:
                    part_features.append(
                        self.make_feature("way", way_id, tags, geometry, "building_parts", "building_part")
                    )
        for rel_id, relation in self.relations.items():
            tags = relation["tags"]
            if tags.get("type") != "multipolygon" or "building:part" not in tags:
                continue
            geometry = self.build_multipolygon_relation(rel_id)
            if geometry is not None:
                if not all(
                    ring_is_simple(ring)
                    for polygon in geometry_polygons(geometry)
                    for ring in polygon
                ):
                    self.warnings.append(
                        f"Skipped building part relation/{rel_id}: self-intersecting ring in the OSM source"
                    )
                else:
                    part_features.append(
                        self.make_feature("relation", rel_id, tags, geometry, "building_parts", "building_part")
                    )

        return building_features, part_features, canonical_relation_ids, outline_way_ids, outline_rel_ids

    # ------------------------------------------------------------------------ main
    def run(self) -> tuple[dict[str, list[dict[str, Any]]], dict[str, Any]]:
        layers: dict[str, list[dict[str, Any]]] = {name: [] for name in LAYER_ORDER}
        ignored_relations: Counter[str] = Counter()

        building_features, part_features, building_rel_ids, outline_way_ids, outline_rel_ids = (
            self.build_buildings()
        )
        layers["buildings"].extend(building_features)
        layers["building_parts"].extend(part_features)

        # Campus boundaries: main OSM relation plus the adjacent Canghai campus polygon.
        main_tags = dict(self.relations[RELATION_ID]["tags"])
        layers["campus_boundary"].append(
            self.make_feature(
                "relation",
                RELATION_ID,
                main_tags,
                self.main_boundary,
                "campus_boundary",
                "campus",
                {
                    "campus": "yuehai",
                    "in_campus": True,
                    "boundary_role": "main_campus",
                },
            )
        )
        if self.canghai_geometry is not None:
            canghai_tags = self.ways[CANGHAI_WAY_ID]["tags"]
            layers["campus_boundary"].append(
                self.make_feature(
                    "way",
                    CANGHAI_WAY_ID,
                    canghai_tags,
                    self.canghai_geometry,
                    "campus_boundary",
                    "campus",
                    {
                        "campus": "canghai",
                        "in_campus": True,
                        "boundary_role": "subcampus",
                    },
                )
            )

        # Ways: roads, pedestrian areas, water, green, sports, landuse, barriers, POIs.
        for way_id, way in self.ways.items():
            tags = way["tags"]
            if (
                not tags
                or way_id == CANGHAI_WAY_ID
                or "building" in tags
                or "building:part" in tags
            ):
                continue
            coords = self.way_coords(way_id)
            if not coords or len(coords) < 2:
                continue

            if "highway" in tags and tags.get("area") != "yes":
                layer, category = self.class_for_highway_line(tags)
                geometry = {"type": "LineString", "coordinates": coords}
            else:
                is_polygon_candidate = (
                    "highway" in tags
                    or "building" in tags
                    or "landuse" in tags
                    or "leisure" in tags
                    or "natural" in tags
                    or "amenity" in tags
                    or "water" in tags
                    or "waterway" in tags
                    or "barrier" not in tags
                )
                if is_polygon_candidate and self.way_as_polygon(way_id) is not None:
                    classified = self.classify_area(tags, "way")
                    if classified is None:
                        continue
                    layer, category = classified
                    geometry = self.way_as_polygon(way_id)
                else:
                    if "highway" in tags:
                        layer, category = self.class_for_highway_line(tags)
                        geometry = {"type": "LineString", "coordinates": coords}
                    else:
                        classified = self.classify_area(tags, "way")
                        if classified is None:
                            continue
                        layer, category = classified
                        if layer == "barriers" or "waterway" in tags:
                            geometry = {"type": "LineString", "coordinates": coords}
                        else:
                            # A tagged closed-feature candidate that is not closed:
                            # keep it as a line rather than dropping it silently.
                            geometry = {"type": "LineString", "coordinates": coords}
            layers[layer].append(
                self.make_feature("way", way_id, tags, geometry, layer, category)
            )

        # Relations with areal geometry (non-building multipolygons).
        for rel_id, relation in self.relations.items():
            tags = relation["tags"]
            rel_type = tags.get("type")
            if rel_id == RELATION_ID or rel_id in building_rel_ids:
                continue
            if rel_type == "multipolygon":
                if "building" in tags or "building:part" in tags:
                    continue
                geometry = self.build_multipolygon_relation(rel_id)
                if geometry is None:
                    continue
                classified = self.classify_area(tags, "relation")
                if classified is None:
                    continue
                layer, category = classified
            elif rel_type in ("restriction", "public_transport", "site", "route", "boundary", "route_master"):
                ignored_relations[rel_type] += 1
                continue
            else:
                ignored_relations[str(rel_type)] += 1
                continue
            layers[layer].append(
                self.make_feature("relation", rel_id, tags, geometry, layer, category)
            )

        # Nodes: gates, transit, POIs.
        for node_id, tags in self.node_tags.items():
            if not tags:
                continue
            lon, lat = self.nodes[node_id]
            geometry = {"type": "Point", "coordinates": [lon, lat]}
            if "barrier" in tags or ("entrance" in tags and tags.get("entrance") not in ("no", "exit")):
                category = "gate" if tags.get("barrier") == "gate" else "entrance"
                layers["gates"].append(
                    self.make_feature("node", node_id, tags, geometry, "gates", category)
                )
            elif (
                any(tags.get(key) == value for key, value in TRANSIT_TAGS)
                or tags.get("public_transport") in TRANSIT_PT
                or tags.get("railway") == "subway_entrance"
                or (tags.get("highway") == "elevator")
            ):
                if tags.get("railway") in ("station", "halt") or tags.get("public_transport") == "station":
                    category = "station"
                elif tags.get("railway") == "subway_entrance":
                    category = "subway_entrance"
                elif tags.get("highway") == "bus_stop" or tags.get("amenity") == "bus_station":
                    category = "bus_stop"
                else:
                    category = "platform"
                layers["transit"].append(
                    self.make_feature("node", node_id, tags, geometry, "transit", category)
                )
            elif "name" in tags or any(key in tags for key in POI_KEYS):
                layers["pois"].append(
                    self.make_feature("node", node_id, tags, geometry, "pois", "poi")
                )

        # Sort by OSM type/id inside each layer for deterministic output.
        type_rank = {"node": 0, "way": 1, "relation": 2}
        for features in layers.values():
            features.sort(
                key=lambda f: (
                    type_rank.get(f["properties"]["osm_type"], 9),
                    f["properties"]["osm_id"],
                )
            )

        summary = {
            "ignored_relations": dict(ignored_relations),
            "outline_way_ids": len(outline_way_ids),
            "outline_rel_ids": len(outline_rel_ids),
        }
        return layers, summary


def feature_collection(
    features: list[dict[str, Any]],
    *,
    name: str,
    description: str | None = None,
    attribution: str = "© OpenStreetMap contributors, ODbL 1.0",
) -> dict[str, Any]:
    collection: dict[str, Any] = {
        "type": "FeatureCollection",
        "name": name,
    }
    if description:
        collection["description"] = description
    collection["attribution"] = attribution
    bboxes = [bbox for f in features if (bbox := geometry_bbox(f["geometry"])) is not None]
    if bboxes:
        collection["bbox"] = [
            min(b[0] for b in bboxes),
            min(b[1] for b in bboxes),
            max(b[2] for b in bboxes),
            max(b[3] for b in bboxes),
        ]
    collection["features"] = features
    return collection


def write_json(path: Path, data: Any, *, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if compact:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(data, ensure_ascii=False, indent=2)
    path.write_text(text + ("\n" if not compact else ""), encoding="utf-8")


def main() -> None:
    if not RAW_PATH.exists():
        raise FileNotFoundError(f"Missing raw OSM file: {RAW_PATH}. Run download_osm.py first.")
    if not DOWNLOAD_INFO_PATH.exists():
        raise FileNotFoundError(f"Missing download info: {DOWNLOAD_INFO_PATH}")

    download_info = json.loads(DOWNLOAD_INFO_PATH.read_text(encoding="utf-8"))
    converter = Converter(RAW_PATH.read_bytes(), download_info)
    layers, summary = converter.run()
    ignored = summary["ignored_relations"]

    LAYER_DIR.mkdir(parents=True, exist_ok=True)
    all_features: list[dict[str, Any]] = []
    layer_stats: dict[str, Any] = {}
    for layer in LAYER_ORDER:
        features = layers[layer]
        if not features:
            continue
        collection = feature_collection(
            features,
            name=f"szu_yuehai_{layer}",
            description=LAYER_INFO.get(layer),
        )
        path = LAYER_DIR / f"{layer}.geojson"
        write_json(path, collection, compact=True)
        all_features.extend(features)
        layer_stats[layer] = {
            "file": f"data/geojson/layers/{layer}.geojson",
            "description": LAYER_INFO.get(layer, ""),
            "feature_count": len(features),
            "geometry_types": dict(sorted(Counter(f["geometry"]["type"] for f in features).items())),
            "bbox": collection.get("bbox"),
        }

    combined = feature_collection(
        all_features,
        name="szu_yuehai_all",
        description="深圳大学粤海校区及周边 OpenStreetMap 地图数据，按专题图层合并。",
    )
    combined["generated_at_utc"] = utc_now()
    write_json(COMBINED_PATH, combined, compact=True)

    main_bbox = geometry_bbox(converter.main_boundary)
    canghai_bbox = (
        geometry_bbox(converter.canghai_geometry)
        if converter.canghai_geometry is not None
        else None
    )
    metadata = {
        "schema_version": "1.0",
        "generated_at_utc": utc_now(),
        "crs": "EPSG:4326 (WGS 84), longitude/latitude, GeoJSON axis order [lon, lat]",
        "source": "OpenStreetMap",
        "copyright": "© OpenStreetMap contributors",
        "license": "ODbL 1.0",
        "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "attribution_url": "https://www.openstreetmap.org/copyright",
        "osm_base_utc": converter.osm_base,
        "download_info_file": "data/download_info.json",
        "raw_osm_file": "data/osm/szu_yuehai_campus.osm",
        "combined_geojson_file": "data/geojson/szu_yuehai_all.geojson",
        "extraction_bbox": download_info["extraction_bbox"],
        "campus": {
            "main": {
                "osm_type": "relation",
                "osm_id": RELATION_ID,
                "name": converter.resolve_name(converter.relations[RELATION_ID]["tags"]),
                "bbox": main_bbox,
                "area_m2": round(converter.area_m2(converter.main_boundary) or 0, 1),
                "boundary_role": "main_campus",
            },
            "subcampus": {
                "osm_type": "way",
                "osm_id": CANGHAI_WAY_ID,
                "name": converter.resolve_name(converter.ways[CANGHAI_WAY_ID]["tags"]),
                "bbox": canghai_bbox,
                "area_m2": round(converter.area_m2(converter.canghai_geometry) or 0, 1)
                if converter.canghai_geometry is not None
                else None,
                "boundary_role": "subcampus",
            },
        },
        "layer_order": [layer for layer in LAYER_ORDER if layer in layer_stats],
        "layers": layer_stats,
        "combined_feature_count": len(all_features),
        "osm_xml_counts": download_info.get("osm_xml", {}).get("counts"),
        "conversion_notes": [
            "All geometries are derived from the downloaded OSM snapshot; no external geometry was added.",
            "OSM multipolygon/building relations were assembled; building:part features are kept separate.",
            "Name resolution order: name > name:zh > name:zh-Hans > name:en.",
            "A feature's campus/in_campus fields are based on whether its representative point falls inside the main campus relation or the Canghai campus polygon; they are approximate flags for mixed/edge features.",
            "Lengths/areas are planar approximations in metres computed around the map's mid-latitude; use a geodesic library when survey-grade accuracy is needed.",
            "Properties keep original OSM keys (including keys with colons) and add osm_type, osm_id, layer, category, label, in_campus, campus, center_lon/center_lat (approximate representative point), plus length_m/area_m2 where meaningful.",
        ],
        "conversion_summary": {
            **summary,
            "warnings": sorted(set(converter.warnings)),
        },
    }
    write_json(METADATA_PATH, metadata)

    print(f"[done] layers written: {len(layer_stats)}")
    for layer, stats in layer_stats.items():
        print(f"  {layer:18s} {stats['feature_count']:4d}  {stats['geometry_types']}")
    print(f"[done] combined features: {len(all_features)} -> {COMBINED_PATH}")
    if converter.warnings:
        print("[warnings]")
        for warning in sorted(set(converter.warnings)):
            print("  -", warning)
    print(f"[done] main campus area: {metadata['campus']['main']['area_m2']:,.0f} m²")
    print(f"[done] Canghai area: {metadata['campus']['subcampus']['area_m2']} m²")
    if ignored:
        print(f"[info] ignored non-geometric relations by type: {ignored}")


if __name__ == "__main__":
    main()
