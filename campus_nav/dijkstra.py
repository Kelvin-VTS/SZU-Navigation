"""Dijkstra 最短路径搜索算法模块（用于与 A* 算法进行效率与正确性对比）。

基于 heapq 独立实现标准 Dijkstra 算法，返回与 A* 完全一致的 SearchResult 结构，
以便在页面与单元测试中直接对比总代价一致性与扩展节点数差异。
"""

from __future__ import annotations

import heapq
from typing import Iterable

from astar import SearchMode, SearchResult, reconstruct_path
from graph import CampusGraph, EdgeKey, normalize_edge_key


def dijkstra_search(
    graph: CampusGraph,
    start_id: str,
    goal_id: str,
    mode: SearchMode = "distance",
    blocked_edges: Iterable[EdgeKey] | None = None,
    accessible_only: bool = False,
) -> SearchResult:
    """使用手写 Dijkstra 算法在校园路网中规划最短路径。

    Args:
        graph: 校园路网 CampusGraph 对象。
        start_id: 起点节点 ID。
        goal_id: 终点节点 ID。
        mode: 搜索模式，'distance'（最短距离）或 'time'（最短时间）。
        blocked_edges: 被封锁的无向边集合。
        accessible_only: 是否仅通行无障碍道路（避开台阶）。

    Returns:
        SearchResult 对象；不可达时 reachable=False、path=None 且 status 给出明确说明。
    """
    if mode not in ("distance", "time"):
        raise ValueError(f"mode 必须为 'distance' 或 'time'，当前值: {mode}")

    if not graph.has_node(start_id) or not graph.has_node(goal_id):
        return SearchResult(
            reachable=False,
            status="起点或终点节点不存在于当前路网中",
            path=None,
            total_cost=None,
            total_distance=None,
            total_time=None,
            expanded_nodes=0,
            algorithm="Dijkstra",
            mode=mode,
            heuristic="none",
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
            algorithm="Dijkstra",
            mode=mode,
            heuristic="none",
            stairs_segments=0,
        )

    blocked_set = (
        {normalize_edge_key(u, v) for u, v in blocked_edges}
        if blocked_edges
        else set()
    )

    dist: dict[str, float] = {start_id: 0.0}
    parent: dict[str, str] = {}
    open_set: set[str] = {start_id}
    closed_set: set[str] = set()

    tie_breaker = 0
    heap: list[tuple[float, int, str]] = [(0.0, tie_breaker, start_id)]
    expanded_nodes = 0

    while heap:
        current_cost, _, current = heapq.heappop(heap)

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
                algorithm="Dijkstra",
                mode=mode,
                heuristic="none",
                stairs_segments=stairs_cnt,
            )

        for neighbor, edge in graph.get_neighbors(
            current,
            blocked_edges=blocked_set,
            accessible_only=accessible_only,
        ):
            if neighbor in closed_set:
                continue

            step_cost = edge.distance if mode == "distance" else edge.time
            new_cost = current_cost + step_cost

            if new_cost < dist.get(neighbor, float("inf")):
                dist[neighbor] = new_cost
                parent[neighbor] = current
                open_set.add(neighbor)
                tie_breaker += 1
                heapq.heappush(heap, (new_cost, tie_breaker, neighbor))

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
        algorithm="Dijkstra",
        mode=mode,
        heuristic="none",
    )
