"""校园路网与路径规划结果可视化模块（基于 Plotly）。

负责将校园路网、OSM 轻量化底图轮廓、封路路段、POI 标注、
搜索过程（closed_set / open_set）以及最终高亮路径绘制为可交互 Plotly 图表，
同时提供 A* 与 Dijkstra 扩展节点数对比柱状图。
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

import plotly.graph_objects as go

from astar import SearchResult
from graph import CampusGraph, EdgeKey, normalize_edge_key

CATEGORY_COLORS: dict[str, str] = {
    "图书馆": "#2563eb",
    "教学楼": "#4f46e5",
    "食堂": "#ea580c",
    "宿舍": "#7c3aed",
    "操场": "#059669",
    "校门": "#be123c",
    "其他": "#334155",
}


def _oriented_edge_coords(
    graph: CampusGraph,
    u: str,
    v: str,
) -> list[tuple[float, float]]:
    """返回从节点 u 指向节点 v 方向的边折线坐标列表。"""
    edge = graph.get_edge(u, v)
    if edge is None:
        return [graph.get_coords(u), graph.get_coords(v)]
    coords = list(edge.coords)
    if not coords:
        return [graph.get_coords(u), graph.get_coords(v)]
    ux, uy = graph.get_coords(u)
    start_d = (coords[0][0] - ux) ** 2 + (coords[0][1] - uy) ** 2
    end_d = (coords[-1][0] - ux) ** 2 + (coords[-1][1] - uy) ** 2
    if end_d < start_d:
        coords.reverse()
    return coords


def _add_polygon_layer(
    fig: go.Figure,
    polygons: Sequence[dict[str, Any]],
    fill_color: str,
    line_color: str,
    line_width: float = 0.8,
    line_dash: str = "solid",
    name: str = "底图",
    offset_x: float = 0.0,
    offset_y: float = 0.0,
) -> None:
    """将一组多边形合并为少量 Plotly Scatter trace 以保持流畅交互。"""
    if not polygons:
        return
    xs: list[float | None] = []
    ys: list[float | None] = []
    for item in polygons:
        ring = item.get("ring") or []
        if len(ring) < 3:
            continue
        for pt in ring:
            xs.append(pt[0] + offset_x)
            ys.append(pt[1] + offset_y)
        xs.append(ring[0][0] + offset_x)
        ys.append(ring[0][1] + offset_y)
        xs.append(None)
        ys.append(None)

    if not xs:
        return
    fig.add_trace(
        go.Scatter(
            x=xs,
            y=ys,
            mode="lines",
            fill="toself",
            fillcolor=fill_color,
            line=dict(color=line_color, width=line_width, dash=line_dash),
            hoverinfo="skip",
            name=name,
            showlegend=False,
        )
    )


def build_campus_map_figure(
    graph: CampusGraph,
    search_result: SearchResult | None = None,
    start_id: str | None = None,
    goal_id: str | None = None,
    blocked_edges: Iterable[EdgeKey] | None = None,
    backdrop: dict[str, Any] | None = None,
    show_backdrop: bool = True,
    show_search_process: bool = False,
    show_poi_labels: bool = True,
) -> go.Figure:
    """绘制校园路网、POI、封路状态、搜索过程与高亮规划路径。

    Args:
        graph: 校园路网 CampusGraph 对象。
        search_result: A* 或 Dijkstra 搜索结果对象（可为 None，仅展示全校路网）。
        start_id: 起点节点 ID（绿色高亮）。
        goal_id: 终点节点 ID（红色高亮）。
        blocked_edges: 当前封锁的无向边集合。
        backdrop: 可选 OSM 轻量化底图轮廓数据。
        show_backdrop: 是否绘制校区边界、建筑与湖泊底图轮廓。
        show_search_process: 是否标记 closed_set（已扩展）与 open_set（待探索）节点。
        show_poi_labels: 是否在地图上直接展示 POI 中文文字标签。

    Returns:
        配置完成的 Plotly Figure 对象。
    """
    fig = go.Figure()
    blocked_set = (
        {normalize_edge_key(u, v) for u, v in blocked_edges}
        if blocked_edges
        else set()
    )

    # 1. 可选 OSM 轻量化底图轮廓（校区边界、运动场、湖泊水体、建筑阴影与建筑轮廓）
    if show_backdrop and backdrop:
        _add_polygon_layer(
            fig,
            backdrop.get("boundaries", []),
            fill_color="rgba(255, 255, 255, 0.94)",
            line_color="rgba(100, 116, 139, 0.9)",
            line_width=1.6,
            line_dash="dot",
            name="校区边界",
        )
        _add_polygon_layer(
            fig,
            backdrop.get("sports", []),
            fill_color="rgba(134, 239, 172, 0.58)",
            line_color="rgba(34, 197, 94, 0.85)",
            line_width=1.0,
            name="运动场",
        )
        _add_polygon_layer(
            fig,
            backdrop.get("water", []),
            fill_color="rgba(125, 211, 252, 0.80)",
            line_color="rgba(2, 132, 199, 0.85)",
            line_width=1.1,
            name="湖泊水体",
        )
        # 建筑轻投影层，增强立体感与辨识度
        _add_polygon_layer(
            fig,
            backdrop.get("buildings", []),
            fill_color="rgba(71, 85, 105, 0.22)",
            line_color="rgba(71, 85, 105, 0.0)",
            line_width=0.0,
            name="建筑阴影",
            offset_x=4.0,
            offset_y=-4.0,
        )
        _add_polygon_layer(
            fig,
            backdrop.get("buildings", []),
            fill_color="rgba(214, 206, 194, 0.92)",
            line_color="rgba(120, 113, 108, 0.95)",
            line_width=1.15,
            name="建筑轮廓",
        )

    # 2. 绘制全部校园道路（常规道路：灰色线；台阶道路：橙灰点线；封路路段：橙红虚线）
    normal_x: list[float | None] = []
    normal_y: list[float | None] = []
    stairs_x: list[float | None] = []
    stairs_y: list[float | None] = []
    blocked_x: list[float | None] = []
    blocked_y: list[float | None] = []
    blocked_mid_x: list[float] = []
    blocked_mid_y: list[float] = []
    blocked_hover: list[str] = []

    for edge in graph.list_edges():
        pts = list(edge.coords) if edge.coords else [
            graph.get_coords(edge.source),
            graph.get_coords(edge.target),
        ]
        if edge.key in blocked_set:
            for px, py in pts:
                blocked_x.append(px)
                blocked_y.append(py)
            blocked_x.append(None)
            blocked_y.append(None)
            mid = pts[len(pts) // 2]
            blocked_mid_x.append(mid[0])
            blocked_mid_y.append(mid[1])
            blocked_hover.append(f"已封路：{graph.format_edge_label(edge)}")
        elif not edge.accessible:
            for px, py in pts:
                stairs_x.append(px)
                stairs_y.append(py)
            stairs_x.append(None)
            stairs_y.append(None)
        else:
            for px, py in pts:
                normal_x.append(px)
                normal_y.append(py)
            normal_x.append(None)
            normal_y.append(None)

    # 浅白路缘底层 + 清晰石板灰中线，使路网在建筑间更锐利
    fig.add_trace(
        go.Scatter(
            x=normal_x,
            y=normal_y,
            mode="lines",
            line=dict(color="rgba(255, 255, 255, 0.78)", width=3.4),
            hoverinfo="skip",
            showlegend=False,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=normal_x,
            y=normal_y,
            mode="lines",
            line=dict(color="#64748b", width=2.0),
            hoverinfo="skip",
            name="校园步行道路",
        )
    )

    if stairs_x:
        fig.add_trace(
            go.Scatter(
                x=stairs_x,
                y=stairs_y,
                mode="lines",
                line=dict(color="#d97706", width=2.0, dash="dot"),
                hoverinfo="skip",
                name="台阶路段（非无障碍）",
            )
        )

    if blocked_x:
        fig.add_trace(
            go.Scatter(
                x=blocked_x,
                y=blocked_y,
                mode="lines",
                line=dict(color="#f97316", width=3.4, dash="dash"),
                hoverinfo="skip",
                name="封锁道路",
            )
        )
        fig.add_trace(
            go.Scatter(
                x=blocked_mid_x,
                y=blocked_mid_y,
                mode="markers",
                marker=dict(symbol="x", size=10, color="#ea580c", line=dict(width=1.5, color="#ffffff")),
                text=blocked_hover,
                hovertemplate="%{text}<extra></extra>",
                name="封路标记",
                showlegend=False,
            )
        )

    # 3. 绘制普通路网节点（小点）
    poi_node_ids = set(graph.node_to_pois.keys())
    junction_nodes = [n for n in graph.nodes.values() if n.id not in poi_node_ids]
    fig.add_trace(
        go.Scatter(
            x=[n.x for n in junction_nodes],
            y=[n.y for n in junction_nodes],
            mode="markers",
            marker=dict(size=4.5, color="#475569", opacity=0.72),
            text=[f"{n.name} ({n.id})<br>坐标: ({n.x:.1f}m, {n.y:.1f}m)" for n in junction_nodes],
            hovertemplate="%{text}<extra></extra>",
            name="路网路口节点",
        )
    )

    # 4. 可选：展示搜索过程中的已访问节点（closed_set）和待探索节点（open_set）
    if show_search_process and search_result is not None:
        closed_ids = sorted(search_result.closed_set_nodes)
        open_ids = sorted(search_result.open_set_nodes - search_result.closed_set_nodes)
        if closed_ids:
            fig.add_trace(
                go.Scatter(
                    x=[graph.nodes[nid].x for nid in closed_ids],
                    y=[graph.nodes[nid].y for nid in closed_ids],
                    mode="markers",
                    marker=dict(
                        size=9,
                        color="rgba(59, 130, 246, 0.55)",
                        line=dict(color="#2563eb", width=1.2),
                    ),
                    text=[f"已扩展节点：{graph.nodes[nid].name} ({nid})" for nid in closed_ids],
                    hovertemplate="%{text}<extra></extra>",
                    name=f"已访问节点 closed_set ({len(closed_ids)})",
                )
            )
        if open_ids:
            fig.add_trace(
                go.Scatter(
                    x=[graph.nodes[nid].x for nid in open_ids],
                    y=[graph.nodes[nid].y for nid in open_ids],
                    mode="markers",
                    marker=dict(
                        size=9,
                        color="rgba(245, 158, 11, 0.72)",
                        line=dict(color="#b45309", width=1.2),
                    ),
                    text=[f"开放集节点：{graph.nodes[nid].name} ({nid})" for nid in open_ids],
                    hovertemplate="%{text}<extra></extra>",
                    name=f"待探索节点 open_set ({len(open_ids)})",
                )
            )

    # 5. 绘制最终高亮路径（红色粗线）
    if search_result is not None and search_result.reachable and search_result.path:
        path = search_result.path
        if len(path) >= 2:
            path_x: list[float] = []
            path_y: list[float] = []
            for idx, (u, v) in enumerate(zip(path[:-1], path[1:])):
                seg_pts = _oriented_edge_coords(graph, u, v)
                if idx > 0 and seg_pts:
                    seg_pts = seg_pts[1:]
                for px, py in seg_pts:
                    path_x.append(px)
                    path_y.append(py)

            # 白色描边底层，让红线在密集底图上更加醒目
            fig.add_trace(
                go.Scatter(
                    x=path_x,
                    y=path_y,
                    mode="lines",
                    line=dict(color="rgba(255,255,255,0.92)", width=8.0),
                    hoverinfo="skip",
                    showlegend=False,
                )
            )
            fig.add_trace(
                go.Scatter(
                    x=path_x,
                    y=path_y,
                    mode="lines",
                    line=dict(color="#dc2626", width=4.8),
                    hovertemplate=(
                        f"规划路径（{search_result.algorithm}）<br>"
                        f"总距离: {search_result.total_distance:.1f} 米<br>"
                        f"预计时间: {search_result.total_time:.0f} 秒<extra></extra>"
                    ),
                    name="规划最优路径",
                )
            )

            # 途径节点小圆点
            inner_nodes = path[1:-1]
            if inner_nodes:
                fig.add_trace(
                    go.Scatter(
                        x=[graph.nodes[nid].x for nid in inner_nodes],
                        y=[graph.nodes[nid].y for nid in inner_nodes],
                        mode="markers",
                        marker=dict(size=6.5, color="#ffffff", line=dict(color="#dc2626", width=2)),
                        text=[f"途径：{graph.nodes[nid].name} ({nid})" for nid in inner_nodes],
                        hovertemplate="%{text}<extra></extra>",
                        name="途径节点",
                        showlegend=False,
                    )
                )

    # 6. 绘制全部 POI 点与标签
    pois = graph.list_pois()
    poi_x = [graph.nodes[p.node_id].x for p in pois]
    poi_y = [graph.nodes[p.node_id].y for p in pois]
    poi_colors = [CATEGORY_COLORS.get(p.category, "#334155") for p in pois]
    poi_hover = [
        f"<b>{p.name}</b><br>类别：{p.category}<br>节点：{p.node_id}<br>"
        f"坐标：({graph.nodes[p.node_id].x:.1f}m, {graph.nodes[p.node_id].y:.1f}m)"
        for p in pois
    ]
    fig.add_trace(
        go.Scatter(
            x=poi_x,
            y=poi_y,
            mode="markers+text" if show_poi_labels else "markers",
            marker=dict(size=8, color=poi_colors, line=dict(color="#ffffff", width=1.4)),
            text=[p.name for p in pois] if show_poi_labels else None,
            textposition="top center",
            textfont=dict(size=10.5, color="#0f172a"),
            hovertext=poi_hover,
            hovertemplate="%{hovertext}<extra></extra>",
            name="校园建筑 / POI",
        )
    )

    # 7. 标记起点（绿色）与终点（红色）
    if start_id and graph.has_node(start_id):
        s_node = graph.get_node(start_id)
        fig.add_trace(
            go.Scatter(
                x=[s_node.x],
                y=[s_node.y],
                mode="markers+text",
                marker=dict(size=15, color="#16a34a", symbol="circle", line=dict(color="#ffffff", width=2.5)),
                text=[f"起点：{s_node.name}"],
                textposition="bottom center",
                textfont=dict(size=12, color="#15803d"),
                hovertemplate=f"<b>起点：{s_node.name}</b> ({s_node.id})<extra></extra>",
                name="起点",
            )
        )

    if goal_id and graph.has_node(goal_id):
        g_node = graph.get_node(goal_id)
        fig.add_trace(
            go.Scatter(
                x=[g_node.x],
                y=[g_node.y],
                mode="markers+text",
                marker=dict(size=15, color="#dc2626", symbol="diamond", line=dict(color="#ffffff", width=2.5)),
                text=[f"终点：{g_node.name}"],
                textposition="top center",
                textfont=dict(size=12, color="#b91c1c"),
                hovertemplate=f"<b>终点：{g_node.name}</b> ({g_node.id})<extra></extra>",
                name="终点",
            )
        )

    campus_title = graph.meta.get("campus_name", "校园地图导航路网")
    fig.update_layout(
        title=dict(text=f"{campus_title}", x=0.01, font=dict(size=16, color="#0f172a")),
        dragmode="pan",
        uirevision="campus_map",
        xaxis=dict(
            title="东西向相对坐标（米）",
            showgrid=True,
            gridcolor="rgba(148, 163, 184, 0.28)",
            zeroline=False,
        ),
        yaxis=dict(
            title="南北向相对坐标（米）",
            showgrid=True,
            gridcolor="rgba(148, 163, 184, 0.28)",
            zeroline=False,
            scaleanchor="x",
            scaleratio=1,
        ),
        plot_bgcolor="#eef2f6",
        paper_bgcolor="#ffffff",
        height=680,
        margin=dict(l=48, r=18, t=54, b=46),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.01,
            xanchor="right",
            x=1.0,
            bgcolor="rgba(255, 255, 255, 0.9)",
            bordercolor="rgba(203, 213, 225, 0.75)",
            borderwidth=1,
            font=dict(size=11, color="#1e293b"),
        ),
        hovermode="closest",
    )
    return fig


def build_comparison_bar_figure(
    results: Sequence[tuple[str, SearchResult]],
) -> go.Figure:
    """绘制不同算法/启发式的扩展节点数对比柱状图。"""
    labels = [label for label, _ in results]
    expanded = [res.expanded_nodes for _, res in results]
    colors = ["#2563eb", "#0ea5e9", "#64748b", "#94a3b8"][: len(labels)]

    fig = go.Figure(
        data=[
            go.Bar(
                x=labels,
                y=expanded,
                text=[f"{v} 节点" for v in expanded],
                textposition="outside",
                marker_color=colors,
                width=0.48,
            )
        ]
    )
    max_y = max(expanded, default=1)
    fig.update_layout(
        title=dict(text="算法扩展节点数对比（越少搜索越高效）", font=dict(size=14)),
        yaxis=dict(title="扩展节点数", range=[0, max_y * 1.25 + 2]),
        xaxis=dict(title="搜索算法 / 启发式策略"),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        height=310,
        margin=dict(l=40, r=20, t=45, b=40),
    )
    return fig
