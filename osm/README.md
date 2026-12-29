# 深圳大学粤海校区 OpenStreetMap 地图数据

从 OpenStreetMap（OSM）下载的深圳大学粤海校区及周边基础地图数据，面向“简易校园地图导航系统”的第一步：**可离线加载、可检索、可继续做路径规划底图**。

![深圳大学粤海校区地图预览](preview/szu_yuehai_map.png)

## 1. 数据来源与范围

| 项目 | 内容 |
|---|---|
| 数据源 | OpenStreetMap，经 Overpass API 下载，OSM 关系/要素 ID 均保留 |
| 数据快照（`osm_base`） | `2026-12-28T20:36:08Z`，即北京时间 **2026-12-29 04:36:08** |
| 主校区边界 | OSM `relation/13900447`，名称 `深圳大学(粤海校区)` |
| 沧海校区范围 | 同批数据中的 OSM `way/1037951940`，名称 `深圳大学（沧海校区）` |
| 下载范围 | 以主校区边界外扩 **150 m** 的矩形：南 `22.528243`、西 `113.923433`、北 `22.543542`、东 `113.939867`（WGS84） |
| 数据量 | 原始 OSM：**12,145 个节点、1,534 条路径、45 个关系** |
| 整理后 | **14 个专题图层、1,715 个 GeoJSON 要素** |
| 主校区面积 | 约 1,105,112 m²（OSM 边界多边形平面近似面积） |
| 沧海校区面积 | 约 231,046 m² |
| 坐标参考 | EPSG:4326 / WGS 84，GeoJSON 坐标顺序为 `[经度, 纬度]` |
| 许可 | © OpenStreetMap contributors，Open Database License (ODbL) 1.0 |

为什么按“主校区边界 + 150 m”下载，而不是只取边界内部？

1. 附图中包含的 **致信楼、致理楼 L1–L3、沧海校区** 等位于 `relation/13900447` 南侧相邻的沧海校区范围，只按主校区边界裁剪会漏掉它们；
2. 附图同时显示了周边道路、荔香公园、科技园等用于定位的地图环境；
3. 150 m 的缓冲区刚好让画布近似正方形，适合直接当导航底图或继续裁剪。

> OSM 中“深圳大学(粤海校区)”主边界与“深圳大学（沧海校区）”是两块独立范围。本数据包在 `campus_boundary` 图层中同时保留两者，并用 `boundary_role` 区分 `main_campus` / `subcampus`。

## 2. 文件结构

```text
.
├─ README.md
├─ data/
│  ├─ download_info.json              # 下载元数据、边界、OSM 快照时间
│  ├─ metadata.json                   # 图层清单、要素数量、面积、字段说明
│  ├─ osm/
│  │  ├─ szu_yuehai_campus.osm         # 原始 OSM XML（可直接给 osmium/QGIS/JOSM 继续处理）
│  │  └─ query.overpassql              # 本次实际使用的 Overpass 查询
│  └─ geojson/
│     ├─ szu_yuehai_all.geojson        # 所有专题图层的合并文件（推荐先看这个）
│     └─ layers/
│        ├─ campus_boundary.geojson
│        ├─ buildings.geojson
│        ├─ building_parts.geojson
│        ├─ roads.geojson
│        ├─ pedestrian_areas.geojson
│        ├─ water.geojson
│        ├─ green.geojson
│        ├─ sports.geojson
│        ├─ landuse.geojson
│        ├─ barriers.geojson
│        ├─ gates.geojson
│        ├─ transit.geojson
│        ├─ pois.geojson
│        └─ misc.geojson
├─ preview/
│  └─ szu_yuehai_map.png               # 1800 × 1802 静态预览图
└─ scripts/
   ├─ download_osm.py                  # 重新下载（仅标准库）
   ├─ build_geojson.py                 # OSM XML → 专题 GeoJSON（需要 lxml）
   ├─ render_preview.py                # 生成预览图（需要 Pillow + 中文字体）
   └─ validate_data.py                 # 引用完整性 / 几何合法性校验
```

## 3. 图层说明

所有 GeoJSON 图层都继承原始 OSM 标签（包括 `name:zh`、`building:levels` 等带冒号的键），并额外附带一组统一字段：

| 字段 | 含义 |
|---|---|
| `osm_type`, `osm_id` | 来源 OSM 元素，例如 `way/231406258` |
| `layer`, `category` | 所属专题图层与归一化类别 |
| `name`, `label` | OSM 名称；按 `name → name:zh → name:zh-Hans → name:en` 回退，用于检索/标注 |
| `in_campus`, `campus` | 代表点是否落入校园范围；`yuehai`（主校区）/ `canghai`（沧海校区）/ `null`（周边） |
| `center_lon`, `center_lat` | 近似代表点（点本身 / 线中点 / 多边形面积质心），可直接用于放置标注 |
| `length_m`, `area_m2` | 线长度 / 多边形面积（米、平方米，平面近似） |

> `in_campus` 是依据要素的**代表点**判断的近似标记，跨边界的道路、围墙等要素可能只有一部分在校园内。

