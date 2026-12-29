#!/usr/bin/env python3
"""Quality checks for the generated SZU Yuehai OSM/GeoJSON package.

Checks:
- OSM XML: unique IDs, complete references, presence of the campus relation.
- GeoJSON: layer/metadata consistency, unique feature IDs, finite coordinates,
  closed/oriented rings, holes inside outers, and simple (non-self-intersecting)
  polygon rings.

Uses only the Python standard library.
"""

from __future__ import annotations

import json
import math
import xml.etree.ElementTree as ET
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
RAW_PATH = DATA_DIR / "osm" / "szu_yuehai_campus.osm"
INFO_PATH = DATA_DIR / "download_info.json"
METADATA_PATH = DATA_DIR / "metadata.json"
LAYERS_DIR = DATA_DIR / "geojson" / "layers"
COMBINED_PATH = DATA_DIR / "geojson" / "szu_yuehai_all.geojson"


def polygon_parts(geometry: dict[str, Any]) -> list[list[list[list[float]]]]:
    if geometry["type"] == "Polygon":
        return [geometry["coordinates"]]
    if geometry["type"] == "MultiPolygon":
        return geometry["coordinates"]
    return []


def iter_positions(geometry: dict[str, Any]):
    def visit(value: Any):
        if isinstance(value, list) and value and isinstance(value[0], (int, float)):
            yield value
        elif isinstance(value, list):
            for item in value:
                yield from visit(item)

    yield from visit(geometry.get("coordinates"))


def signed_area2(ring: list[list[float]]) -> float:
    return sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(ring, ring[1:]))


def point_in_ring(point: list[float], ring: list[list[float]]) -> bool:
    x, y = point[0], point[1]
    inside = False
    for (x1, y1), (x2, y2) in zip(ring, ring[1:]):
        if (y1 > y) != (y2 > y):
            if x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
                inside = not inside
    return inside


def point_in_polygon(point: list[float], polygon: list[list[list[float]]]) -> bool:
    return point_in_ring(point, polygon[0]) and not any(
        point_in_ring(point, hole) for hole in polygon[1:]
    )


def orient(a: list[float], b: list[float], c: list[float]) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def on_segment(a: list[float], b: list[float], p: list[float]) -> bool:
    return (
        min(a[0], b[0]) - 1e-12 <= p[0] <= max(a[0], b[0]) + 1e-12
        and min(a[1], b[1]) - 1e-12 <= p[1] <= max(a[1], b[1]) + 1e-12
    )


def segments_intersect(
    a: list[float], b: list[float], c: list[float], d: list[float]
) -> bool:
    o1, o2 = orient(a, b, c), orient(a, b, d)
    o3, o4 = orient(c, d, a), orient(c, d, b)
    eps = 1e-14
    if ((o1 > eps and o2 < -eps) or (o1 < -eps and o2 > eps)) and (
        (o3 > eps and o4 < -eps) or (o3 < -eps and o4 > eps)
    ):
        return True
    if abs(o1) <= eps and on_segment(a, b, c):
        return True
    if abs(o2) <= eps and on_segment(a, b, d):
        return True
    if abs(o3) <= eps and on_segment(c, d, a):
        return True
    if abs(o4) <= eps and on_segment(c, d, b):
        return True
    return False


def ring_self_intersections(ring: list[list[float]]) -> int:
    segments = list(zip(ring, ring[1:]))
    count = 0
    n = len(segments)
    for i in range(n):
        a, b = segments[i]
        if a == b:
            continue
        for j in range(i + 1, n):
            if j == i + 1 or (i == 0 and j == n - 1):
                continue
            c, d = segments[j]
            if c == d:
                continue
            if segments_intersect(a, b, c, d):
                count += 1
    return count


def validate_ring(
    ring: list[list[float]],
    *,
    exterior: bool,
    label: str,
    errors: list[str],
) -> None:
    if len(ring) < 4:
        errors.append(f"{label}: ring has fewer than 4 positions")
        return
    if ring[0] != ring[-1]:
        errors.append(f"{label}: ring is not closed")
        return
    if len({(p[0], p[1]) for p in ring[:-1]}) < 3:
        errors.append(f"{label}: ring has fewer than 3 distinct vertices")
        return
    area2 = signed_area2(ring)
    if abs(area2) < 1e-15:
        errors.append(f"{label}: ring has zero area")
    if exterior and area2 <= 0:
        errors.append(f"{label}: exterior is not counter-clockwise")
    if not exterior and area2 >= 0:
        errors.append(f"{label}: hole is not clockwise")
    intersections = ring_self_intersections(ring)
    if intersections:
        errors.append(f"{label}: ring self-intersections={intersections}")


