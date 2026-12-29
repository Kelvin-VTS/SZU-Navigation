"""从 OpenStreetMap GeoJSON 图层提取深圳大学粤海+沧海校区步行路网。

本脚本读取项目根目录 `osm/data/geojson/layers/` 下的真实 OSM 专题图层，
完成局部平面米坐标投影、步行路网拓扑清洗与化简、真实校园 POI 绑定、
无障碍与通行速度建模，并输出：
1. `campus_nav/data/campus.json` —— 路径规划核心数据（nodes / edges / pois / meta）
2. `campus_nav/data/campus_backdrop.json` —— 轻量化底图轮廓（校区边界、湖泊、建筑、绿地/运动场）
"""

from __future__ import annotations

import heapq
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any

# 不同 OSM 道路类型的步行速度（米/秒）与无障碍属性
# 注意：MAX_WALK_SPEED 必须等于全图最大步行速度，确保时间模式启发式严格可采纳
HIGHWAY_SPEED_MPS: dict[str, float] = {
    "unclassified": 1.40,
    "residential": 1.40,
    "living_street": 1.40,
    "pedestrian": 1.35,
    "service": 1.25,
    "footway": 1.15,
    "path": 1.00,
    "steps": 0.65,
}
MAX_WALK_SPEED: float = max(HIGHWAY_SPEED_MPS.values())
WALKABLE_HIGHWAYS: set[str] = set(HIGHWAY_SPEED_MPS.keys())

# 精选深圳大学粤海校区 + 沧海校区代表性 POI（覆盖图书馆、教学楼、食堂、宿舍、操场、校门）
# 元组格式：(展示名称, 类别, 所属图层, OSM label, 所属校区筛选或None)
SELECTED_POIS: list[tuple[str, str, str, str, str | None]] = [
    # 图书馆
    ("图书馆北馆", "图书馆", "buildings", "图书馆北馆", "yuehai"),
    ("图书馆南馆", "图书馆", "buildings", "图书馆南馆", "yuehai"),
    # 教学楼与学院/办公楼
    ("科技楼", "教学楼", "buildings", "科技楼", "yuehai"),
    ("办公楼", "教学楼", "buildings", "办公楼", "yuehai"),
    ("实验楼", "教学楼", "buildings", "实验楼", "yuehai"),
    ("教学楼A座", "教学楼", "buildings", "A座", "yuehai"),
    ("教学楼C座", "教学楼", "buildings", "C座", "yuehai"),
    ("师范学院A楼", "教学楼", "buildings", "师范学院A楼", "yuehai"),
    ("国际会议厅", "教学楼", "buildings", "国际会议厅", "yuehai"),
    ("深圳大学演会中心", "教学楼", "buildings", "深圳大学演会中心", "yuehai"),
    ("学生活动中心", "教学楼", "buildings", "学生活动中心", "yuehai"),
    ("文科楼办公区", "教学楼", "buildings", "文科楼办公区", "yuehai"),
    ("致信楼", "教学楼", "buildings", "致信楼", "canghai"),
    ("致理楼L1", "教学楼", "buildings", "致理楼L1", "canghai"),
    ("致理楼L2", "教学楼", "buildings", "致理楼L2", "canghai"),
    ("土木工程学院", "教学楼", "buildings", "土木工程学院", "canghai"),
    ("计算机与软件学院楼", "教学楼", "buildings", "计算机与软件学院、电子科学与技术学院楼", "canghai"),
    # 食堂
    ("荔天餐厅", "食堂", "buildings", "荔天餐厅", "yuehai"),
    ("文山湖餐厅", "食堂", "buildings", "文山湖餐厅", "yuehai"),
    ("听山餐厅", "食堂", "buildings", "听山餐厅", "yuehai"),
    ("教工餐厅", "食堂", "buildings", "教工餐厅", "yuehai"),
    ("凯风餐厅（新西南餐厅）", "食堂", "buildings", "凯风餐厅（新西南餐厅）", "yuehai"),
    ("南校区餐厅", "食堂", "buildings", "南校区餐厅", "canghai"),
    # 宿舍
    ("红榴斋", "宿舍", "buildings", "红榴斋", "yuehai"),
    ("雨鹃斋", "宿舍", "buildings", "雨鹃斋", "yuehai"),
    ("留学生楼", "宿舍", "buildings", "留学生楼", "yuehai"),
    ("海星楼", "宿舍", "buildings", "海星楼", "yuehai"),
    ("紫檀轩", "宿舍", "buildings", "紫檀轩", "yuehai"),
    ("冬筑", "宿舍", "buildings", "冬筑", "canghai"),
    # 操场与体育场馆
    ("深圳大学体育馆", "操场", "sports", "深圳大学体育馆", "yuehai"),
    ("元平体育馆", "操场", "buildings", "元平体育馆", "yuehai"),
    ("海边足球场", "操场", "sports", "海边足球场", "yuehai"),
    ("南区运动广场", "操场", "sports", "南区运动广场", "yuehai"),
    ("游泳馆", "操场", "buildings", "游泳馆", "yuehai"),
    # 校门
    ("深圳大学北门", "校门", "gates", "深圳大学北门", "yuehai"),
    ("西北门", "校门", "gates", "西北门", "yuehai"),
    ("粤海东门", "校门", "gates", "东门", "yuehai"),
    ("致远门", "校门", "gates", "致远门", "canghai"),
    ("沧海东门", "校门", "gates", "东门", "canghai"),
]

