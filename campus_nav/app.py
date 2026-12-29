"""基于 A* 算法的校园地图导航可视化系统 —— Streamlit 主页面。

启动方式（在 campus_nav 目录下运行）：
    streamlit run app.py
"""

from __future__ import annotations

import math
from pathlib import Path

import pandas as pd
import streamlit as st

from astar import HeuristicName, SearchMode, SearchResult, astar_search
from dijkstra import dijkstra_search
from graph import CampusGraph, EdgeKey, load_backdrop
from visualizer import build_campus_map_figure, build_comparison_bar_figure

BASE_DIR = Path(__file__).resolve().parent
DATA_PATH = BASE_DIR / "data" / "campus.json"
BACKDROP_PATH = BASE_DIR / "data" / "campus_backdrop.json"


@st.cache_resource
def get_campus_data() -> tuple[CampusGraph, dict | None]:
    """缓存加载校园路网图与轻量化底图轮廓。"""
    graph = CampusGraph.from_json(DATA_PATH)
    backdrop = load_backdrop(BACKDROP_PATH)
    return graph, backdrop


def format_duration(seconds: float) -> str:
    """将秒数格式化为更易读的中文时长文案。"""
    total_sec = int(round(seconds))
    mins, secs = divmod(total_sec, 60)
    if mins == 0:
        return f"{secs} 秒"
    return f"{mins} 分 {secs:02d} 秒（约 {seconds:.0f} 秒）"


