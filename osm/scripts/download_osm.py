#!/usr/bin/env python3
"""Download a self-contained OpenStreetMap extract for SZU Yuehai Campus.

The script:
1. Looks up OSM relation 13900447 (深圳大学(粤海校区)) with Nominatim.
2. Expands its bounding box by 150 m so that the adjacent Canghai campus and
   surrounding streets are included as map context.
3. Downloads every local node/way/area relation from the Overpass API,
   including all nodes needed by the downloaded ways.
4. Stores the untouched Overpass XML plus its query and source metadata.

Only the Python standard library is required.
"""

from __future__ import annotations

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
OSM_DIR = DATA_DIR / "osm"
INFO_PATH = DATA_DIR / "download_info.json"
QUERY_PATH = OSM_DIR / "query.overpassql"
RAW_PATH = OSM_DIR / "szu_yuehai_campus.osm"

RELATION_ID = 13900447
CAMPUS_NAME = "深圳大学(粤海校区)"
PADDING_METERS = 150
USER_AGENT = "SZU-campus-map-download/1.0 (educational GIS project)"

NOMINATIM_URL = (
    "https://nominatim.openstreetmap.org/lookup"
    "?osm_ids=R13900447&format=jsonv2&polygon_geojson=1"
    "&extratags=1&namedetails=1&accept-language=zh-CN"
)
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def request_bytes(
    url: str,
    *,
    data: bytes | None = None,
    timeout: int = 60,
) -> bytes:
    headers = {"User-Agent": USER_AGENT, "Accept": "*/*"}
    if data is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded; charset=utf-8"
    request = urllib.request.Request(url, data=data, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.read()


def fetch_relation_metadata() -> dict:
    payload = json.loads(request_bytes(NOMINATIM_URL).decode("utf-8"))
    if not payload:
        raise RuntimeError("Nominatim returned no result for relation 13900447")
    item = payload[0]
    if str(item.get("osm_id")) != str(RELATION_ID):
        raise RuntimeError(f"Unexpected Nominatim relation: {item.get('osm_id')}")
    return item


def padded_bbox(
    south: float,
    west: float,
    north: float,
    east: float,
    padding_m: float,
) -> dict:
    mid_lat = (south + north) / 2
    d_lat = padding_m / 110_574.0
    d_lon = padding_m / (111_320.0 * math.cos(math.radians(mid_lat)))
    return {
        "south": round(south - d_lat, 6),
        "west": round(west - d_lon, 6),
        "north": round(north + d_lat, 6),
        "east": round(east + d_lon, 6),
        "padding_m": padding_m,
    }


def make_overpass_query(bbox: dict) -> str:
    b = f"{bbox['south']},{bbox['west']},{bbox['north']},{bbox['east']}"
    return f"""[out:xml][timeout:180];
// Local map features and context within the padded Yuehai Campus bbox.
// Long-distance subway/rail alignments are intentionally excluded: they are
// irrelevant to campus navigation and otherwise drag in geometry kilometres
// beyond the map. Railway station and entrance nodes are still downloaded.
(
  node({b});
  way({b})["railway"!~"subway|light_rail|rail|construction"];
  relation({b})["type"!~"route|boundary|route_master"];
)->.local;
// Include every descendant so that all way node references and multipolygon
// rings are complete, and use a single union output to avoid duplicate IDs.
(
  .local;
  .local >;
);
out meta;
"""


def fetch_overpass(query: str) -> tuple[bytes, str]:
    encoded = urllib.parse.urlencode({"data": query}).encode("utf-8")
    errors: list[str] = []
    for endpoint in OVERPASS_ENDPOINTS:
        try:
            print(f"[overpass] requesting {endpoint} ...", flush=True)
            started = time.time()
            payload = request_bytes(endpoint, data=encoded, timeout=300)
            if b"<osm" not in payload[:500]:
                raise RuntimeError("response is not OSM XML")
            print(
                f"[overpass] received {len(payload):,} bytes "
                f"in {time.time() - started:.1f}s",
                flush=True,
            )
            return payload, endpoint
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, RuntimeError) as exc:
            detail = ""
            if isinstance(exc, urllib.error.HTTPError):
                try:
                    detail = exc.read().decode("utf-8", "replace")[:400]
                except Exception:
                    detail = ""
            message = f"{endpoint}: {type(exc).__name__}: {exc} {detail}".strip()
            errors.append(message)
            print(f"[overpass] failed: {message}", flush=True)
            time.sleep(3)
    raise RuntimeError("All Overpass endpoints failed:\n" + "\n".join(errors))


