"""校园地图导航系统 A* 与 Dijkstra 算法单元测试。

运行方式（在 campus_nav 目录下）：
    pytest -v
"""

from __future__ import annotations

import math
import sys
from pathlib import Path

import networkx as nx
import pytest

# 确保从仓库根目录或 campus_nav 目录运行 pytest 都能正确导入模块
CAMPUS_NAV_DIR = Path(__file__).resolve().parents[1]
if str(CAMPUS_NAV_DIR) not in sys.path:
    sys.path.insert(0, str(CAMPUS_NAV_DIR))

from astar import astar_search
from dijkstra import dijkstra_search
from graph import CampusGraph, normalize_edge_key

DATA_PATH = CAMPUS_NAV_DIR / "data" / "campus.json"


@pytest.fixture(scope="module")
def campus_graph() -> CampusGraph:
    """加载真实深圳大学校园路网数据用于测试。"""
    return CampusGraph.from_json(DATA_PATH)


def test_dataset_admissibility_invariants(campus_graph: CampusGraph) -> None:
    """验证校园路网满足节点/边/POI 规模及启发式可采纳性数学前提。"""
    assert len(campus_graph.nodes) >= 30
    assert len(campus_graph.edges) >= 50
    assert len(campus_graph.pois) >= 6

    max_v = campus_graph.max_walk_speed
    for edge in campus_graph.list_edges():
        straight = campus_graph.euclidean_distance(edge.source, edge.target)
        assert edge.distance + 1e-6 >= straight, (
            f"边 {edge.source}-{edge.target} 距离小于欧氏直线距离，将破坏距离启发式可采纳性"
        )
        assert edge.time + 1e-6 >= edge.distance / max_v, (
            f"边 {edge.source}-{edge.target} 耗时小于最大速度下界，将破坏时间启发式可采纳性"
        )


def test_normal_start_goal_path(campus_graph: CampusGraph) -> None:
    """测试普通起终点路径规划正确性，并与 NetworkX 参考最短路长度交叉验证。"""
    start_id = campus_graph.get_poi_node_id("图书馆北馆")
    goal_id = campus_graph.get_poi_node_id("致信楼")

    res = astar_search(campus_graph, start_id, goal_id, mode="distance")
    assert res.reachable is True
    assert res.path is not None
    assert res.path[0] == start_id
    assert res.path[-1] == goal_id
    assert res.expanded_nodes > 0

    # 验证路径中每一段边均合法存在
    for u, v in zip(res.path[:-1], res.path[1:]):
        assert campus_graph.get_edge(u, v) is not None

    # 与 NetworkX 参考最短路长度比对（仅用于测试校验，主实现不依赖它）
    nx_graph = campus_graph.to_networkx()
    ref_len = nx.shortest_path_length(nx_graph, start_id, goal_id, weight="distance")
    assert math.isclose(res.total_cost or 0.0, ref_len, abs_tol=0.15)


def test_adjacent_nodes_and_same_node(campus_graph: CampusGraph) -> None:
    """测试相邻节点直达路径以及起点与终点重合时的边界行为。"""
    # 选取一条真实边，验证若直接边是最优（或至少路径总代价 <= 该边距离）
    sample_edge = campus_graph.list_edges()[0]
    u, v = sample_edge.source, sample_edge.target
    res = astar_search(campus_graph, u, v, mode="distance")
    assert res.reachable is True
    assert res.path is not None
    assert res.path[0] == u and res.path[-1] == v
    assert (res.total_cost or 0.0) <= sample_edge.distance + 1e-6

    # 构造确定性小图测试严格相邻节点（2 节点直连）
    mini = CampusGraph(
        nodes=[
            {"id": "A", "x": 0.0, "y": 0.0, "name": "图书馆"},
            {"id": "B", "x": 100.0, "y": 0.0, "name": "教学楼"},
            {"id": "C", "x": 50.0, "y": 80.0, "name": "食堂"},
        ],
        edges=[
            {"from": "A", "to": "B", "distance": 100.0, "time": 80.0, "accessible": True},
            {"from": "A", "to": "C", "distance": 95.0, "time": 76.0, "accessible": True},
            {"from": "C", "to": "B", "distance": 95.0, "time": 76.0, "accessible": True},
        ],
        pois=[
            {"name": "图书馆", "node_id": "A"},
            {"name": "教学楼", "node_id": "B"},
        ],
    )
    direct = astar_search(mini, "A", "B", mode="distance")
    assert direct.reachable is True
    assert direct.path == ["A", "B"]
    assert math.isclose(direct.total_cost or 0.0, 100.0, abs_tol=1e-6)

    # 起点与终点相同
    same = astar_search(campus_graph, u, u, mode="distance")
    assert same.reachable is True
    assert same.path == [u]
    assert same.total_cost == 0.0


def test_roadblock_rerouting(campus_graph: CampusGraph) -> None:
    """测试封锁原最优路径上的边后，A* 能够正确重算绕行路线。"""
    start_id = campus_graph.get_poi_node_id("深圳大学北门")
    goal_id = campus_graph.get_poi_node_id("图书馆南馆")

    original = astar_search(campus_graph, start_id, goal_id, mode="distance")
    assert original.reachable and original.path is not None and len(original.path) >= 3

    # 封锁原路径中间某一条边
    mid_idx = len(original.path) // 2
    blocked_edge = normalize_edge_key(original.path[mid_idx - 1], original.path[mid_idx])

    rerouted = astar_search(
        campus_graph,
        start_id,
        goal_id,
        mode="distance",
        blocked_edges=[blocked_edge],
    )
    assert rerouted.reachable is True
    assert rerouted.path is not None
    assert rerouted.path != original.path

    # 新路径绝对不能经过被封锁的边
    new_edge_keys = {
        normalize_edge_key(u, v) for u, v in zip(rerouted.path[:-1], rerouted.path[1:])
    }
    assert blocked_edge not in new_edge_keys
    assert (rerouted.total_cost or 0.0) >= (original.total_cost or 0.0) - 1e-6

    # 与 Dijkstra 对比封路后总代价仍保持一致
    dijk_rerouted = dijkstra_search(
        campus_graph,
        start_id,
        goal_id,
        mode="distance",
        blocked_edges=[blocked_edge],
    )
    assert dijk_rerouted.reachable is True
    assert math.isclose(rerouted.total_cost or 0.0, dijk_rerouted.total_cost or 0.0, abs_tol=0.15)