PointKey = tuple[float, float]


def load_geojson(path: Path) -> list[dict[str, Any]]:
    """读取 GeoJSON 文件中的 features 列表。"""
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)["features"]


def compute_projection(layers_dir: Path) -> dict[str, float]:
    """根据校区边界计算 WGS84 到局部平面米坐标的投影参数。"""
    boundaries = load_geojson(layers_dir / "campus_boundary.geojson")
    lons: list[float] = []
    lats: list[float] = []
    for feat in boundaries:
        for ring in feat["geometry"]["coordinates"]:
            for lon, lat in ring:
                lons.append(lon)
                lats.append(lat)

    lon0 = min(lons)
    lat0 = min(lats)
    lat_mid = (min(lats) + max(lats)) / 2.0
    m_per_lat = 110540.0
    m_per_lon = 111320.0 * math.cos(math.radians(lat_mid))
    return {
        "lon0": lon0,
        "lat0": lat0,
        "lat_mid": lat_mid,
        "m_per_lon": m_per_lon,
        "m_per_lat": m_per_lat,
    }


def project_lonlat(lon: float, lat: float, proj: dict[str, float]) -> tuple[float, float]:
    """将 WGS84 (lon, lat) 投影为局部平面坐标 (x, y)（单位：米）。"""
    x = (lon - proj["lon0"]) * proj["m_per_lon"]
    y = (lat - proj["lat0"]) * proj["m_per_lat"]
    return (round(x, 2), round(y, 2))


def raw_shortest_path(
    adj: dict[PointKey, list[dict[str, Any]]],
    start: PointKey,
    goal: PointKey,
    allowed_nodes: set[PointKey] | None = None,
    accessible_only: bool = False,
) -> dict[str, Any] | None:
    """在原始 OSM 路网中求两点最短实际步行路径（返回真实折线、距离、时间与无障碍标记）。"""
    if start == goal:
        return None
    pq: list[tuple[float, PointKey]] = [(0.0, start)]
    dist: dict[PointKey, float] = {start: 0.0}
    parent: dict[PointKey, tuple[PointKey, dict[str, Any]]] = {}

    while pq:
        d_u, u = heapq.heappop(pq)
        if d_u > dist.get(u, float("inf")):
            continue
        if u == goal:
            break
        for edge in adj[u]:
            v = edge["to"]
            if allowed_nodes is not None and v not in allowed_nodes and v != goal:
                continue
            if accessible_only and not edge["accessible"]:
                continue
            nd = d_u + edge["distance"]
            if nd < dist.get(v, float("inf")):
                dist[v] = nd
                parent[v] = (u, edge)
                heapq.heappush(pq, (nd, v))

    if goal not in parent:
        return None

    # 回溯路径并累计属性
    pts: list[PointKey] = [goal]
    total_dist = 0.0
    total_time = 0.0
    accessible = True
    road_names: list[str] = []
    highways: list[str] = []
    cur = goal
    while cur != start:
        prev, edge = parent[cur]
        pts.append(prev)
        total_dist += edge["distance"]
        total_time += edge["time"]
        accessible = accessible and edge["accessible"]
        if edge["road_name"]:
            road_names.append(edge["road_name"])
        highways.append(edge["highway"])
        cur = prev
    pts.reverse()

    # 取主要道路名与类型
    road_name = ""
    if road_names:
        road_name = max(set(road_names), key=road_names.count)
    highway = "steps" if not accessible else max(set(highways), key=highways.count)
    return {
        "points": pts,
        "distance": total_dist,
        "time": total_time,
        "accessible": accessible,
        "road_name": road_name,
        "highway": highway,
    }