def inspect_osm(xml_bytes: bytes) -> tuple[dict, dict]:
    root = ET.fromstring(xml_bytes)
    meta_el = root.find("meta")
    osm_base = None if meta_el is None else meta_el.get("osm_base")

    ids: dict[str, set[str]] = {"node": set(), "way": set(), "relation": set()}
    for element in root:
        if element.tag in ids:
            ids[element.tag].add(element.get("id", ""))

    node_ids = {n.get("id") for n in root.findall("node")}
    way_ids = {w.get("id") for w in root.findall("way")}
    missing_refs = {"way_node": 0, "relation_node": 0, "relation_way": 0, "relation_relation": 0}
    for way in root.findall("way"):
        for nd in way.findall("nd"):
            if nd.get("ref") not in node_ids:
                missing_refs["way_node"] += 1
    for relation in root.findall("relation"):
        for member in relation.findall("member"):
            kind = member.get("type")
            ref = member.get("ref")
            if kind == "node" and ref not in node_ids:
                missing_refs["relation_node"] += 1
            elif kind == "way" and ref not in way_ids:
                missing_refs["relation_way"] += 1
            elif kind == "relation" and ref not in ids["relation"]:
                missing_refs["relation_relation"] += 1

    info = {
        "osm_base_utc": osm_base,
        "counts": {kind: len(value) for kind, value in ids.items()},
        "missing_references": missing_refs,
        "has_campus_relation": str(RELATION_ID) in ids["relation"],
        "xml_generator": root.get("generator"),
    }
    return info, {"root": root}


def main() -> None:
    OSM_DIR.mkdir(parents=True, exist_ok=True)

    print("[nominatim] looking up relation 13900447 ...", flush=True)
    relation = fetch_relation_metadata()
    bbox_values = [float(v) for v in relation["boundingbox"]]
    # Nominatim order: south, north, west, east.
    south, north, west, east = bbox_values
    bbox = padded_bbox(south, west, north, east, PADDING_METERS)

    query = make_overpass_query(bbox)
    QUERY_PATH.write_text(query, encoding="utf-8")
    xml_bytes, endpoint = fetch_overpass(query)

    info_osm, _ = inspect_osm(xml_bytes)
    if not info_osm["has_campus_relation"]:
        raise RuntimeError("Downloaded extract does not contain campus relation 13900447")
    if any(info_osm["missing_references"].values()):
        raise RuntimeError(f"Incomplete references in extract: {info_osm['missing_references']}")

    RAW_PATH.write_bytes(xml_bytes)

    info = {
        "source": "OpenStreetMap",
        "license": "Open Database License (ODbL) 1.0",
        "copyright": "© OpenStreetMap contributors",
        "license_url": "https://opendatacommons.org/licenses/odbl/1-0/",
        "attribution_url": "https://www.openstreetmap.org/copyright",
        "downloaded_at_utc": utc_now(),
        "overpass_endpoint": endpoint,
        "overpass_query_file": "data/osm/query.overpassql",
        "raw_osm_file": "data/osm/szu_yuehai_campus.osm",
        "relation": {
            "osm_type": "relation",
            "osm_id": RELATION_ID,
            "name": relation.get("name", CAMPUS_NAME),
            "display_name": relation.get("display_name"),
            "nominatim_bbox_south_north_west_east": bbox_values,
            "nominatim_polygon_geojson": relation.get("geojson"),
        },
        "extraction_bbox": bbox,
        "osm_xml": info_osm,
        "notes": [
            "The raw XML contains complete ways/relations, also for members whose nodes lie outside the bbox.",
            "Long-distance railway alignments are excluded; railway stations/entrances remain.",
            "Route, route_master and administrative boundary relations are not expanded.",
        ],
    }
    INFO_PATH.write_text(json.dumps(info, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"[done] raw OSM: {RAW_PATH}")
    print(
        "[done] nodes={node:,} ways={way:,} relations={relation:,}; snapshot {osm_base}".format(
            **info_osm["counts"], osm_base=info_osm["osm_base_utc"]
        )
    )
    print(
        "[done] bbox: "
        f"{bbox['south']}, {bbox['west']} → {bbox['north']}, {bbox['east']} "
        f"(pad {PADDING_METERS} m)"
    )


if __name__ == "__main__":
    main()