| 图层文件 | 要素数 | 几何类型 | 用途 |
|---|---:|---|---|
| `campus_boundary.geojson` | 2 | Polygon | 粤海校区主边界 + 沧海校区范围 |
| `buildings.geojson` | 334 | Polygon / MultiPolygon | 建筑主体轮廓（含名称，适合做建筑检索和导航终点） |
| `building_parts.geojson` | 48 | Polygon | `building:part` 建筑细部，辅助三维/精细化展示；默认不要叠画在建筑主体上 |
| `roads.geojson` | 846 | LineString | 车行道、人行道、台阶、路径等所有 `highway=*` 线 |
| `pedestrian_areas.geojson` | 26 | Polygon | 面状步行广场（`highway=pedestrian` + `area=yes` 及对应 multipolygon） |
| `water.geojson` | 11 | Polygon | 上文山湖、下文山湖等水体与喷泉 |
| `green.geojson` | 92 | Polygon / MultiPolygon / LineString | 林地、草地、公园、绿化带 |
| `sports.geojson` | 33 | Polygon | 运动场、球场、跑道、游泳馆/池等 |
| `landuse.geojson` | 44 | Polygon | 其他土地利用面（住宅、商业、施工等） |
| `barriers.geojson` | 20 | LineString | 围墙/栅栏线 |
| `gates.geojson` | 65 | Point | 校门、出入口、门禁节点 |
| `transit.geojson` | 67 | Point | 公交站、地铁站、地铁出入口、站台 |
| `pois.geojson` | 108 | Point / Polygon | 有名称或 POI 标签的兴趣点 |
| `misc.geojson` | 19 | LineString / Polygon | 其他带标签要素（部分行政边界、崖壁、变电站、立交等），主要为完整性保留 |

## 4. 常用读取方式

### Python

```python
import json

with open("data/geojson/szu_yuehai_all.geojson", encoding="utf-8") as f:
    data = json.load(f)

buildings = [
    feature
    for feature in data["features"]
    if feature["properties"]["layer"] == "buildings"
]
print(len(buildings))
```

### Leaflet / MapLibre / OpenLayers

直接把 `data/geojson/layers/*.geojson` 或 `szu_yuehai_all.geojson` 作为 GeoJSON source/layer 加载即可；坐标系是标准 WGS84。示例中预览图的配色就是按 `layer` 分别填色。

### QGIS / ArcGIS / JOSM

- QGIS / ArcGIS：拖入 `data/geojson/szu_yuehai_all.geojson`，或按图层分别加载；
- JOSM：可直接打开 `data/osm/szu_yuehai_campus.osm` 继续编辑或检查原始标签。

## 5. 重新下载 / 重建

脚本使用 Python 3.12 编写。只有在重建 GeoJSON 和预览时才需要 `lxml`、`Pillow` 及系统中文字体（默认使用 Windows 微软雅黑）。

```powershell
python scripts/download_osm.py
python scripts/build_geojson.py
python scripts/render_preview.py
python scripts/validate_data.py
```

- `download_osm.py` 使用 Nominatim 查询 `relation/13900447`，用 Overpass API 下载；不修改原始数据；
- 已通过校验：OSM 无重复 ID、无缺失引用；GeoJSON 图层与 `metadata.json` 一致、要素 ID 唯一、坐标有限、面环闭合且外环逆时针/内环顺时针、面环未自相交。

## 6. 数据缺口与使用提醒

1. **附图中的 7 号车、9 号车、10 号车、14 号车线路不是 OSM 数据**。它们属于校园巴士/接驳车专题信息，本次下载的 OSM 底图里没有这些线路，因此预览图也没有绘制这四条线。后续做导航时，需要另找班车线路数据或按线路单独数字化成 overlay；不要把它们和 `roads` 混为一谈。
2. 截至该 OSM 快照，附图中出现的以下名称在下载范围内**没有对应的 OSM 要素/名称**：`汇萃楼`、`汇典楼`、`汇紫楼`、`沧海餐厅`。因此数据和预览图不会凭空补上这些标注。类似“元平体育场”在 OSM 中对应的名称是 `深圳大学体育馆`（运动场范围）与 `元平体育馆`（建筑）。
3. 原始 `szu_yuehai_campus.osm` 是**带周边环境的本地区域提取**，不是只有主校区边界内部的严格裁剪；通过 `campus` / `in_campus` 可以筛选校内要素。
4. 为了保证本地区域提取的完整性，下载时排除了跨区域的城市轨道交通**线路**（`railway` 值为 `subway`、`light_rail`、`rail`、`construction` 等的路径，它们会把数公里之外的轨道几何一并带入），但保留了地铁站、出入口、公交站等节点。路线（`route` / `route_master`）和行政边界（`boundary`）关系本身未包含在原始 XML 中，这些关系对应的局部路径/节点仍按空间范围保留。
5. 原始 OSM 中有一个 `building:part`（`way/1023940395`）自相交，无法作为合法多边形输出；它只在辅助图层 `building_parts` 中被跳过，并在 `data/metadata.json → conversion_summary.warnings` 中记录，原始 XML 仍完整保留该元素。
6. 面积/长度均为 WGS84 经纬度下的局部平面近似值，适合校园级导航和展示；如需测量级精度，请用投影坐标/测地线库重算。

## 7. 许可与署名

地图数据 © OpenStreetMap contributors，按 [ODbL 1.0](https://opendatacommons.org/licenses/odbl/1-0/) 提供。任何公开使用或再分发（包括本数据的衍生数据库和地图截图）都应保留相应署名，例如：

> © OpenStreetMap contributors · ODbL 1.0