def extract_largest_component(
    adj: dict[PointKey, list[dict[str, Any]]],
    accessible_only: bool = False,
) -> set[PointKey]:
    """提取无向图的最大连通分量。"""
    seen: set[PointKey] = set()
    best: set[PointKey] = set()
    for node in adj:
        if node in seen:
            continue
        comp: set[PointKey] = set()
        stack = [node]
        seen.add(node)
        while stack:
            u = stack.pop()
            comp.add(u)
            for edge in adj[u]:
                if accessible_only and not edge["accessible"]:
                    continue
                v = edge["to"]
                if v not in seen:
                    seen.add(v)
                    stack.append(v)
        if len(comp) > len(best):
            best = comp
    return best


def build_campus_graph(layers_dir: Path, cluster_radius_m: float = 55.0) -> tuple[dict[str, Any], dict[str, Any]]:
    """从 OSM 图层构建简化且真实对齐的校园步行路网和底图轮廓。"""
    proj = compute_projection(layers_dir)
    roads = load_geojson(layers_dir / "roads.geojson")

    # 1. 筛选校内步行道路 + 连接粤海与沧海校区的跨街天桥/联络道（召南天桥等）
    campus_roads = [
        r
        for r in roads
        if r["properties"].get("in_campus")
        and r["properties"].get("highway") in WALKABLE_HIGHWAYS
    ]
    in_pts = {
        (round(c[0], 7), round(c[1], 7))
        for r in campus_roads
        for c in r["geometry"]["coordinates"]
    }
    connector_roads = [
        r
        for r in roads
        if not r["properties"].get("in_campus")
        and r["properties"].get("highway") in WALKABLE_HIGHWAYS
        and (
            r["properties"].get("label") == "召南天桥"
            or (r["properties"].get("bridge") == "yes" and (r["properties"].get("length_m") or 0) < 600)
        )
        and any((round(c[0], 7), round(c[1], 7)) in in_pts for c in r["geometry"]["coordinates"])
    ]

    # 2. 构建原始 OSM 细粒度路网
    raw_adj: dict[PointKey, list[dict[str, Any]]] = defaultdict(list)
    pt_xy: dict[PointKey, tuple[float, float]] = {}

    for feat in campus_roads + connector_roads:
        props = feat["properties"]
        hw = props.get("highway", "footway")
        speed = HIGHWAY_SPEED_MPS.get(hw, 1.15)
        accessible = hw != "steps"
        road_name = props.get("label") or ""
        coords = feat["geometry"]["coordinates"]
        for i in range(len(coords) - 1):
            u = (round(coords[i][0], 7), round(coords[i][1], 7))
            v = (round(coords[i + 1][0], 7), round(coords[i + 1][1], 7))
            if u == v:
                continue
            if u not in pt_xy:
                pt_xy[u] = project_lonlat(u[0], u[1], proj)
            if v not in pt_xy:
                pt_xy[v] = project_lonlat(v[0], v[1], proj)
            ux, uy = pt_xy[u]
            vx, vy = pt_xy[v]
            dist = math.hypot(vx - ux, vy - uy)
            if dist < 1e-6:
                continue
            seg_time = dist / speed
            raw_adj[u].append(
                {
                    "to": v,
                    "distance": dist,
                    "time": seg_time,
                    "accessible": accessible,
                    "highway": hw,
                    "road_name": road_name,
                }
            )
            raw_adj[v].append(
                {
                    "to": u,
                    "distance": dist,
                    "time": seg_time,
                    "accessible": accessible,
                    "highway": hw,
                    "road_name": road_name,
                }
            )

    lcc = extract_largest_component(raw_adj, accessible_only=False)
    acc_lcc = extract_largest_component(raw_adj, accessible_only=True)
    # 仅保留最大连通分量内的节点与边
    raw_adj = {
        u: [e for e in edges if e["to"] in lcc]
        for u, edges in raw_adj.items()
        if u in lcc
    }

    # 3. 匹配并吸附真实校园 POI 到最近的无障碍连通道路节点
    layer_cache: dict[str, list[dict[str, Any]]] = {}
    poi_records: list[dict[str, Any]] = []
    used_poi_pts: set[PointKey] = set()
    acc_pts_list = sorted(acc_lcc)

    for display_name, category, layer_name, osm_label, campus_filter in SELECTED_POIS:
        if layer_name not in layer_cache:
            layer_cache[layer_name] = load_geojson(layers_dir / f"{layer_name}.geojson")
        candidates = [
            f
            for f in layer_cache[layer_name]
            if f["properties"].get("in_campus")
            and f["properties"].get("label") == osm_label
            and (campus_filter is None or f["properties"].get("campus") == campus_filter)
        ]
        if not candidates:
            raise ValueError(f"未在 OSM 图层 {layer_name} 中找到 POI: {osm_label} ({campus_filter})")
        feat = candidates[0]
        cx, cy = project_lonlat(
            feat["properties"]["center_lon"],
            feat["properties"]["center_lat"],
            proj,
        )
        # 选择距离建筑质心最近且未被占用的道路节点
        ranked = sorted(
            acc_pts_list,
            key=lambda p: math.hypot(pt_xy[p][0] - cx, pt_xy[p][1] - cy),
        )
        chosen = next(p for p in ranked if p not in used_poi_pts)
        used_poi_pts.add(chosen)
        poi_records.append(
            {
                "name": display_name,
                "category": category,
                "campus": feat["properties"].get("campus") or "yuehai",
                "raw_pt": chosen,
                "building_xy": (cx, cy),
            }
        )

    poi_by_raw_pt = {rec["raw_pt"]: rec for rec in poi_records}

    # 4. 基于真实路网距离的图 Voronoi 聚类：
    #    先锁定所有 POI 节点为独立簇中心，再按沿路网步行距离贪心补充路口簇中心，
    #    最后用多源 Dijkstra 将每个原始节点归入沿路网最近的簇中心。
    #    这样每个簇内部严格沿路网连通，绝不会跨墙/跨湖错误合并！
    def graph_ball(seed: PointKey, radius_m: float) -> set[PointKey]:
        visited: dict[PointKey, float] = {seed: 0.0}
        pq: list[tuple[float, PointKey]] = [(0.0, seed)]
        while pq:
            d_u, u = heapq.heappop(pq)
            if d_u > visited[u]:
                continue
            for edge in raw_adj[u]:
                nd = d_u + edge["distance"]
                if nd <= radius_m and nd < visited.get(edge["to"], float("inf")):
                    visited[edge["to"]] = nd
                    heapq.heappush(pq, (nd, edge["to"]))
        return set(visited.keys())

    cluster_centers: list[PointKey] = [rec["raw_pt"] for rec in poi_records]
    covered: set[PointKey] = set()
    for center in cluster_centers:
        covered |= graph_ball(center, cluster_radius_m)

    # 将未被 POI 邻域覆盖的原始节点按度数降序选为交叉口簇中心
    remaining = sorted(
        (p for p in raw_adj if p not in covered),
        key=lambda p: (-len(raw_adj[p]), pt_xy[p][0], pt_xy[p][1]),
    )
    for pt in remaining:
        if pt in covered:
            continue
        cluster_centers.append(pt)
        covered |= graph_ball(pt, cluster_radius_m)

    # 多源 Dijkstra 划分图 Voronoi 单元，保证每个簇内部严格连通
    cluster_of: dict[PointKey, PointKey] = {}
    dist_to_center: dict[PointKey, float] = {}
    ms_pq: list[tuple[float, int, PointKey, PointKey]] = []
    for idx, center in enumerate(cluster_centers):
        dist_to_center[center] = 0.0
        cluster_of[center] = center
        heapq.heappush(ms_pq, (0.0, idx, center, center))

    center_rank = {c: idx for idx, c in enumerate(cluster_centers)}
    while ms_pq:
        d_u, rank, u, owner = heapq.heappop(ms_pq)
        if d_u > dist_to_center.get(u, float("inf")):
            continue
        for edge in raw_adj[u]:
            v = edge["to"]
            nd = d_u + edge["distance"]
            if nd < dist_to_center.get(v, float("inf")):
                dist_to_center[v] = nd
                cluster_of[v] = owner
                heapq.heappush(ms_pq, (nd, center_rank[owner], v, owner))

    # 4.3 收集簇间直接邻接关系（区分纯台阶连边与常规连边）
    cluster_links: dict[tuple[PointKey, PointKey], list[dict[str, Any]]] = defaultdict(list)
    cluster_members: dict[PointKey, set[PointKey]] = defaultdict(set)
    for pt, center in cluster_of.items():
        cluster_members[center].add(pt)

    for u, edges in raw_adj.items():
        cu = cluster_of[u]
        for e in edges:
            v = e["to"]
            cv = cluster_of[v]
            if cu == cv:
                continue
            key = (cu, cv) if cu < cv else (cv, cu)
            cluster_links[key].append(e)

    # 5. 对每一对相邻簇，沿两簇并集内的原始 OSM 路网计算真实折线路径、距离、时间与无障碍标记
    simplified_edges: dict[tuple[PointKey, PointKey], dict[str, Any]] = {}
    for cu, cv in sorted(cluster_links.keys()):
        raw_cross = cluster_links[(cu, cv)]
        has_accessible_link = any(e["accessible"] for e in raw_cross)
        local_nodes = cluster_members[cu] | cluster_members[cv]
        path_info = raw_shortest_path(
            raw_adj,
            cu,
            cv,
            allowed_nodes=local_nodes,
            accessible_only=has_accessible_link,
        )
        if path_info is None:
            path_info = raw_shortest_path(
                raw_adj,
                cu,
                cv,
                allowed_nodes=local_nodes,
                accessible_only=False,
            )
        if path_info is None:
            continue

        euclid = math.hypot(pt_xy[cu][0] - pt_xy[cv][0], pt_xy[cu][1] - pt_xy[cv][1])

        # 保留部分纯台阶边（如果原簇间连边全为 steps，或最短局部路径明确经过台阶）
        if not has_accessible_link:
            path_info["accessible"] = False
            path_info["highway"] = "steps"
            # 按台阶步行速度重算时间，保证时间模式能感知台阶更慢
            path_info["time"] = path_info["distance"] / HIGHWAY_SPEED_MPS["steps"]

        # 数学严谨性校验：向上取整到 0.1，严格保证 distance >= euclid 且 time >= distance / MAX_WALK_SPEED
        dist_m = max(round(path_info["distance"], 1), math.ceil((euclid + 0.05) * 10.0) / 10.0)
        min_time = dist_m / MAX_WALK_SPEED
        time_s = max(round(path_info["time"], 1), math.ceil(min_time * 10.0) / 10.0)

        coords_xy = [[pt_xy[p][0], pt_xy[p][1]] for p in path_info["points"]]
        # 对过密折线做简单步长抽稀，减小 JSON 体积同时保留道路曲率
        if len(coords_xy) > 12:
            step = max(1, len(coords_xy) // 10)
            coords_xy = coords_xy[::step] + ([coords_xy[-1]] if coords_xy[-1] != coords_xy[::step][-1] else [])

        simplified_edges[(cu, cv)] = {
            "u": cu,
            "v": cv,
            "distance": dist_m,
            "time": time_s,
            "accessible": bool(path_info["accessible"]),
            "highway": path_info["highway"],
            "road_name": path_info["road_name"],
            "coords": coords_xy,
        }

    # 5.5 无障碍连通性修复：确保所有 POI 在仅通行无障碍边（accessible=True）时也彼此可达
    #     若某个 POI 因 Voronoi 边界刚好被台阶切隔，则沿原始 OSM 无障碍路网补充一条到最近无障碍簇中心的真实道路边
    acc_simp_adj: dict[PointKey, set[PointKey]] = defaultdict(set)
    for (cu, cv), edata in simplified_edges.items():
        if edata["accessible"]:
            acc_simp_adj[cu].add(cv)
            acc_simp_adj[cv].add(cu)

    poi_pts = [rec["raw_pt"] for rec in poi_records]
    seed_poi = poi_pts[0]
    for _ in range(len(poi_pts)):
        seen_acc: set[PointKey] = {seed_poi}
        st_acc = [seed_poi]
        while st_acc:
            x = st_acc.pop()
            for nb in acc_simp_adj[x]:
                if nb not in seen_acc:
                    seen_acc.add(nb)
                    st_acc.append(nb)
        missing_pois = [p for p in poi_pts if p not in seen_acc]
        if not missing_pois:
            break
        target_p = missing_pois[0]
        # 找已连通集合中欧氏距离最近的若干簇中心，沿原始 OSM 无障碍路网连边
        candidates = sorted(
            seen_acc,
            key=lambda c: math.hypot(pt_xy[c][0] - pt_xy[target_p][0], pt_xy[c][1] - pt_xy[target_p][1]),
        )[:5]
        best_bridge = None
        for cand in candidates:
            info = raw_shortest_path(raw_adj, target_p, cand, allowed_nodes=None, accessible_only=True)
            if info is not None and (best_bridge is None or info["distance"] < best_bridge[1]["distance"]):
                best_bridge = (cand, info)
        if best_bridge is None:
            break
        cand, info = best_bridge
        key = (target_p, cand) if target_p < cand else (cand, target_p)
        euclid = math.hypot(pt_xy[target_p][0] - pt_xy[cand][0], pt_xy[target_p][1] - pt_xy[cand][1])
        dist_m = max(round(info["distance"], 1), math.ceil((euclid + 0.05) * 10.0) / 10.0)
        time_s = max(round(info["time"], 1), math.ceil((dist_m / MAX_WALK_SPEED) * 10.0) / 10.0)
        coords_xy = [[pt_xy[p][0], pt_xy[p][1]] for p in info["points"]]
        if key[0] != target_p:
            coords_xy.reverse()
        if len(coords_xy) > 12:
            step = max(1, len(coords_xy) // 10)
            coords_xy = coords_xy[::step] + ([coords_xy[-1]] if coords_xy[-1] != coords_xy[::step][-1] else [])
        simplified_edges[key] = {
            "u": key[0],
            "v": key[1],
            "distance": dist_m,
            "time": time_s,
            "accessible": True,
            "highway": info["highway"],
            "road_name": info["road_name"],
            "coords": coords_xy,
        }
        acc_simp_adj[key[0]].add(key[1])
        acc_simp_adj[key[1]].add(key[0])

    # 6. 裁剪非 POI 死胡同（度为 1 的冗余叶节点）并只保留主连通分量
    simp_adj: dict[PointKey, set[PointKey]] = defaultdict(set)
    for cu, cv in simplified_edges:
        simp_adj[cu].add(cv)
        simp_adj[cv].add(cu)

    changed = True
    while changed:
        changed = False
        for node in list(simp_adj.keys()):
            if node not in poi_by_raw_pt and len(simp_adj[node]) <= 1:
                for nb in list(simp_adj[node]):
                    simp_adj[nb].discard(node)
                    key = (node, nb) if node < nb else (nb, node)
                    simplified_edges.pop(key, None)
                del simp_adj[node]
                changed = True

    # 确保所有 POI 在同一个连通分量内
    seen_s: set[PointKey] = set()
    best_comp: set[PointKey] = set()
    for node in simp_adj:
        if node in seen_s:
            continue
        comp: set[PointKey] = set()
        st = [node]
        seen_s.add(node)
        while st:
            x = st.pop()
            comp.add(x)
            for nb in simp_adj[x]:
                if nb not in seen_s:
                    seen_s.add(nb)
                    st.append(nb)
        if len(comp) > len(best_comp):
            best_comp = comp

    active_nodes = sorted(best_comp, key=lambda p: (pt_xy[p][1], pt_xy[p][0]))
    node_id_map: dict[PointKey, str] = {}
    nodes_out: list[dict[str, Any]] = []
    poi_counter = 1
    junction_counter = 1

    for pt in active_nodes:
        x, y = pt_xy[pt]
        if pt in poi_by_raw_pt:
            nid = f"P{poi_counter:02d}"
            poi_counter += 1
            name = poi_by_raw_pt[pt]["name"]
        else:
            nid = f"J{junction_counter:02d}"
            junction_counter += 1
            name = f"校内路口{junction_counter - 1:02d}"
        node_id_map[pt] = nid
        nodes_out.append({"id": nid, "x": x, "y": y, "name": name})

    edges_out: list[dict[str, Any]] = []
    for (cu, cv), edata in sorted(simplified_edges.items()):
        if cu not in node_id_map or cv not in node_id_map:
            continue
        u_id = node_id_map[cu]
        v_id = node_id_map[cv]
        label = edata["road_name"]
        if not label:
            u_name = poi_by_raw_pt[cu]["name"] if cu in poi_by_raw_pt else u_id
            v_name = poi_by_raw_pt[cv]["name"] if cv in poi_by_raw_pt else v_id
            suffix = "（台阶）" if not edata["accessible"] else ""
            label = f"{u_name}—{v_name}{suffix}"
        edges_out.append(
            {
                "from": u_id,
                "to": v_id,
                "distance": edata["distance"],
                "time": edata["time"],
                "accessible": edata["accessible"],
                "road_name": label,
                "highway": edata["highway"],
                "coords": edata["coords"],
            }
        )

    pois_out: list[dict[str, Any]] = []
    for rec in poi_records:
        pt = rec["raw_pt"]
        if pt not in node_id_map:
            raise RuntimeError(f"POI {rec['name']} 未落入最终连通图！")
        pois_out.append(
            {
                "name": rec["name"],
                "node_id": node_id_map[pt],
                "category": rec["category"],
                "campus": rec["campus"],
            }
        )

    campus_data = {
        "meta": {
            "campus_name": "深圳大学（粤海校区 + 沧海校区）",
            "source": "OpenStreetMap (© OpenStreetMap contributors, ODbL 1.0)",
            "coordinate_unit": "meter",
            "max_walk_speed_mps": MAX_WALK_SPEED,
            "node_count": len(nodes_out),
            "edge_count": len(edges_out),
            "poi_count": len(pois_out),
            "projection": proj,
        },
        "nodes": nodes_out,
        "edges": edges_out,
        "pois": pois_out,
    }

    # 7. 构建轻量化底图轮廓（校区边界、湖泊水体、运动场与主要建筑轮廓）
    backdrop: dict[str, list[dict[str, Any]]] = {
        "boundaries": [],
        "water": [],
        "sports": [],
        "buildings": [],
    }

    def project_ring(ring: list[list[float]], max_pts: int = 80) -> list[list[float]]:
        pts = [list(project_lonlat(lon, lat, proj)) for lon, lat in ring]
        if len(pts) > max_pts:
            step = max(1, len(pts) // max_pts)
            pts = pts[::step] + [pts[0]]
        return pts

    for feat in load_geojson(layers_dir / "campus_boundary.geojson"):
        ring = feat["geometry"]["coordinates"][0]
        backdrop["boundaries"].append(
            {
                "name": feat["properties"].get("name") or "",
                "ring": project_ring(ring, max_pts=120),
            }
        )

    for feat in load_geojson(layers_dir / "water.geojson"):
        if not feat["properties"].get("in_campus"):
            continue
        if feat["geometry"]["type"] == "Polygon":
            ring = feat["geometry"]["coordinates"][0]
            backdrop["water"].append(
                {
                    "name": feat["properties"].get("label") or "",
                    "ring": project_ring(ring, max_pts=60),
                }
            )

    for feat in load_geojson(layers_dir / "sports.geojson"):
        if not feat["properties"].get("in_campus"):
            continue
        if feat["geometry"]["type"] == "Polygon":
            ring = feat["geometry"]["coordinates"][0]
            backdrop["sports"].append(
                {
                    "name": feat["properties"].get("label") or "",
                    "ring": project_ring(ring, max_pts=40),
                }
            )

    for feat in load_geojson(layers_dir / "buildings.geojson"):
        if not feat["properties"].get("in_campus"):
            continue
        if (feat["properties"].get("area_m2") or 0) < 250:
            continue
        geom = feat["geometry"]
        if geom["type"] == "Polygon":
            rings = [geom["coordinates"][0]]
        elif geom["type"] == "MultiPolygon":
            rings = [poly[0] for poly in geom["coordinates"]]
        else:
            continue
        for ring in rings:
            backdrop["buildings"].append(
                {
                    "name": feat["properties"].get("label") or "",
                    "ring": project_ring(ring, max_pts=30),
                }
            )

    return campus_data, backdrop


def main() -> None:
    """运行离线转换脚本并输出 JSON 数据与质量校验报告。"""
    project_root = Path(__file__).resolve().parents[2]
    layers_dir = project_root / "osm" / "data" / "geojson" / "layers"
    out_dir = Path(__file__).resolve().parents[1] / "data"
    out_dir.mkdir(parents=True, exist_ok=True)

    campus_data, backdrop = build_campus_graph(layers_dir, cluster_radius_m=115.0)

    campus_path = out_dir / "campus.json"
    backdrop_path = out_dir / "campus_backdrop.json"
    with campus_path.open("w", encoding="utf-8") as f:
        json.dump(campus_data, f, ensure_ascii=False, indent=2)
    with backdrop_path.open("w", encoding="utf-8") as f:
        json.dump(backdrop, f, ensure_ascii=False, separators=(",", ":"))

    # 数据质量与可采纳性自动校验
    nodes_by_id = {n["id"]: n for n in campus_data["nodes"]}
    inaccessible_cnt = sum(1 for e in campus_data["edges"] if not e["accessible"])
    for e in campus_data["edges"]:
        u, v = nodes_by_id[e["from"]], nodes_by_id[e["to"]]
        euclid = math.hypot(u["x"] - v["x"], u["y"] - v["y"])
        assert e["distance"] + 1e-6 >= euclid, f"边 {e['from']}-{e['to']} 距离小于欧氏距离"
        assert e["time"] + 1e-6 >= e["distance"] / MAX_WALK_SPEED, f"边 {e['from']}-{e['to']} 速度超过上限"

    print(
        f"生成成功：{campus_path}\n"
        f"  节点数: {len(campus_data['nodes'])}\n"
        f"  边数:   {len(campus_data['edges'])}（其中非无障碍台阶边: {inaccessible_cnt}）\n"
        f"  POI 数: {len(campus_data['pois'])}\n"
        f"  底图轮廓: {backdrop_path} "
        f"(边界 {len(backdrop['boundaries'])}, 水体 {len(backdrop['water'])}, "
        f"运动场 {len(backdrop['sports'])}, 建筑 {len(backdrop['buildings'])})"
    )


if __name__ == "__main__":
    main()
