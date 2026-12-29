# SZU-Navigation · 深圳大学校园地图导航可视化系统

基于 **深圳大学（粤海校区 + 沧海校区）OpenStreetMap 真实地图数据** 构建的校园步行路径规划与算法可视化系统。使用 **Python + Streamlit + Plotly + NetworkX** 开发，核心 **A\*** 与 **Dijkstra** 算法均基于 `heapq` 优先队列自主实现。

> 🌐 **在线体验地址（直接点击访问）**：[https://szu-navigation.streamlit.app/](https://szu-navigation.streamlit.app/)
>
> 📦 **GitHub 仓库**：[https://github.com/Kelvin-VTS/SZU-Navigation](https://github.com/Kelvin-VTS/SZU-Navigation)（推送代码到 `main` 分支后，在线站点会自动重新部署）

![深圳大学粤海校区地图预览](osm/preview/szu_yuehai_map.png)

---

## 核心特性

- **真实校园步行路网**：从 OpenStreetMap 专题图层提取深圳大学粤海校区与沧海校区步行路网（经召南天桥等连通），包含 **139 个路网节点、241 条步行道路（含 24 条台阶路段）、39 个校园地标 POI**（覆盖图书馆、教学楼、食堂、宿舍、操场、校门）。
- **手写 A\* & Dijkstra 算法**：基于 `heapq` 优先队列独立实现，支持切换 **欧氏距离 / 切比雪夫距离 / 零启发式**，并实时展示搜索过程（`closed_set` / `open_set`）与扩展节点数对比。
- **双规划模式与无障碍筛选**：支持 **最短距离（米）** 与 **最短时间（秒）** 切换，支持一键开启 **仅无障碍路线（避开台阶）**。
- **动态封路重算**：支持多选任意校园道路进行封路模拟，自动规划绕行路线或在不可达时给出明确提示。

---

## 目录结构

```text
SZU-Navigation/
├── campus_nav/                  # 导航系统核心源码与 Streamlit Web 应用
│   ├── app.py                   # Streamlit 主入口
│   ├── astar.py                 # 手写 A* 算法与启发式函数
│   ├── dijkstra.py              # 手写 Dijkstra 算法（对比基线）
│   ├── graph.py                 # 路网图建模与封路/无障碍过滤
│   ├── visualizer.py            # Plotly 交互式地图与对比图渲染
│   ├── data/                    # 路网 JSON 与轻量化底图轮廓
│   ├── scripts/                 # 从 osm/ 构建路网数据的离线脚本
│   ├── tests/                   # pytest 单元测试
│   ├── README.md                # 详细算法与模块说明
│   └── PROJECT_NOTES.md         # 设计笔记与对比实验结果
├── osm/                         # 深圳大学粤海/沧海校区原始 OSM 数据与 GeoJSON 图层
│   ├── data/                    # .osm 原始数据与 14 个专题 GeoJSON 图层
│   ├── preview/                 # 校区地图预览图
│   ├── scripts/                 # 数据下载、转换、校验与渲染脚本
│   └── README.md                # OSM 数据详细文档
├── requirements.txt             # Python 依赖（供云端部署与本地安装使用）
├── start_app.bat                # Windows 快捷入口（双击直接打开在线展示网址）
└── .streamlit/config.toml       # Streamlit 配置
```

---

## 本地运行与二次开发

### 1. 安装依赖

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 2. 本地启动 Web 应用

在仓库根目录直接运行（与云端部署入口一致）：

```powershell
streamlit run campus_nav/app.py
```

### 3. 运行单元测试

```powershell
pytest campus_nav/tests -v
```

### 4. 详细文档

- 导航系统与算法详解：[campus_nav/README.md](campus_nav/README.md) · [campus_nav/PROJECT_NOTES.md](campus_nav/PROJECT_NOTES.md)
- OSM 数据与图层说明：[osm/README.md](osm/README.md)

---

## 数据许可

校园地理数据来源：© OpenStreetMap contributors，遵循 Open Database License (ODbL) 1.0。