def main() -> None:
    """渲染 Streamlit 交互主页面。"""
    st.set_page_config(
        page_title="基于 A* 算法的校园地图导航可视化系统",
        page_icon="🗺️",
        layout="wide",
    )

    graph, backdrop = get_campus_data()
    pois = graph.list_pois()
    poi_display_to_name: dict[str, str] = {
        f"[{p.category}] {p.name}": p.name for p in pois
    }
    poi_options = list(poi_display_to_name.keys())

    # 默认推荐一对跨校区/跨区域典型路线（A* 与 Dijkstra 对比明显）
    default_start_idx = next(
        (i for i, k in enumerate(poi_options) if "图书馆北馆" in k), 0
    )
    default_goal_idx = next(
        (i for i, k in enumerate(poi_options) if "致信楼" in k), min(1, len(poi_options) - 1)
    )

    # 边选项映射（用于封路多选）
    all_edges = graph.list_edges()
    edge_label_to_key: dict[str, EdgeKey] = {
        graph.format_edge_label(edge): edge.key for edge in all_edges
    }
    edge_options = list(edge_label_to_key.keys())

    st.title("🗺️ 基于 A* 算法的校园地图导航可视化系统")
    st.caption(
        f"数据来源：{graph.meta.get('campus_name', '校园路网')} · "
        f"{len(graph.nodes)} 个路网节点 · {len(graph.edges)} 条步行道路 · {len(graph.pois)} 个建筑/地标 POI · "
        f"© OpenStreetMap contributors (ODbL 1.0)"
    )

    # ===== 侧边栏：导航参数配置 =====
    with st.sidebar:
        st.header("导航参数设置")
        start_display = st.selectbox("起点建筑 / POI", poi_options, index=default_start_idx)
        goal_display = st.selectbox("终点建筑 / POI", poi_options, index=default_goal_idx)

        mode_label = st.radio(
            "路径规划模式",
            options=["最短距离（米）", "最短时间（秒）"],
            index=0,
            horizontal=True,
        )
        mode: SearchMode = "distance" if "距离" in mode_label else "time"

        heuristic_label = st.selectbox(
            "A* 启发式函数",
            options=[
                "欧氏距离（推荐，紧致可采纳）",
                "切比雪夫距离（弱启发式对比）",
                "零启发式 h=0（退化为 Dijkstra）",
            ],
            index=0,
        )
        if "欧氏" in heuristic_label:
            heuristic: HeuristicName = "euclidean"
        elif "切比雪夫" in heuristic_label:
            heuristic = "chebyshev"
        else:
            heuristic = "zero"

        accessible_only = st.checkbox(
            "仅无障碍路线（避开台阶路段）",
            value=False,
            help="勾选后将自动过滤 OSM 中标注为台阶（accessible=false）的道路",
        )

        selected_blocked_labels = st.multiselect(
            "封路条件（可选择一条或多条道路）",
            options=edge_options,
            default=[],
            placeholder="搜索路名、建筑名或节点编号以封路...",
        )
        blocked_edges: list[EdgeKey] = [
            edge_label_to_key[lbl] for lbl in selected_blocked_labels
        ]

        st.divider()
        st.subheader("地图显示选项")
        show_search_process = st.checkbox("展示搜索过程（closed / open 集）", value=True)
        show_backdrop = st.checkbox("显示校园建筑与湖泊底图轮廓", value=True)
        show_poi_labels = st.checkbox("显示全部 POI 文字标签", value=True)

        plan_clicked = st.button("🚀 规划路径", type="primary", width="stretch")

    # 持久化最近一次规划参数，避免切换显示选项时结果丢失
    if "has_planned" not in st.session_state:
        st.session_state.has_planned = False

    if plan_clicked:
        st.session_state.has_planned = True
        st.session_state.plan_params = {
            "start_name": poi_display_to_name[start_display],
            "goal_name": poi_display_to_name[goal_display],
            "mode": mode,
            "heuristic": heuristic,
            "accessible_only": accessible_only,
            "blocked_edges": blocked_edges,
        }

    # 未点击规划前：展示校园全貌路网并提示操作
    if not st.session_state.has_planned:
        st.info("请在左侧选择起点建筑、终点建筑、模式与封路条件，然后点击 **「规划路径」** 查看最优路线与 A* / Dijkstra 性能对比。")
        preview_fig = build_campus_map_figure(
            graph=graph,
            search_result=None,
            start_id=graph.get_poi_node_id(poi_display_to_name[start_display]),
            goal_id=graph.get_poi_node_id(poi_display_to_name[goal_display]),
            blocked_edges=blocked_edges,
            backdrop=backdrop,
            show_backdrop=show_backdrop,
            show_search_process=False,
            show_poi_labels=show_poi_labels,
        )
        st.plotly_chart(preview_fig, width="stretch")
        return

    # 执行规划与对比计算
    params = st.session_state.plan_params
    start_name: str = params["start_name"]
    goal_name: str = params["goal_name"]
    active_mode: SearchMode = params["mode"]
    active_heuristic: HeuristicName = params["heuristic"]
    active_accessible: bool = params["accessible_only"]
    active_blocked: list[EdgeKey] = params["blocked_edges"]

    start_id = graph.get_poi_node_id(start_name)
    goal_id = graph.get_poi_node_id(goal_name)

    # 运行用户选定的 A*、欧氏 A*、切比雪夫 A* 与 Dijkstra 以便全面对比
    astar_res: SearchResult = astar_search(
        graph,
        start_id,
        goal_id,
        mode=active_mode,
        blocked_edges=active_blocked,
        accessible_only=active_accessible,
        heuristic=active_heuristic,
    )
    astar_euclid_res = (
        astar_res
        if active_heuristic == "euclidean"
        else astar_search(
            graph,
            start_id,
            goal_id,
            mode=active_mode,
            blocked_edges=active_blocked,
            accessible_only=active_accessible,
            heuristic="euclidean",
        )
    )
    astar_cheb_res = (
        astar_res
        if active_heuristic == "chebyshev"
        else astar_search(
            graph,
            start_id,
            goal_id,
            mode=active_mode,
            blocked_edges=active_blocked,
            accessible_only=active_accessible,
            heuristic="chebyshev",
        )
    )
    dijkstra_res: SearchResult = dijkstra_search(
        graph,
        start_id,
        goal_id,
        mode=active_mode,
        blocked_edges=active_blocked,
        accessible_only=active_accessible,
    )

    # 顶栏状态与指标卡片
    if not astar_res.reachable or astar_res.path is None:
        st.error(
            f"❌ 当前条件下不可达（{start_name} → {goal_name}）。"
            f"状态：{astar_res.status}。请尝试取消部分封路或关闭“仅无障碍路线”限制。"
        )
        m1, m2, m3 = st.columns(3)
        m1.metric("可达状态", "不可达")
        m2.metric("A* 扩展节点数", f"{astar_res.expanded_nodes} 个")
        m3.metric("Dijkstra 扩展节点数", f"{dijkstra_res.expanded_nodes} 个")
    else:
        reduction_pct = (
            (1.0 - astar_res.expanded_nodes / dijkstra_res.expanded_nodes) * 100.0
            if dijkstra_res.expanded_nodes > 0
            else 0.0
        )
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("总步行距离", f"{astar_res.total_distance:.1f} 米")
        c2.metric("预计步行时间", format_duration(astar_res.total_time or 0.0))
        c3.metric("A* 扩展节点数", f"{astar_res.expanded_nodes} 个")
        c4.metric(
            "Dijkstra 扩展节点数",
            f"{dijkstra_res.expanded_nodes} 个",
            delta=f"A* 少扩展 {reduction_pct:.1f}%",
            delta_color="normal",
        )

        # 额外提示：若距离模式与时间模式最优路线不同，主动提醒用户可切换体验
        other_mode: SearchMode = "time" if active_mode == "distance" else "distance"
        other_res = astar_search(
            graph,
            start_id,
            goal_id,
            mode=other_mode,
            blocked_edges=active_blocked,
            accessible_only=active_accessible,
            heuristic="euclidean",
        )
        if other_res.reachable and other_res.path != astar_euclid_res.path:
            other_mode_cn = "最短时间" if other_mode == "time" else "最短距离"
            st.success(
                f"💡 提示：该起终点在「{other_mode_cn}」模式下会给出不同路线"
                f"（距离 {other_res.total_distance:.1f} 米 / 耗时 {other_res.total_time:.0f} 秒），"
                f"可在左侧切换模式对比！"
            )

    # 主路网可视化地图
    map_fig = build_campus_map_figure(
        graph=graph,
        search_result=astar_res,
        start_id=start_id,
        goal_id=goal_id,
        blocked_edges=active_blocked,
        backdrop=backdrop,
        show_backdrop=show_backdrop,
        show_search_process=show_search_process,
        show_poi_labels=show_poi_labels,
    )
    st.plotly_chart(map_fig, width="stretch")

    # 途径建筑/节点序列展示
    if astar_res.reachable and astar_res.path:
        st.subheader("📍 经过的节点与建筑序列")
        node_labels = [
            f"{graph.nodes[nid].name}（{nid}）" for nid in astar_res.path
        ]
        st.markdown(" ➡️ ".join(node_labels))

        if len(astar_res.path) >= 2:
            with st.expander("查看分段步行详情", expanded=False):
                seg_rows = []
                for step_idx, (u, v) in enumerate(zip(astar_res.path[:-1], astar_res.path[1:]), start=1):
                    edge = graph.get_edge(u, v)
                    assert edge is not None
                    seg_rows.append(
                        {
                            "序号": step_idx,
                            "起点节点": f"{graph.nodes[u].name} ({u})",
                            "终点节点": f"{graph.nodes[v].name} ({v})",
                            "道路名称": edge.road_name or "校内步道",
                            "路段距离(米)": edge.distance,
                            "预计耗时(秒)": edge.time,
                            "无障碍通行": "是" if edge.accessible else "否（含台阶）",
                        }
                    )
                st.dataframe(pd.DataFrame(seg_rows), width="stretch", hide_index=True)

    # ===== A* 与 Dijkstra 对比分析区 =====
    st.divider()
    st.subheader("📊 A* 与 Dijkstra 搜索效率对比")

    cost_unit = "米" if active_mode == "distance" else "秒"
    cost_match = (
        astar_euclid_res.reachable == dijkstra_res.reachable
        and (
            not astar_euclid_res.reachable
            or math.isclose(
                astar_euclid_res.total_cost or 0.0,
                dijkstra_res.total_cost or 0.0,
                abs_tol=0.15,
            )
        )
    )

    compare_items = [
        ("A*（欧氏启发式）", astar_euclid_res),
        ("A*（切比雪夫启发式）", astar_cheb_res),
        ("Dijkstra（无启发式）", dijkstra_res),
    ]
    rows = []
    base_exp = dijkstra_res.expanded_nodes
    for label, res in compare_items:
        saved = (
            f"{(1.0 - res.expanded_nodes / base_exp) * 100.0:.1f}%"
            if base_exp > 0
            else "0.0%"
        )
        rows.append(
            {
                "算法 / 策略": label,
                "可达状态": "可达" if res.reachable else "不可达",
                f"最优总代价({cost_unit})": f"{res.total_cost:.1f}" if res.total_cost is not None else "—",
                "总距离(米)": f"{res.total_distance:.1f}" if res.total_distance is not None else "—",
                "预计时间(秒)": f"{res.total_time:.1f}" if res.total_time is not None else "—",
                "扩展节点数": res.expanded_nodes,
                "较 Dijkstra 削减": saved,
            }
        )

    left_col, right_col = st.columns([1.25, 1.0])
    with left_col:
        st.dataframe(pd.DataFrame(rows), width="stretch", hide_index=True)
        if cost_match:
            st.caption("✅ 校验通过：A*（可采纳启发式）与 Dijkstra 求得的路径总代价完全一致。")
        else:
            st.warning("⚠️ 检测到 A* 与 Dijkstra 代价存在差异，请检查启发式可采纳性。")
    with right_col:
        bar_fig = build_comparison_bar_figure(compare_items)
        st.plotly_chart(bar_fig, width="stretch")


if __name__ == "__main__":
    main()