def validate_geometry(geometry: dict[str, Any], label: str, errors: list[str]) -> None:
    geom_type = geometry.get("type")
    coords = geometry.get("coordinates")
    if geom_type not in {"Point", "MultiPoint", "LineString", "MultiLineString", "Polygon", "MultiPolygon"}:
        errors.append(f"{label}: unsupported geometry type {geom_type!r}")
        return
    positions = list(iter_positions(geometry))
    if not positions:
        errors.append(f"{label}: empty geometry")
        return
    for lon, lat in positions:
        if not (math.isfinite(lon) and math.isfinite(lat)):
            errors.append(f"{label}: non-finite coordinate")
            break
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            errors.append(f"{label}: coordinate out of range [{lon}, {lat}]")
            break
    if geom_type == "Point":
        if not (isinstance(coords, list) and len(coords) == 2):
            errors.append(f"{label}: invalid Point")
    elif geom_type == "LineString":
        if len(coords) < 2:
            errors.append(f"{label}: line has fewer than 2 positions")
    elif geom_type == "MultiLineString":
        for index, line in enumerate(coords):
            if len(line) < 2:
                errors.append(f"{label}: line part {index} has fewer than 2 positions")
    elif geom_type in {"Polygon", "MultiPolygon"}:
        polygons = polygon_parts(geometry)
        for polygon_index, polygon in enumerate(polygons):
            if not polygon:
                errors.append(f"{label}: empty polygon part {polygon_index}")
                continue
            if len(polygon[0]) < 4:
                errors.append(f"{label}: exterior ring too short")
            for ring_index, ring in enumerate(polygon):
                validate_ring(
                    ring,
                    exterior=(ring_index == 0),
                    label=f"{label} p{polygon_index} r{ring_index}",
                    errors=errors,
                )
            outer = polygon[0]
            for hole in polygon[1:]:
                if hole and not point_in_ring(hole[0], outer):
                    errors.append(f"{label}: hole is not inside its outer ring")
            # Check that the first boundary point of each hole is not inside another hole
            # (overlapping holes are invalid for simple polygons).
            for hole_index, hole in enumerate(polygon[1:]):
                for other_index, other in enumerate(polygon[1:]):
                    if hole_index != other_index and hole and point_in_ring(hole[0], other):
                        errors.append(f"{label}: holes {hole_index} and {other_index} overlap")


def validate_osm(errors: list[str]) -> dict[str, Any]:
    root = ET.parse(RAW_PATH).getroot()
    ids: dict[str, list[str]] = {}
    for kind in ("node", "way", "relation"):
        ids[kind] = [element.get("id", "") for element in root.findall(kind)]
        duplicates = [key for key, count in Counter(ids[kind]).items() if count > 1]
        if duplicates:
            errors.append(f"OSM {kind}: {len(duplicates)} duplicate IDs")
    node_ids, way_ids, rel_ids = (set(ids[kind]) for kind in ("node", "way", "relation"))
    missing = Counter()
    for way in root.findall("way"):
        for nd in way.findall("nd"):
            if nd.get("ref") not in node_ids:
                missing["way_node"] += 1
    for relation in root.findall("relation"):
        for member in relation.findall("member"):
            kind, ref = member.get("type"), member.get("ref")
            if kind == "node" and ref not in node_ids:
                missing["relation_node"] += 1
            elif kind == "way" and ref not in way_ids:
                missing["relation_way"] += 1
            elif kind == "relation" and ref not in rel_ids:
                missing["relation_relation"] += 1
    if any(missing.values()):
        errors.append(f"OSM missing references: {dict(missing)}")
    if "13900447" not in rel_ids:
        errors.append("OSM campus relation 13900447 is missing")
    # Outer ring of the campus must be closed and complete.
    campus = next((r for r in root.findall("relation") if r.get("id") == "13900447"), None)
    if campus is not None:
        outer = next(
            (m for m in campus.findall("member") if m.get("type") == "way" and m.get("role") == "outer"),
            None,
        )
        if outer is None:
            errors.append("Campus relation has no outer way")
        else:
            way = next((w for w in root.findall("way") if w.get("id") == outer.get("ref")), None)
            if way is None:
                errors.append("Campus outer way is missing from XML")
            else:
                refs = [nd.get("ref") for nd in way.findall("nd")]
                if len(refs) < 4 or refs[0] != refs[-1]:
                    errors.append("Campus outer way is not a closed ring")
    meta = root.find("meta")
    return {
        "nodes": len(ids["node"]),
        "ways": len(ids["way"]),
        "relations": len(ids["relation"]),
        "osm_base_utc": None if meta is None else meta.get("osm_base"),
        "missing_references": dict(missing),
    }


