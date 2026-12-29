"""校园路网图结构模块。

基于 NetworkX 封装校园步行路网数据，负责：
1. 从 JSON 文件加载节点、道路边、POI 与可选底图轮廓；
2. 提供邻接查询、欧氏距离计算、封路边过滤与无障碍过滤；
3. 提供路径总距离、预计步行时间与途径节点统计；
4. 保证图数据加载与算法/前端展示解耦。
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Sequence

import networkx as nx

EdgeKey = tuple[str, str]


@dataclass(frozen=True)
class NodeInfo:
    """路网节点信息。"""

    id: str
    x: float
    y: float
    name: str


@dataclass(frozen=True)
class EdgeInfo:
    """路网无向边信息。"""

    source: str
    target: str
    distance: float
    time: float
    accessible: bool
    road_name: str = ""
    highway: str = "footway"
    coords: tuple[tuple[float, float], ...] = ()

    @property
    def key(self) -> EdgeKey:
        """返回规范化无向边键（按端点 ID 字典序排序）。"""
        return normalize_edge_key(self.source, self.target)


@dataclass(frozen=True)
class POIInfo:
    """校园兴趣点（建筑/设施）信息。"""

    name: str
    node_id: str
    category: str = "其他"
    campus: str = "yuehai"


def normalize_edge_key(u: str, v: str) -> EdgeKey:
    """将无向边端点规范化为有序二元组，便于集合判重与封路匹配。"""
    return (u, v) if u <= v else (v, u)


class CampusGraph:
    """校园步行路网封装类（底层基于 NetworkX 无向图）。"""

    def __init__(
        self,
        nodes: Sequence[dict[str, Any]],
        edges: Sequence[dict[str, Any]],
        pois: Sequence[dict[str, Any]],
        meta: dict[str, Any] | None = None,
    ) -> None:
        """初始化校园路网图。

        Args:
            nodes: 节点字典列表，需包含 id, x, y, name。
            edges: 边字典列表，需包含 from, to, distance, time, accessible。
            pois: POI 字典列表，需包含 name, node_id。
            meta: 可选地图元信息字典。
        """
        self.meta: dict[str, Any] = dict(meta or {})
        self.graph: nx.Graph = nx.Graph()
        self.nodes: dict[str, NodeInfo] = {}
        self.edges: dict[EdgeKey, EdgeInfo] = {}
        self.pois: dict[str, POIInfo] = {}
        self.node_to_pois: dict[str, list[POIInfo]] = {}

        for raw in nodes:
            node = NodeInfo(
                id=str(raw["id"]),
                x=float(raw["x"]),
                y=float(raw["y"]),
                name=str(raw.get("name", raw["id"])),
            )
            self.nodes[node.id] = node
            self.graph.add_node(node.id, x=node.x, y=node.y, name=node.name)

        max_speed = 0.0
        for raw in edges:
            u = str(raw["from"])
            v = str(raw["to"])
            if u not in self.nodes or v not in self.nodes:
                raise ValueError(f"边 ({u}, {v}) 引用了不存在的节点。")
            distance = float(raw["distance"])
            time_s = float(raw["time"])
            if distance <= 0 or time_s <= 0:
                raise ValueError(f"边 ({u}, {v}) 的距离与时间必须为正数。")

            accessible = bool(raw.get("accessible", True))
            road_name = str(raw.get("road_name", ""))
            highway = str(raw.get("highway", "footway"))
            raw_coords = raw.get("coords")
            if raw_coords:
                coords = tuple((float(pt[0]), float(pt[1])) for pt in raw_coords)
            else:
                coords = (
                    (self.nodes[u].x, self.nodes[u].y),
                    (self.nodes[v].x, self.nodes[v].y),
                )

            edge = EdgeInfo(
                source=u,
                target=v,
                distance=distance,
                time=time_s,
                accessible=accessible,
                road_name=road_name,
                highway=highway,
                coords=coords,
            )
            key = edge.key
            self.edges[key] = edge
            self.graph.add_edge(
                u,
                v,
                distance=distance,
                time=time_s,
                accessible=accessible,
                road_name=road_name,
                highway=highway,
                coords=coords,
            )
            max_speed = max(max_speed, distance / time_s)

        for raw in pois:
            poi = POIInfo(
                name=str(raw["name"]),
                node_id=str(raw["node_id"]),
                category=str(raw.get("category", "其他")),
                campus=str(raw.get("campus", "yuehai")),
            )
            if poi.node_id not in self.nodes:
                raise ValueError(f"POI '{poi.name}' 引用了不存在的节点 '{poi.node_id}'。")
            self.pois[poi.name] = poi
            self.node_to_pois.setdefault(poi.node_id, []).append(poi)

        # 全图最大步行速度（用于时间模式启发式，严格保证可采纳性）
        meta_speed = float(self.meta.get("max_walk_speed_mps", 0.0))
        self._max_walk_speed: float = max(max_speed, meta_speed, 1e-6)

    @classmethod
    def from_json(cls, path: str | Path) -> CampusGraph:
        """从 JSON 文件加载并构造 CampusGraph 实例。"""
        json_path = Path(path)
        with json_path.open("r", encoding="utf-8") as f:
            data = json.load(f)
        return cls(
            nodes=data["nodes"],
            edges=data["edges"],
            pois=data.get("pois", []),
            meta=data.get("meta", {}),
        )

    @property
    def max_walk_speed(self) -> float:
        """全图最大允许步行速度（米/秒），保证欧氏距离/最大速度不高估实际耗时。"""
        return self._max_walk_speed

    def has_node(self, node_id: str) -> bool:
        """判断节点是否存在于路网中。"""
        return node_id in self.nodes

    def get_node(self, node_id: str) -> NodeInfo:
        """按 ID 获取节点信息。"""
        return self.nodes[node_id]

    def get_coords(self, node_id: str) -> tuple[float, float]:
        """获取节点平面坐标 (x, y)（米）。"""
        node = self.nodes[node_id]
        return (node.x, node.y)

    def euclidean_distance(self, u: str, v: str) -> float:
        """计算两个节点之间的平面欧氏直线距离（米）。"""
        nu = self.nodes[u]
        nv = self.nodes[v]
        return math.hypot(nu.x - nv.x, nu.y - nv.y)

    def chebyshev_distance(self, u: str, v: str) -> float:
        """计算两个节点之间的切比雪夫距离 max(|dx|, |dy|)（米）。"""
        nu = self.nodes[u]
        nv = self.nodes[v]
        return max(abs(nu.x - nv.x), abs(nu.y - nv.y))

    def get_edge(self, u: str, v: str) -> EdgeInfo | None:
        """获取两个节点之间的边对象，不存在时返回 None。"""
        return self.edges.get(normalize_edge_key(u, v))

    def get_neighbors(
        self,
        node_id: str,
        blocked_edges: Iterable[EdgeKey] | None = None,
        accessible_only: bool = False,
    ) -> list[tuple[str, EdgeInfo]]:
        """获取节点在给定封路与无障碍条件下的全部可通行邻居及边属性。

        Args:
            node_id: 当前节点 ID。
            blocked_edges: 被封锁的无向边集合（端点顺序不限）。
            accessible_only: 是否仅允许通行无障碍道路（过滤台阶）。

        Returns:
            [(neighbor_id, EdgeInfo), ...] 列表。
        """
        if node_id not in self.graph:
            return []
        blocked_set = (
            {normalize_edge_key(a, b) for a, b in blocked_edges}
            if blocked_edges
            else set()
        )
        result: list[tuple[str, EdgeInfo]] = []
        for neighbor in self.graph.neighbors(node_id):
            key = normalize_edge_key(node_id, neighbor)
            if key in blocked_set:
                continue
            edge = self.edges[key]
            if accessible_only and not edge.accessible:
                continue
            result.append((neighbor, edge))
        return result

    def get_poi_node_id(self, poi_name: str) -> str:
        """根据 POI 名称查询对应的路网节点 ID。"""
        if poi_name not in self.pois:
            raise KeyError(f"未找到 POI: {poi_name}")
        return self.pois[poi_name].node_id

    def list_pois(self, category: str | None = None) -> list[POIInfo]:
        """按类别和名称列出校园 POI。"""
        items = list(self.pois.values())
        if category:
            items = [p for p in items if p.category == category]
        return sorted(items, key=lambda p: (p.category, p.name))

    def list_edges(self) -> list[EdgeInfo]:
        """按规范化键排序列出全部道路边。"""
        return [self.edges[k] for k in sorted(self.edges.keys())]

    def format_edge_label(self, edge: EdgeInfo) -> str:
        """生成面向界面的道路中文展示标签（便于封路选择）。"""
        u_name = self.nodes[edge.source].name
        v_name = self.nodes[edge.target].name
        tag = " [台阶]" if not edge.accessible else ""
        if edge.road_name and "—" not in edge.road_name:
            return f"{edge.source}-{edge.target} | {edge.road_name} ({u_name} ↔ {v_name}, {edge.distance:.0f}m){tag}"
        return f"{edge.source}-{edge.target} | {u_name} ↔ {v_name} ({edge.distance:.0f}m){tag}"

    def compute_path_metrics(self, path: Sequence[str]) -> tuple[float, float, int]:
        """统计给定节点序列路径的总距离（米）、预计总时间（秒）与经过台阶边数。"""
        if len(path) < 2:
            return (0.0, 0.0, 0)
        total_distance = 0.0
        total_time = 0.0
        stairs_count = 0
        for u, v in zip(path[:-1], path[1:]):
            edge = self.get_edge(u, v)
            if edge is None:
                raise ValueError(f"路径中包含不存在的边: ({u}, {v})")
            total_distance += edge.distance
            total_time += edge.time
            if not edge.accessible:
                stairs_count += 1
        return (round(total_distance, 1), round(total_time, 1), stairs_count)

    def to_networkx(
        self,
        blocked_edges: Iterable[EdgeKey] | None = None,
        accessible_only: bool = False,
    ) -> nx.Graph:
        """返回应用封路与无障碍过滤后的 NetworkX 子图副本，便于图连通性等辅助分析。"""
        blocked_set = (
            {normalize_edge_key(a, b) for a, b in blocked_edges}
            if blocked_edges
            else set()
        )
        filtered = nx.Graph()
        for nid, node in self.nodes.items():
            filtered.add_node(nid, x=node.x, y=node.y, name=node.name)
        for key, edge in self.edges.items():
            if key in blocked_set:
                continue
            if accessible_only and not edge.accessible:
                continue
            filtered.add_edge(
                edge.source,
                edge.target,
                distance=edge.distance,
                time=edge.time,
                accessible=edge.accessible,
                road_name=edge.road_name,
            )
        return filtered


def load_backdrop(path: str | Path) -> dict[str, Any] | None:
    """加载可选的校园底图轮廓 JSON（校区边界、湖泊、运动场、建筑轮廓）。"""
    backdrop_path = Path(path)
    if not backdrop_path.exists():
        return None
    with backdrop_path.open("r", encoding="utf-8") as f:
        return json.load(f)
