"""A* 最短路径搜索算法核心模块（基于 heapq 自主实现）。

核心设计：
- 不调用 networkx.astar_path，完全基于优先队列 heapq 手写实现；
- 显式维护 g_score、f_score、parent、open_set、closed_set；
- 支持最短距离（distance）与最短时间（time）两种模式；
- 支持可插拔可采纳启发式函数：
  - euclidean：欧氏距离（距离模式）或 欧氏距离 / 全图最大步行速度（时间模式）
  - chebyshev：切比雪夫距离（严格小于等于欧氏距离，用于不同启发式对比实验）
  - zero：零启发式（退化为无启发式搜索，与 Dijkstra 等价）
- 支持动态封路边集合与无障碍通行过滤。
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass, field
from typing import Callable, Iterable, Literal

from graph import CampusGraph, EdgeKey, normalize_edge_key

SearchMode = Literal["distance", "time"]
HeuristicName = Literal["euclidean", "chebyshev", "zero"]
HeuristicFunc = Callable[[CampusGraph, str, str, SearchMode], float]


@dataclass
class SearchResult:
    """路径规划搜索结果统一结构（供 A* 与 Dijkstra 共同返回）。"""

    reachable: bool
    status: str
    path: list[str] | None
    total_cost: float | None
    total_distance: float | None
    total_time: float | None
    expanded_nodes: int
    open_set_nodes: set[str] = field(default_factory=set)
    closed_set_nodes: set[str] = field(default_factory=set)
    algorithm: str = "A*"
    mode: str = "distance"
    heuristic: str = "euclidean"
    stairs_segments: int = 0


def euclidean_heuristic(graph: CampusGraph, node_id: str, goal_id: str, mode: SearchMode) -> float:
    """欧氏距离可采纳启发式函数。

    - 距离模式：返回两点平面直线距离（米），因道路长度恒 >= 直线距离，严格不高估；
    - 时间模式：返回 直线距离 / 全图最大步行速度（秒），因任意道路速度 <= 最大步行速度，严格不高估。
    """
    straight_m = graph.euclidean_distance(node_id, goal_id)
    if mode == "distance":
        return straight_m
    if mode == "time":
        return straight_m / graph.max_walk_speed
    raise ValueError(f"不支持的搜索模式: {mode}")


def chebyshev_heuristic(graph: CampusGraph, node_id: str, goal_id: str, mode: SearchMode) -> float:
    """切比雪夫距离可采纳启发式函数（信息量弱于欧氏距离，用于对比实验）。

    因 max(|dx|, |dy|) <= sqrt(dx^2 + dy^2)，在任意平面路网上均严格可采纳。
    """
    cheb_m = graph.chebyshev_distance(node_id, goal_id)
    if mode == "distance":
        return cheb_m
    if mode == "time":
        return cheb_m / graph.max_walk_speed
    raise ValueError(f"不支持的搜索模式: {mode}")


def zero_heuristic(graph: CampusGraph, node_id: str, goal_id: str, mode: SearchMode) -> float:
    """零启发式函数 h(n) = 0（严格可采纳，搜索行为退化为 Dijkstra）。"""
    _ = (graph, node_id, goal_id, mode)
    return 0.0


HEURISTICS: dict[str, HeuristicFunc] = {
    "euclidean": euclidean_heuristic,
    "chebyshev": chebyshev_heuristic,
    "zero": zero_heuristic,
}


def reconstruct_path(parent: dict[str, str], start_id: str, goal_id: str) -> list[str]:
    """根据 parent 前驱字典从终点回溯重构完整节点路径。"""
    path: list[str] = [goal_id]
    current = goal_id
    while current != start_id:
        current = parent[current]
        path.append(current)
    path.reverse()
    return path


def astar_search(
    graph: CampusGraph,
    start_id: str,
    goal_id: str,
    mode: SearchMode = "distance",
    blocked_edges: Iterable[EdgeKey] | None = None,
    accessible_only: bool = False,
    heuristic: HeuristicName = "euclidean",
) -> SearchResult:
    """使用手写 A* 算法在校园路网中规划最优步行路径。

    Args:
        graph: 校园路网 CampusGraph 对象。
        start_id: 起点节点 ID。
        goal_id: 终点节点 ID。
        mode: 搜索模式，'distance'（最短距离）或 'time'（最短时间）。
        blocked_edges: 被封锁的无向边集合。
        accessible_only: 是否仅通行无障碍道路（避开台阶）。
        heuristic: 启发式函数名称，可选 'euclidean'、'chebyshev'、'zero'。

    Returns:
        SearchResult 对象；不可达时 reachable=False、path=None 且 status 给出明确说明。
    """
    if mode not in ("distance", "time"):
        raise ValueError(f"mode 必须为 'distance' 或 'time'，当前值: {mode}")
    if heuristic not in HEURISTICS:
        raise ValueError(f"不支持的启发式类型: {heuristic}，可选: {list(HEURISTICS.keys())}")

    if not graph.has_node(start_id) or not graph.has_node(goal_id):
        return SearchResult(
            reachable=False,
            status="起点或终点节点不存在于当前路网中",
            path=None,
            total_cost=None,
            total_distance=None,
            total_time=None,
            expanded_nodes=0,
            algorithm="A*",
            mode=mode,
            heuristic=heuristic,
        )

    if start_id == goal_id:
        return SearchResult(
            reachable=True,
            status="起点与终点相同，无需步行",
            path=[start_id],
            total_cost=0.0,
            total_distance=0.0,
            total_time=0.0,
            expanded_nodes=0,
            open_set_nodes=set(),
            closed_set_nodes={start_id},
            algorithm="A*",
            mode=mode,
            heuristic=heuristic,
            stairs_segments=0,
        )

    h_func = HEURISTICS[heuristic]
    blocked_set = (
        {normalize_edge_key(u, v) for u, v in blocked_edges}
        if blocked_edges
        else set()
    )

    # 核心状态数据结构
    g_score: dict[str, float] = {start_id: 0.0}
    f_score: dict[str, float] = {start_id: h_func(graph, start_id, goal_id, mode)}
    parent: dict[str, str] = {}
    open_set: set[str] = {start_id}
    closed_set: set[str] = set()

    # 优先队列元素格式：(f_score, g_score 反向微调/入队序号, node_id)
    # 当 f_score 相同时，偏向更大 g_score（更接近目标）可进一步减少无效平局扩展
    tie_breaker = 0
    open_heap: list[tuple[float, float, int, str]] = [
        (f_score[start_id], -0.0, tie_breaker, start_id)
    ]
    expanded_nodes = 0

    while open_heap:
        _, _, _, current = heapq.heappop(open_heap)

        # 惰性删除：若该节点已以更优代价出队扩展过，则直接跳过过时条目
        if current in closed_set:
            continue

        open_set.discard(current)
        closed_set.add(current)
        expanded_nodes += 1

        if current == goal_id:
            path = reconstruct_path(parent, start_id, goal_id)
            total_distance, total_time, stairs_cnt = graph.compute_path_metrics(path)
            total_cost = total_distance if mode == "distance" else total_time
            return SearchResult(
                reachable=True,
                status="成功找到最优路径",
                path=path,
                total_cost=round(total_cost, 1),
                total_distance=total_distance,
                total_time=total_time,
                expanded_nodes=expanded_nodes,
                open_set_nodes=set(open_set),
                closed_set_nodes=set(closed_set),
                algorithm="A*",
                mode=mode,
                heuristic=heuristic,
                stairs_segments=stairs_cnt,
            )

        current_g = g_score[current]
        for neighbor, edge in graph.get_neighbors(
            current,
            blocked_edges=blocked_set,
            accessible_only=accessible_only,
        ):
            if neighbor in closed_set:
                continue

            step_cost = edge.distance if mode == "distance" else edge.time
            tentative_g = current_g + step_cost

            if tentative_g < g_score.get(neighbor, float("inf")):
                parent[neighbor] = current
                g_score[neighbor] = tentative_g
                h_val = h_func(graph, neighbor, goal_id, mode)
                new_f = tentative_g + h_val
                f_score[neighbor] = new_f
                open_set.add(neighbor)
                tie_breaker += 1
                heapq.heappush(open_heap, (new_f, -tentative_g, tie_breaker, neighbor))

    return SearchResult(
        reachable=False,
        status="当前条件下不可达",
        path=None,
        total_cost=None,
        total_distance=None,
        total_time=None,
        expanded_nodes=expanded_nodes,
        open_set_nodes=set(open_set),
        closed_set_nodes=set(closed_set),
        algorithm="A*",
        mode=mode,
        heuristic=heuristic,
    )