def main() -> None:
    errors: list[str] = []
    info = json.loads(INFO_PATH.read_text(encoding="utf-8"))
    metadata = json.loads(METADATA_PATH.read_text(encoding="utf-8"))
    osm_stats = validate_osm(errors)

    all_layer_features: list[dict[str, Any]] = []
    layer_ids: Counter[str] = Counter()
    geometry_counts: Counter[str] = Counter()
    feature_count = 0
    center_missing = 0
    for layer, layer_meta in metadata["layers"].items():
        path = ROOT / layer_meta["file"]
        if not path.exists():
            errors.append(f"Missing layer file: {path}")
            continue
        collection = json.loads(path.read_text(encoding="utf-8"))
        if collection.get("type") != "FeatureCollection":
            errors.append(f"{layer}: not a FeatureCollection")
        features = collection.get("features", [])
        if len(features) != layer_meta["feature_count"]:
            errors.append(f"{layer}: feature_count metadata mismatch")
        expected_types = Counter(layer_meta.get("geometry_types", {}))
        actual_types = Counter(feature["geometry"]["type"] for feature in features)
        if expected_types != actual_types:
            errors.append(f"{layer}: geometry_types metadata mismatch {expected_types} != {actual_types}")
        for feature in features:
            feature_count += 1
            feature_id = feature.get("id")
            if not feature_id:
                errors.append(f"{layer}: feature without id")
                continue
            layer_ids[feature_id] += 1
            geometry_counts[feature["geometry"]["type"]] += 1
            props = feature.get("properties", {})
            if "center_lon" not in props or "center_lat" not in props:
                center_missing += 1
            if props.get("layer") != layer:
                errors.append(f"{layer}/{feature_id}: props.layer mismatch")
            validate_geometry(feature["geometry"], f"{layer}/{feature_id}", errors)
        all_layer_features.extend(features)

    duplicates = [feature_id for feature_id, count in layer_ids.items() if count > 1]
    if duplicates:
        errors.append(f"{len(duplicates)} OSM feature IDs occur in more than one layer")

    combined = json.loads(COMBINED_PATH.read_text(encoding="utf-8"))
    combined_features = combined["features"]
    if len(combined_features) != metadata["combined_feature_count"]:
        errors.append("Combined feature_count metadata mismatch")
    if len(combined_features) != len(all_layer_features):
        errors.append("Combined feature count does not equal sum of layer features")
    combined_ids = [f.get("id") for f in combined_features]
    if len(set(combined_ids)) != len(combined_ids):
        errors.append("Combined GeoJSON has duplicate feature IDs")

    if metadata.get("osm_xml_counts") != {
        "node": osm_stats["nodes"],
        "way": osm_stats["ways"],
        "relation": osm_stats["relations"],
    }:
        errors.append("metadata.osm_xml_counts does not match the raw OSM file")
    if info.get("osm_xml", {}).get("osm_base_utc") != osm_stats["osm_base_utc"]:
        errors.append("download_info snapshot does not match raw OSM file")
    if not metadata["campus"]["main"]["bbox"]:
        errors.append("Missing main campus bbox")

    print("OSM elements:", osm_stats)
    print(f"GeoJSON: {feature_count} features in {len(metadata['layers'])} layers; {len(combined_features)} combined")
    print("Geometry types:", dict(sorted(geometry_counts.items())))
    print("Features without representative point:", center_missing)
    if errors:
        print(f"FAILED with {len(errors)} error(s):")
        for error in errors[:100]:
            print("  -", error)
        raise SystemExit(1)
    print("PASS: all OSM reference, metadata and geometry checks succeeded.")


if __name__ == "__main__":
    main()