def test_unreachable_returns_none(campus_graph: CampusGraph) -> None:
    """测试封锁起点全部关联道路后无路径可达，返回 None 与明确不可达状态。"""
    start_id = campus_graph.get_poi_node_id("深圳大学北门")
    goal_id = campus_graph.get_poi_node_id("致信楼")

    # 封锁与起点相连的全部边
    incident_edges = [
        edge.key for _, edge in campus_graph.get_neighbors(start_id)
    ]
    assert len(incident_edges) >= 1

    res_a = astar_search(
        campus_graph,
        start_id,
        goal_id,
        mode="distance",
        blocked_edges=incident_edges,
    )
    res_d = dijkstra_search(
        campus_graph,
        start_id,
        goal_id,
        mode="distance",
        blocked_edges=incident_edges,
    )

    assert res_a.reachable is False
    assert res_a.path is None
    assert res_a.total_cost is None
    assert "不可达" in res_a.status

    assert res_d.reachable is False
    assert res_d.path is None
    assert res_d.total_cost is None


@pytest.mark.parametrize("mode", ["distance", "time"])
@pytest.mark.parametrize("accessible_only", [False, True])
def test_astar_matches_dijkstra_cost(
    campus_graph: CampusGraph,
    mode: str,
    accessible_only: bool,
) -> None:
    """测试 A* 与 Dijkstra 在最短距离/最短时间及无障碍模式下路径总代价完全一致。"""
    test_pairs = [
        ("深圳大学北门", "凯风餐厅（新西南餐厅）"),
        ("图书馆北馆", "致信楼"),
        ("元平体育馆", "文山湖餐厅"),
        ("师范学院A楼", "南校区餐厅"),
        ("红榴斋", "计算机与软件学院楼"),
        ("海边足球场", "西北门"),
    ]
    for s_name, g_name in test_pairs:
        s_id = campus_graph.get_poi_node_id(s_name)
        g_id = campus_graph.get_poi_node_id(g_name)
        res_a = astar_search(
            campus_graph, s_id, g_id, mode=mode, accessible_only=accessible_only  # type: ignore[arg-type]
        )
        res_d = dijkstra_search(
            campus_graph, s_id, g_id, mode=mode, accessible_only=accessible_only  # type: ignore[arg-type]
        )
        assert res_a.reachable is True and res_d.reachable is True
        assert math.isclose(
            res_a.total_cost or 0.0,
            res_d.total_cost or 0.0,
            abs_tol=0.15,
        ), f"{s_name}->{g_name} ({mode}, acc={accessible_only}) 代价不一致"

        if accessible_only and res_a.path:
            for u, v in zip(res_a.path[:-1], res_a.path[1:]):
                edge = campus_graph.get_edge(u, v)
                assert edge is not None and edge.accessible is True


def test_heuristics_expanded_nodes_comparison(campus_graph: CampusGraph) -> None:
    """测试不同可采纳启发式（欧氏 / 切比雪夫 / 零启发式）扩展节点数对比。"""
    long_pairs = [
        ("深圳大学北门", "凯风餐厅（新西南餐厅）"),
        ("图书馆北馆", "致信楼"),
        ("文科楼办公区", "土木工程学院"),
        ("游泳馆", "紫檀轩"),
        ("深圳大学体育馆", "留学生楼"),
    ]

    total_euclid = 0
    total_cheb = 0
    total_zero = 0
    total_dijk = 0

    for s_name, g_name in long_pairs:
        s_id = campus_graph.get_poi_node_id(s_name)
        g_id = campus_graph.get_poi_node_id(g_name)

        res_euclid = astar_search(campus_graph, s_id, g_id, mode="distance", heuristic="euclidean")
        res_cheb = astar_search(campus_graph, s_id, g_id, mode="distance", heuristic="chebyshev")
        res_zero = astar_search(campus_graph, s_id, g_id, mode="distance", heuristic="zero")
        res_dijk = dijkstra_search(campus_graph, s_id, g_id, mode="distance")

        # 所有可采纳启发式求得的最优总代价必须完全一致
        assert math.isclose(res_euclid.total_cost or 0.0, res_dijk.total_cost or 0.0, abs_tol=0.15)
        assert math.isclose(res_cheb.total_cost or 0.0, res_dijk.total_cost or 0.0, abs_tol=0.15)
        assert math.isclose(res_zero.total_cost or 0.0, res_dijk.total_cost or 0.0, abs_tol=0.15)

        # 欧氏距离紧致度 >= 切比雪夫 >= 零启发式（无启发）
        assert res_euclid.expanded_nodes <= res_dijk.expanded_nodes
        assert res_cheb.expanded_nodes <= res_dijk.expanded_nodes

        total_euclid += res_euclid.expanded_nodes
        total_cheb += res_cheb.expanded_nodes
        total_zero += res_zero.expanded_nodes
        total_dijk += res_dijk.expanded_nodes

    assert total_euclid < total_cheb < total_dijk
    assert total_zero == total_dijk
