# arcpy 制图分析代码模板（ArcPy Analysis Snippets）

## 目录

- [通用约定（所有模板共用）](#通用约定所有模板共用)
- [T-IDW：IDW 反距离加权插值（S6 / 图型 3.1）](#t-idwidw-反距离加权插值s6--图型-31)
- [T-KRIGING：克里金插值（S6 / 图型 3.3）](#t-kriging克里金插值s6--图型-33)
- [T-KDE：核密度热力图（S5 / 图型 2.1）](#t-kde核密度热力图s5--图型-21)
- [T-HEXBIN：六边形聚合（S5 / 图型 2.2）](#t-hexbin六边形聚合s5--图型-22)
- [T-HOTSPOT：热点分析 Getis-Ord Gi*（S5 / 图型 2.3）](#t-hotspot热点分析-getis-ord-gis5--图型-23)
- [T-HILLSHADE：山体阴影（S7 / 图型 4.2）](#t-hillshade山体阴影s7--图型-42)
- [T-SLOPE：坡度 / 坡向（S7 / 图型 4.2）](#t-slope坡度--坡向s7--图型-42)
- [T-CONTOUR：等值线（S6 / 图型 3.4）](#t-contour等值线s6--图型-34)
- [T-THIESSEN：泰森多边形 / Voronoi（S8 / 图型 5.2）](#t-thiessen泰森多边形--voronois8--图型-52)
- [T-ODLINE：OD 流线 / 起讫连线（S9 / 图型 6.1）](#t-odlineod-流线--起讫连线s9--图型-61)
- [T-CLIP-RASTER：栅格裁剪到研究区（通用后处理）](#t-clip-raster栅格裁剪到研究区通用后处理)
- [组合范例：完整 KDE 制图流程（数据 → 密度 → 配色 → 布局 → 导出）](#组合范例完整-kde-制图流程数据--密度--配色--布局--导出)
- [工具签名速查（实测 Pro 3.4 / arcpy 3.4.3）](#工具签名速查实测-pro-34--arcpy-343)

制图中"生成新栅格/新图层"的分析步骤用 ArcPy 执行本文件中的模板。
**符号化（给已有图层上色）优先用结构化工具或原生符号接口**，
**生成新数据（插值/密度/热点/地形）用本文件的 ArcPy 模板**。

> 所有模板已按 Pro 3.4 (arcpy 3.4.3) 实测的工具签名校准。参数名以 `_sa` 后缀的内部签名为准。

## 通用约定（所有模板共用）

### 1. ArcPy 通用前置（引用目标地图与默认 GDB）

下文所有模板均假定已按以下前置在工程副本中取得唯一目标地图 `m` 与工作库 `default_gdb`（不再于每个模板重复写出）：

```python
import arcpy
aprx = arcgis_project  # 独立脚本中改用 arcpy.mp.ArcGISProject(r"<工程副本绝对路径.aprx>")
maps = [item for item in aprx.listMaps() if item.name == "主图"]
if len(maps) != 1:
    raise ValueError("目标地图必须唯一")
m = maps[0]
default_gdb = aprx.defaultGeodatabase
# 引用图层示例: lyr = m.listLayers("图层名")[0]
```

### 2. Spatial Analyst 扩展检出

凡用 `arcpy.sa.*` 的模板，开头必须检出 Spatial Analyst 扩展（否则报 `ERROR 000824`）：

```python
arcpy.CheckOutExtension("Spatial")
from arcpy import sa
```

### 3. 输出路径

- **栅格**：输出到 Default GDB 或文件夹（用 `.tif` 扩展名明确格式）
- **矢量**：输出到 Default GDB（`.gdb\要素类`）或文件夹（`.shp`，但不推荐，字段名截断）
- 结果会自动加回当前地图，可直接用图层名引用

```python
default_gdb = aprx.defaultGeodatabase  # 当前工程的默认 GDB
out_raster = default_gdb + r"\idw_result"
```

### 4. 环境设置（像元大小 / 范围 / 掩膜）

```python
arcpy.env.cellSize = "30"          # 示例占位值：按输入数据分辨率与研究区尺度设定（地图单位）
arcpy.env.mask = "研究区边界图层名"  # 裁剪到边界（栅格分析）
arcpy.env.extent = "MINOF"          # 最小公共范围
arcpy.env.overwriteOutput = True
```

---

## T-IDW：IDW 反距离加权插值（S6 / 图型 3.1）

由点 `value` 字段生成连续栅格面。

```python
import arcpy
arcpy.CheckOutExtension("Spatial")
from arcpy import sa

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

# 参数（以下均为示例占位值，须按实际数据尺度修改）
in_points = "监测点"        # 当前地图中的点图层名
z_field = "value"           # 插值字段（数值）
power = 2                   # 幂指数，默认 2，越高远点影响越小（常用 0.5-3）
cell_size = "30"            # 示例占位值：按采样密度与研究区尺度设定（地图单位）

out_raster = sa.Idw(
    in_point_features=in_points,
    z_field=z_field,
    cell_size=cell_size,
    power=power
)
out_path = aprx.defaultGeodatabase + r"\idw_surface"
out_raster.save(out_path)
print("[OK] IDW 插值完成: " + out_path)
print("保存后图层名: idw_surface")
```

**参数说明**（实测签名 `Idw_sa(in_point_features, z_field, {cell_size}, {power=2}, {search_radius}, {in_barrier_polyline_features})`）：
- `power`：距离幂，默认 2。0.5–3 合理，越高邻近点权重越大。
- `search_radius`：可选 `RadiusCircular(distance, "MAP")` / `RadiusVariable(points, "MAP")`。
- `in_barrier_polyline_features`：可选，屏障线（如山脊/河流），插值不穿透。

**裁剪到研究区**（防止溢出，见 T-CLIP-RASTER）。

---

## T-KRIGING：克里金插值（S6 / 图型 3.3）

地统计插值，需指定半变异函数模型。

```python
import arcpy
arcpy.CheckOutExtension("Spatial")
from arcpy import sa

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_points = "监测点"
z_field = "value"
cell_size = "30"            # 示例占位值：按数据尺度与采样间距设定

# 半变异函数模型：SPHERICAL(默认)/CIRCULAR/EXPONENTIAL/GAUSSIAN/LINEAR
k_model = sa.KrigingModelOrdinary(semivariogramType="SPHERICAL")

out_raster = sa.Kriging(
    in_point_features=in_points,
    z_field=z_field,
    kriging_model=k_model,
    cell_size=cell_size
)
out_path = aprx.defaultGeodatabase + r"\kriging_surface"
out_raster.save(out_path)
print("[OK] 克里金插值完成，模型: SPHERICAL")
```

**参数说明**（实测签名 `Kriging_sa(in_point_features, z_field, kriging_model, {cell_size}, {search_radius}, {out_variance_prediction_raster})`）：
- `kriging_model`：`KrigingModelOrdinary(semivariogramType, lagSize, majorRange, partialSill, nugget)`
  或 `KrigingModelUniversal(semivariogramType, ...)`。
- 用于分析时须在图注报告所选模型与变异函数参数。

---

## T-KDE：核密度热力图（S5 / 图型 2.1）

点的密度聚集，常用于"哪里聚集"。

```python
import arcpy
arcpy.CheckOutExtension("Spatial")
from arcpy import sa

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_points = "事件点"
population_field = "NONE"    # 加权字段；"NONE" = 等权计数；或填字段名如 "votes"
search_radius = "350 Meters" # 示例占位值：带宽须由研究问题与空间尺度决定，勿跨尺度照搬
cell_size = "20"             # 示例占位值：按带宽与研究区尺度设定

out_raster = sa.KernelDensity(
    in_features=in_points,
    population_field=population_field,
    cell_size=cell_size,
    search_radius=search_radius,
    method="PLANAR"          # PLANAR(平面，默认) / GEODESIC(测地，适合大范围)
)
out_path = aprx.defaultGeodatabase + r"\kde_density"
out_raster.save(out_path)
print("[OK] KDE 核密度完成，带宽: " + search_radius)
print("配色建议: 连续拉伸（如 YlOrRd，顺序色浅低深高，透明度按底图反差调整）")
```

**参数说明**（实测签名 `KernelDensity_sa(in_features, population_field, {cell_size}, {search_radius}, {area_unit_scale_factor}, {out_cell_values}, {method}, {in_barriers})`）：
- `population_field`：加权字段（计数/量级）；"NONE" 等权；"Shape" 用要素自带 Z。
- `area_unit_scale_factor`：面积单位（`SQUARE_MAP_UNITS` 默认 / `SQUARE_KILOMETERS` / `SQUARE_MILES`）。
- `in_barriers`：屏障要素，密度不穿透。

---

## T-HEXBIN：六边形聚合（S5 / 图型 2.2）

生成六边形格网 → 统计每格点数 → 对计数字段做等值区域图。

```python
import arcpy

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb
default_gdb = aprx.defaultGeodatabase

in_points = "事件点"
hex_path = default_gdb + r"\hex_grid"        # 六边形格网
hex_count_path = default_gdb + r"\hex_count" # 计数结果

# 1. 生成六边形格网（需先设置范围环境为研究区）
#    从输入点图层取范围
pts_lyr = m.listLayers(in_points)[0]
ext = pts_lyr.getExtent()
arcpy.env.extent = ext
arcpy.management.GenerateTessellation(
    Output_Feature_Class=hex_path,
    Extent=ext,                 # Extent 对象或 "xmin ymin xmax ymax"
    Shape_Type="HEXAGON",
    Size="1 SquareKilometers"   # 示例占位值：单元面积按数据密度与分析尺度调整
)
print("[OK] 六边形格网已生成: " + hex_path)

# 2. 统计每格点数
arcpy.analysis.SummarizeWithin(
    in_polygons=hex_path,
    in_sum_features=in_points,
    out_feature_class=hex_count_path,
    keep_all_polygons="ONLY_INTERSECTING",  # 只保留有点的格
    sum_shape="ADD_SHAPE_SUM",
    shape_unit="ACRES"
)
print("[OK] 点计数完成: " + hex_count_path)
print("计数字段: Point_Count，使用分级色彩渲染")
```

**参数说明**：
- `GenerateTessellation`：`Shape_Type` 可选 HEXAGON/SQUARE/TRIANGLE/DIAMOND/TRANSVERSE_HEXAGON/H3_HEXAGON。
- `Size` 单位须与地图单位匹配（投影坐标系用 SquareMeters/SquareKilometers）。
- `SummarizeWithin`：`in_sum_features` 为点时自动生成 `Point_Count` 字段。
- **完成后**：对 `Point_Count` 字段配置分级色彩渲染（顺序单色带，浅低深高）。

---

## T-HOTSPOT：热点分析 Getis-Ord Gi*（S5 / 图型 2.3）

统计显著的冷热点。

```python
import arcpy

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_features = "事件点"      # 点要素；或已聚合的加权面
analysis_field = ""         # 留空则自动聚合计数控件（INCIDENT_DATA 方式）
out_path = aprx.defaultGeodatabase + r"\hotspot_gi"

# OptimizedHotSpotAnalysis 自动完成：聚合 → 计算距离阈值 → Gi* 分析
arcpy.stats.OptimizedHotSpotAnalysis(
    Input_Features=in_features,
    Output_Features=out_path,
    Analysis_Field=analysis_field or "#"  # 留空触发 incident 模式
)
print("[OK] 热点分析完成: " + out_path)
print("结果字段: GiBin (热点置信度: +/-3/-2/-1/0)，GiZ (z值)，GiP (p值)")
print("配色: GiBin 字段使用唯一值渲染，热点红/冷点蓝/不显著灰")
```

**参数说明**（实测签名 `OptimizedHotSpotAnalysis_stats(Input_Features, Output_Features, {Analysis_Field}, {Incident_Data_Aggregation_Method}, {Bounding_Polygons_Defining_Where_Incidents_Are_Possible}, {Polygons_For_Aggregating_Incidents_Into_Counts}, {Density_Surface}, {Cell_Size}, {Distance_Band})`）：
- `Analysis_Field` 留空 = 事件点模式（自动聚合为渔网格网计数）。
- 有 `Analysis_Field` = 加权要素直接分析。
- 结果字段 `GiBin`：-3 到 +3 的置信度分级，0 = 不显著。
- **完成后**：对 `GiBin` 使用唯一值渲染着色（红=热，蓝=冷，灰=不显著）。

---

## T-HILLSHADE：山体阴影（S7 / 图型 4.2）

```python
import arcpy
arcpy.CheckOutExtension("Spatial")
from arcpy import sa

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_dem = "DEM图层名"
out_path = aprx.defaultGeodatabase + r"\hillshade"

out_raster = sa.Hillshade(
    in_raster=in_dem,
    azimuth=315,        # 光源方位角，默认 315（西北）
    altitude=45,        # 光源高度角，默认 45
    model_shadows="SHADOWS",  # SHADOWS(考虑阴影) / NO_SHADOWS(仅局部照明)
    z_factor=1          # z 单位换算，xy/z 单位不同时调整
)
out_raster.save(out_path)
print("[OK] 山体阴影完成，方位角315 高度角45")
print("叠加: hillshade 置底，半透明高程色带在上")
```

---

## T-SLOPE：坡度 / 坡向（S7 / 图型 4.2）

```python
import arcpy
arcpy.CheckOutExtension("Spatial")
from arcpy import sa

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_dem = "DEM图层名"

# 坡度
slope_path = aprx.defaultGeodatabase + r"\slope"
slope_raster = sa.Slope(
    in_raster=in_dem,
    output_measurement="DEGREE",   # DEGREE / PERCENT_RISE
    z_factor=1
)
slope_raster.save(slope_path)
print("[OK] 坡度完成: " + slope_path)

# 坡向
aspect_path = aprx.defaultGeodatabase + r"\aspect"
aspect_raster = sa.Aspect(in_raster=in_dem)
aspect_raster.save(aspect_path)
print("[OK] 坡向完成: " + aspect_path)
```

---

## T-CONTOUR：等值线（S6 / 图型 3.4）

```python
import arcpy
arcpy.CheckOutExtension("Spatial")
from arcpy import sa

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_raster = "DEM或插值面图层名"
interval = 10                 # 示例占位值：等值距按数值跨度与目标比例尺设定
out_path = aprx.defaultGeodatabase + r"\contours"

sa.Contour(
    in_raster=in_raster,
    out_polyline_features=out_path,
    contour_interval=interval,
    base_contour=0,
    z_factor=1
)
print("[OK] 等值线完成，间距: " + str(interval))
print("标注建议: 开启 CONTOUR 字段等值线标注")
```

---

## T-THIESSEN：泰森多边形 / Voronoi（S8 / 图型 5.2）

```python
import arcpy

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_points = "雨量站"
out_path = aprx.defaultGeodatabase + r"\thiessen"

arcpy.analysis.CreateThiessenPolygons(
    in_features=in_points,
    out_feature_class=out_path,
    fields_to_copy="ALL"     # ALL(复制全部字段) / ONLY_FID
)
print("[OK] 泰森多边形完成: " + out_path)
print("裁剪到研究区后配色")
```

---

## T-ODLINE：OD 流线 / 起讫连线（S9 / 图型 6.1）

从带起点终点坐标的表格生成连线，线宽按流量分级。

```python
import arcpy

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_table = "OD表图层名"       # 含起点终点坐标的表/图层
out_path = aprx.defaultGeodatabase + r"\od_lines"

# XYToLine: 从坐标对生成线
arcpy.management.XYToLine(
    in_table=in_table,
    out_featureclass=out_path,
    startx_field="O_lon",     # 起点经度字段
    starty_field="O_lat",
    endx_field="D_lon",       # 终点经度字段
    endy_field="D_lat",
    line_type="GEODESIC",     # GEODESIC(测地线，推荐) / GREAT_CIRCLE / RHUMB_LINE / NORMAL_SECTION
    id_field="OD_id",
    spatial_reference=arcpy.SpatialReference(4326)  # WGS84
)
print("[OK] OD 流线完成: " + out_path)
print("线宽分级: 按 flow 字段配置分级线宽/颜色")
```

---

## T-CLIP-RASTER：栅格裁剪到研究区（通用后处理）

IDW/KDE 等插值面常溢出到无数据区，需用边界裁剪。

```python
import arcpy

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb

in_raster = "idw_surface"        # 要裁剪的栅格图层名
mask_layer = "研究区边界"         # 裁剪边界（面图层）
out_path = aprx.defaultGeodatabase + r"\idw_clipped"

arcpy.management.Clip(
    in_raster=in_raster,
    rectangle="#",               # 用掩膜图层的范围
    out_raster=out_path,
    in_clipping_dataset=mask_layer,
    nodata_value="32767",
    clipping_geometry="ClippingGeometry",  # 用掩膜的几何
    maintain_clipping_extent="MAINTAIN_EXTENT"
)
print("[OK] 栅格裁剪完成: " + out_path)
print("配色: 栅格分级设色（带自然零点时可用发散色带）")
```

---

## 组合范例：完整 KDE 制图流程（数据 → 密度 → 配色 → 布局 → 导出）

```python
# ===== 1. 生成 KDE 栅格 =====
import arcpy
arcpy.CheckOutExtension("Spatial")
from arcpy import sa

# 假定已按“通用约定 §1”取得 aprx、m 与 default_gdb
kde = sa.KernelDensity(in_features="事件点", population_field="NONE",
                        cell_size="20", search_radius="350 Meters")  # 示例占位参数，按数据尺度替换
kde.save(aprx.defaultGeodatabase + r"\kde_raw")
print("[1/4] KDE 栅格已生成")
```

KDE 生成后，**后续步骤按需裁剪并配色**：

```
# 2. 裁剪（如需）
调用 ArcPy 模板 T-CLIP-RASTER

# 3. 配色
对 kde_raw 应用连续单色系拉伸（如 YlOrRd 或 Magma，顺序色浅低深高）

# 4. 不透明度
调用 set_layer_opacity 按底图反差调整透明度（如 50%–70%）

# 5. 布局
在工程副本创建适配目标版幅的布局（或导入 .pagx 模板），按图型与用途装配标题、图例、整数比例尺，以及按需选配的指北针和格网（经纬网/公里网/省略）

# 6. 导出
先导低分辨草图（如 100–150 dpi，可加 --allow-overflow 便于排错），验收通过后用 scripts/core/export_layout.py 按交付用途导出（屏显 150–300 dpi，印刷/投稿 300–600 dpi 或矢量 PDF）

# 7. QA（见 references/cartographic-standards.md 与 references/cartography/cartographic-quality.md）
导出预览图，按硬红线与适配项核验并反馈结果
```

---

## 工具签名速查（实测 Pro 3.4 / arcpy 3.4.3）

| 函数 | 完整签名 |
|------|---------|
| `sa.Idw` | `Idw(in_point_features, z_field, {cell_size}, {power=2}, {search_radius}, {in_barrier_polyline_features})` |
| `sa.Kriging` | `Kriging(in_point_features, z_field, kriging_model, {cell_size}, {search_radius}, {out_variance_prediction_raster})` |
| `sa.KernelDensity` | `KernelDensity(in_features, population_field, {cell_size}, {search_radius}, {area_unit_scale_factor}, {out_cell_values}, {method}, {in_barriers})` |
| `sa.PointDensity` | `PointDensity(in_point_features, population_field, {cell_size}, {neighborhood}, {area_unit_scale_factor})` |
| `sa.Hillshade` | `Hillshade(in_raster, {azimuth=315}, {altitude=45}, {model_shadows}, {z_factor})` |
| `sa.Slope` | `Slope(in_raster, {output_measurement}, {z_factor}, {method}, {z_unit}, {analysis_target_device})` |
| `sa.Aspect` | `Aspect(in_raster, {method}, {z_unit}, {project_geodesic_azimuths}, {analysis_target_device})` |
| `sa.Contour` | `Contour(in_raster, out_polyline_features, contour_interval, {base_contour}, {z_factor}, {contour_type}, {max_vertices_per_feature})` |
| `stats.OptimizedHotSpotAnalysis` | `OptimizedHotSpotAnalysis(Input_Features, Output_Features, {Analysis_Field}, {Incident_Data_Aggregation_Method}, ...)` |
| `management.GenerateTessellation` | `GenerateTessellation(Output_Feature_Class, Extent, {Shape_Type}, {Size}, {Spatial_Reference}, {H3_Resolution})` |
| `analysis.SummarizeWithin` | `SummarizeWithin(in_polygons, in_sum_features, out_feature_class, {keep_all_polygons}, {sum_fields}, {sum_shape}, {shape_unit}, ...)` |
| `analysis.CreateThiessenPolygons` | `CreateThiessenPolygons(in_features, out_feature_class, {fields_to_copy})` |
| `management.XYToLine` | `XYToLine(in_table, out_featureclass, startx_field, starty_field, endx_field, endy_field, {line_type}, {id_field}, {spatial_reference})` |
| `management.Clip` | `Clip(in_raster, rectangle, out_raster, {in_clipping_dataset}, {nodata_value}, {clipping_geometry}, {maintain_clipping_extent})` |
| `analysis.Buffer` | 见内置 `buffer` 工具（GP 名 `analysis.Buffer`） |
