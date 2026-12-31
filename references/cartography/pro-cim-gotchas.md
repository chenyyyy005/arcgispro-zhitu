# Pro CIM 操作铁律（Pro CIM Gotchas）

制图工作流中凡需修改**符号系统/渲染器**的复杂场景（比例符号、双变量、RGB 合成、规则渲染），
必须通过 CIM 定义操作。本文件摘录关键铁律。

> **完整 CIM 符号操作代码模板**（dict_to_cim 递归构建器、UniqueValueRenderer 切换、
> 颜色提取、HSV 转换、样式库完整套用等）见 `references/symbology/cim-symbol-patterns.md` 与 `references/symbology-and-themes.md`。
> 本文件只讲**制图工作流涉及的 CIM 要点**。

## 核心铁律

### 1. 必须走 getDefinition/setDefinition，不能改 Python 属性

在 ArcPy 脚本中修改复杂符号系统，**必须**通过 CIM 定义层面操作：

```
正确：getDefinition('V3') → 修改 CIM 对象 → setDefinition（触发 UI 自动刷新）
错误：layer.symbology.renderer.fields = ...（Python 对象属性赋值，UI 不生效）
注意：Pro 3.4 中 `lyr.symbology = sym` 可能失败（NameError）。始终走 getDefinition/setDefinition。
```

**原因**：CalculateValue 在隔离的 Python 上下文中执行，`arcpy.mp` 的 Python 包装对象属性修改
不会写回图层持久化定义，Pro UI 无法感知变化。而 `setDefinition` 会将 CIM 定义序列化写回图层，
Pro 检测到定义变化后自动刷新地图。

### 2. CIM 符号对象的合法来源

| 来源 | setDefinition 结果 | 说明 |
|------|-------------------|------|
| `getDefinition('V3')` 返回的符号 | ✅ 生效 | Pro 原生结构，合法 |
| `copy.deepcopy(合法符号)` | ✅ 生效 | 保留内部结构完整性（**必须 deepcopy**，直接赋值引用无效） |
| `CreateCIMObjectFromClassName('CIMPolygonSymbol', 'V3')` + 逐属性赋值 | ✅ 生效 | 工厂方法 |
| `CIMPolygonSymbol()` 直接构造 | ❌ 丢弃（变 None） | 未通过工厂方法创建 |

### 3. 不用 GP 工具改符号

`MatchLayerSymbologyToAStyle` / `ApplySymbologyFromLayer` 在 CalculateValue 上下文中
**实测不可靠**（BUG-000155515，对 SimpleRenderer 无效，Pro 3.4 可能返回成功但 groups 空）。
**凡改符号一律走 CIM**。

---

## 制图工作流常见 CIM 渲染器

| 图型 | CIM 渲染器类 | 何时用 |
|------|-------------|--------|
| 分类图 (S2) | `CIMUniqueValueRenderer` | **优先用 ArcPy 原生 `UniqueValueRenderer`**，CIM 仅兜底 |
| 等值区域图 (S3) | `CIMClassBreaksRenderer` | **优先用 ArcPy 原生 `GraduatedColorsRenderer`** |
| 比例符号 (S4) | `CIMProportionalRenderer` | 内置未覆盖，需 CIM |
| 规则渲染 (S2) | `CIMUniqueValueRenderer` 多字段 + 表达式 | 内置未覆盖，需 CIM |
| 点密度 (S3) | `CIMDotDensityRenderer` | 内置未覆盖，需 CIM |
| 图表叠加 (S4) | `CIMChartRenderer` | 内置未覆盖，需 CIM |
| RGB 多波段 (S7) | `CIMRasterRGBColorizer` | 内置未覆盖，需 CIM |

> **决策原则：配套脚手架或 ArcPy 原生接口能做的不要手写 CIM。** 只有常规接口未覆盖的渲染器（上表后 5 行）才用 ArcPy + CIM。

---

## 比例符号（CIMProportionalRenderer）模板

标记面积 ∝ 数值字段（如 `votes`），用于"计数"类数据。

```python
import arcpy, copy

aprx = arcpy.mp.ArcGISProject(r"<工程副本绝对路径.aprx>")
maps = [item for item in aprx.listMaps() if item.name == "主图"]
if len(maps) != 1:
    raise ValueError("目标地图必须唯一")
m = maps[0]
lyr = m.listLayers("目标图层")[0]
cim = lyr.getDefinition('V3')

# 用工厂方法创建 ProportionalRenderer
renderer = arcpy.cim.CreateCIMObjectFromClassName('CIMProportionalRenderer', 'V3')
renderer.field = "votes"          # 数值字段
renderer.scalingMethod = "AREA"   # AREA(面积正比) / RADIUS(半径，不推荐)
renderer.flanneryCompensation = True  # Flannery 缩放补偿（感知校正）
renderer.minSymbolSize = 2        # 示例占位尺寸（mm），按目标图幅与数据跨度调整
renderer.maxSymbolSize = 9        # 示例占位尺寸（mm），按目标图幅与数据跨度调整

# 取一个合法符号作底（从原渲染器 deepcopy）
old_symbol = copy.deepcopy(cim.renderer.symbol) if hasattr(cim.renderer, 'symbol') else None
if old_symbol:
    renderer.symbol = old_symbol

cim.renderer = renderer
lyr.setDefinition(cim)
print("[OK] 比例符号渲染器已设置，字段: votes")
```

> **注意**：`CIMProportionalRenderer` 的确切属性名可能因 Pro 版本略有差异。
> 设置前可用 Python `dir(cim_obj)` 或先用 `getDefinition("V3")` 查看已有同类图层的 renderer 结构作为参考。

---

## 查看现有图层 CIM 结构（调试用）

构建新渲染器前，先看一个已有类似渲染器的图层的 CIM 结构，照着改最稳妥：

```python
import arcpy, json

aprx = arcpy.mp.ArcGISProject(r"<工程副本绝对路径.aprx>")
maps = [item for item in aprx.listMaps() if item.name == "主图"]
if len(maps) != 1:
    raise ValueError("目标地图必须唯一")
m = maps[0]
lyr = m.listLayers("参考图层名")[0]
cim = lyr.getDefinition('V3')

r = cim.renderer
print("渲染器类型: " + type(r).__name__)
print("字段: " + str(getattr(r, 'fields', getattr(r, 'field', '?'))))

# 打印关键字段（截断避免刷屏）
for attr in ['breaks', 'groups', 'field', 'fields', 'classBreakType',
             'minSymbolSize', 'maxSymbolSize', 'scalingMethod']:
    val = getattr(r, attr, '<无此属性>')
    s = str(val)
    print(f"{attr}: {s[:120]}")
```

---

## 布局、比例尺、图例与栅格 CIM V3 实测铁律（ArcGIS Pro 3.x）

以下均经 ArcGIS Pro 3.7 实测验证；日常优先直接调用配套脚手架脚本，手写 CIM 时务必遵守：

1. **活比例尺 `units` 与 `labelFrequency` 铁律**（直接用 `scripts/core/setup_scalebar.py`）：
   - 公里：`sbcim.units = {"uwkid": 9036}`、`sbcim.unitLabel = "km"`（或 `"公里"`）；米：`{"uwkid": 9001}`、`"m"`（或 `"米"`）。
   - 严禁赋字符串（如 `"esriKilometers"`）或纯整数 `9036`，否则静默清空导致刻度错乱；`labelFrequency` 必须写 `"Divisions"`，写 `"DivisionsOnly"` 会被静默置 `None` 导致全部刻度数字消失、单位掉行。
   - 同时设 `fittingStrategy = "AdjustFrame"` 防止刻度值被拉成小数，并在 `setDefinition` 后读回验证 `units`、`labelFrequency` 与 `barWidth`。
   - 中文版 Pro 内置样式名为中文（如 `公制双重黑白相间比例尺 1`、`公制比例线 1`），筛选 `listStyleItems("ArcGIS 2D", "SCALE_BAR")` 须同时兼容中英文关键字。
2. **图例单符号对齐、连续色带保护、排序与噪声层彻底移除**（直接用 `scripts/core/clean_legend.py`）：
   - 单符号图层（`CIMSimpleRenderer`）若 `showLayerName = True` 且 `showLabels = False`，会出现“文字在上、图标在下”的纵排错位。正确做法：写 `renderer.label = 中文展示名`，再把 `CIMHorizontalLegendItem` 设为 `showLayerName = False, showHeading = False, showLabels = True`（`clean_legend.py` 会保留 `vector_symbols.py` 已写入的干净自定义标签）。
   - **连续拉伸栅格（`CIMRasterStretchColorizer`）图例项严禁设非零 `patchWidth` / `patchHeight`**，必须保持 `patchWidth = 0, patchHeight = 0, scaleToPatch = False`，否则色带条彻底不绘制。
   - 剔除山体阴影、蒙版、底图等辅助层或重排图例项时，必须关闭 `lcim.autoAdd = False` 以及 `leg_el.syncNewLayer = False`、`syncLayerOrder = False`、`syncLayerVisibility = False`，再用原生 `leg_el.removeItem(item)` / `leg_el.moveItem(ref, item, 'BEFORE')` 固化，防止重开 `.aprx` 后复活或顺序还原。
   - 多栏图例分栏的 Pro 3.7 真属性组合是 **`lcim.fittingStrategy = "AdjustFrame"` + `it.newColumn = True` + `it.manualColumn = -1` + `lcim.horizontalItemGap`**（不是 `placeInNewColumn`，也不存在 `columnGap`；若设 `ManualColumns` 会把 `manualColumn` 冲回 0 退化成单栏）；**且 `leg_el.moveItem` 必须在 `setDefinition` 写 `newColumn` 之前执行**；检验图例是否被框底裁切直接查 `leg_el.isOverflowing`（`export_layout.py --strict-carto` 已内置拦截）。对于地图上密集小微点（`<5 pt`），可对图例项设 `it.scaleToPatch = True` + `patchWidth = patchHeight = 6.5` 只放大图例符号而不改动地图点径（`clean_legend.py` 已自动处理）。
   - 修改 `it.labelSymbol` 时必须在 `.symbol` 上就地改属性或赋完整的 `CIMSymbolReference`，直接赋裸 `CIMTextSymbol` 会静默退回 SimSun 10 pt。
   - 矢量分级设色（`CIMClassBreaksRenderer`）有两大隐蔽全白坑（直接用 `scripts/symbology/classify_vector.py`）：① `CreateCIMObjectFromClassName('CIMClassBreaksRenderer', 'V3')` 默认会生成一个非 `None` 但 `expression == ''` 的 `valueExpressionInfo` 以及 `useExclusionSymbol = True`，必须显式置 **`valueExpressionInfo = None`、`useExclusionSymbol = False`**，否则 Pro 3.7 按空 Arcade 表达式求值，整张图渲染成纯白而图例仍有色块；② 无归一化时必须设 **`normalizationType = "Nothing"`**，写 `"None"` 会静默回退为 `"Field"` 同样导致全白。
3. **栅格分级、连续拉伸与多波段 RGB 渲染铁律**（直接用 `scripts/symbology/classify_raster.py`）：
   - 离散分级：栅格图层没有 `Symbology.renderer`，必须用 `CIMRasterClassifyColorizer` + `CIMRasterClassBreak`（用 `CIMColorClassBreak` 会被静默丢弃），写完读回验证 `len(readback.colorizer.classBreaks)`。
   - 连续拉伸（`--mode stretch`）：`CIMRasterStretchColorizer.stretchType` 必须写 `'MinimumMaximum'`（写 `'MinMax'` 会被静默置 `None` 导致整图发白、色带消失），配合 `useCustomStretchMinMax = True`、`customStretchMin/Max`、`useAdvancedLabeling = True` 与至少 3 个 `CIMRasterStretchClass` 刻度；用 `noDataColor`（如暖灰 `#ECE9E3`）把区内云/缺测与白纸底分开；DEM 叠山体阴影时把 DEM 放上层设约 20% 透明，山体阴影放底层不透明并在图例中隐藏。
   - 离散地类唯一值（`--mode unique`）：`CIMRasterUniqueValueColorizer` 只把 `cl.visible = False` 并不能阻止裸数字编码（如 `0`/`20`）继续出现在图例中，必须只保留声明类别进 `groups[0].classes` 并设 `useDefaultColor = False`（`classify_raster.py --mode unique` 已自动处理）。
   - 多波段影像 RGB（`CIMRasterRGBColorizer`）：避免偏色时显式设 `stretchType = 'None'`、`useGamma = False`、`statsType = 'GlobalStats'`、`stretchClasses = []`。
4. **符号图层顺序、面双层外框、字体与指北针防重影**（直接用 `scripts/symbology/vector_symbols.py`）：
   - `symbolLayers[0]` 在**最顶层**；双层套线道路/铁轨必须按 `[顶部主色或白短虚线, 底层外描边]` 排序，写反会被描边盖死；多段 OSM 道路加双层套线时须启用图层级 `CIMSymbolLayerDrawing`（`useSymbolLayerDrawing = True`，按 `[inner_core, outer_casing]` 合并绘制，由 `vector_symbols.py` 自动开启），否则短线段接头会出现红白串珠断点。
   - 面要素只描边时须用只含 `CIMSolidStroke` 的 `CIMPolygonSymbol`（给面图层赋 `CIMLineSymbol` 会退化成默认灰面）；影像底图上的行政界或局部放大框可用双层描边（`--casing`：`[内主线, 外衬描边]`）；多面叠加栅格时 `fill_alpha` 压在 `12–32%` 并配清晰描边。
   - `CIMTextSymbol.symbol` 与 `haloSymbol` 须直接赋 `CIMPolygonSymbol`，不要多套一层 `CIMSymbolReference`；`SimHei` 缺 `−`/`²` 等字符易变方块 `□`，正文与数值推荐 `Microsoft YaHei` 配 `Arial`。
   - 部分内置 `NORTH_ARROW` 样式含多层 `CIMCharacterMarker` 在 `(0,0)` 叠加导致重影且不响应外层 `.color`，需错开 `offsetY`（如 `+14/-8`）并对内层 `symbol.symbolLayers[0].color` 改色（`build_editorial_layout.py` 已内置处理）。
5. **Maplex 标注过滤、经典经纬网、锚点与安全工作 GDB**：
   - Maplex 引擎靠 `mcim.generalPlacementProperties = CreateCIMObjectFromClassName("CIMMaplexGeneralPlacementProperties", "V3")` 启用（不是 `labelEngine`）；筛选部分要素标注用 `CIMLabelClass.whereClause`（`build_editorial_layout.py --label-where`），**严禁用 `layer.definitionQuery`**（会把面图层未命中区域挖出灰洞）。
   - 纯代码创建学术 `CIMGraticule` 时，设 `CIMGridEndpoint.drawLabelsParallel = False`、`position = 2` 并把 `EastWest` 纬度标注 `angle = 90.0`，保留完整浮点间隔（不四舍五入截断 `20/60`）避免 `116°19'59"` 误差（直接用 `build_editorial_layout.py --graticule auto`）。
   - 文本 `setAnchor('TOP_LEFT_CORNER')` / `'TOP_RIGHT_CORNER'` 必须大写下划线；`MapSurround`（比例尺/指北针/图例）的 `.anchor` 在 Python 包装层只读（比例尺默认左下锚点、指北针默认中心锚点）；锁死地图范围比例时优先 `camera.setExtent` 后显式写 `camera.scale`。
   - 从 Pro 安装目录复制 `Blank.aprx` 后：`defaultGeodatabase` 常指向安装目录 `Blank.gdb`（用 `--work-gdb` 或 `ensure_safe_work_gdb` 切回工程同目录 `work.gdb`），且常残留 `Topographic` 底图层；遍历移除图层前先缓存 `nm = lyr.name` 再调用 `m.removeLayer(lyr)`，移除后再读 `.name` 会报 `AttributeError`。
   - `m.addDataFromPath` 默认按点 > 线 > 面 > 栅格排序，跨几何调层序显式调用 `m.moveLayer` 或 `vector_symbols.py --apply-order`；**严禁把不透明栅格（`transparency < 10%`）放在可见矢量点/线或空心行政界上方**，否则点线会被彻底遮没（`export_layout.py --strict-carto` 已内置拦截）。
   - **Pro 3.7 独立脚本生命周期铁律**：① 独立 Python 进程末尾**严禁调用 `arcpy.CheckInExtension("Spatial")`**，否则在 Pro 3.7 上易触发 Windows 访问冲突 `0xe0000001`（进程退出会自动安全释放许可）；② 同一 Python 进程内严禁重复打开同一 `.aprx` 并交叉保存（会触发 `OSError` 保存锁），重建/导出前务必先 `del aprx` 或拆分为独立进程；③ `build_editorial_layout.py` 默认开启 `--north-corner auto` 自动检测研究区四角落点，把指北针放到无压盖留白角（全满幅自动加浅白衬底）。
6. **常用元素创建方法归属与签名（避免盲试）**：
   - 挂在 `ArcGISProject` 上：`aprx.createLayout(w, h, units, name)`、`aprx.createTextElement(container, geometry, text_type, text, ...)`、`aprx.createGraphicElement(container, geometry, ...)`
   - 挂在 `Layout` 上：`lyt.createMapFrame(geometry, map, name)`、`lyt.createMapSurroundElement(geometry, mapsurround_type, mapframe, style_item, name)`

## 常见陷阱速查

| 现象 | 原因 | 解决 |
|------|------|------|
| `setDefinition` 后符号变 None | 用了 `CIMPolygonSymbol()` 直接构造 | 改用 `CreateCIMObjectFromClassName('...', 'V3')` |
| 渲染器改了但地图不变 | 改了 `layer.symbology.*` 属性 | 走 `getDefinition/setDefinition` |
| `copy` 后引用丢失 | 没用 deepcopy | CIM 对象必须 `copy.deepcopy` |
| `lyr.symbology = sym` 报 NameError | Pro 3.4 已知 | 改用 getDefinition/setDefinition |
| 比例尺出现怪小数、单位变空或无刻度数字 | `units` 赋错、`labelFrequency='DivisionsOnly'` 或未设 `AdjustFrame` | 用 `setup_scalebar.py`（`units={'uwkid': 9036}` + `labelFrequency='Divisions'` + `AdjustFrame`） |
| 图例文字在上图标在下 | 单符号 `showLayerName=True` 且 `showLabels=False` | 用 `clean_legend.py`（写 `renderer.label` 并关 `showLayerName`） |
| 分级面图层图例有色块但地图全白 | `valueExpressionInfo` 非空但 `expression=''`，或 `normalizationType='None'` 变 `'Field'` | 用 `classify_vector.py`（强制 `valueExpressionInfo=None`、`useExclusionSymbol=False`、`normalizationType='Nothing'`） |
| 多栏图例全挤第 1 栏且末项被裁切 | 错用 `placeInNewColumn` / `ManualColumns` 且未查 `leg.isOverflowing` | 用 `clean_legend.py`（`AdjustFrame` + `newColumn` + `manualColumn=-1` + `horizontalItemGap`）并跑 `--strict-carto` |
| 连续栅格图例色带条消失 | 给拉伸栅格图例项设了非零 `patchWidth`/`patchHeight` | 保持 `patchWidth=0, patchHeight=0, scaleToPatch=False`（`clean_legend.py` 自动处理） |
| 连续栅格整幅变成单一浅色 | `stretchType='MinMax'` 非法被静默置 `None` | 改为 `'MinimumMaximum'` + `useAdvancedLabeling=True` + ≥3 个 `stretchClasses`（用 `classify_raster.py --mode stretch`） |
| 重开工程后被删图例项复活或顺序还原 | `syncNewLayer` / `syncLayerOrder` / `autoAdd` 为 `True` | 全关三个 sync 标志与 `autoAdd`，再用 `removeItem` / `moveItem` |
| 图例文字退回 SimSun 10 pt | 给 `it.labelSymbol` 赋了裸 `CIMTextSymbol` | 就地改 `labelSymbol.symbol` 或赋完整 `CIMSymbolReference` |
| 栅格分级读回 0 级 | 用了 `CIMColorClassBreak` | 用 `classify_raster.py`（`CIMRasterClassBreak` + 读回校验） |
| 筛选标注后面图层出现灰洞 | 用 `layer.definitionQuery` 过滤标注 | 改用 `CIMLabelClass.whereClause`（`build_editorial_layout.py --label-where`） |
| 双层道路只见外描边 | `symbolLayers` 顺序写反 | `index 0` 在最顶层，按 `[主色, 描边]` 排序 |
| 面边界变成整片灰面 | 给面图层赋了 `CIMLineSymbol` | 改用 `vector_symbols.py` 或只含 `CIMSolidStroke` 的 `CIMPolygonSymbol` |
| 负号 `−` 或 `²` 显示为方块 `□` | 使用 `SimHei` 缺字形 | 正文改用 `Microsoft YaHei`，数字与符号配 `Arial` |
| 逆掩膜/投影写进 Pro 安装目录 | 模板 `defaultGeodatabase` 指向 `Blank.gdb` | 显式传 `--work-gdb` 或自动建工程内 `work.gdb` |
| `arcpy.sa` 报 ERROR 000824 | 没检出 Spatial Analyst | 开头加 `arcpy.CheckOutExtension("Spatial")`（**脚本末尾切勿调 `CheckInExtension("Spatial")`**，Pro 3.7 会触发 `0xe0000001` 崩溃） |
| 同进程多布局保存报 `OSError: *.aprx` | 同一 `.aprx` 被打开多次未释放保存锁 | 每次保存后显式 `del aprx` 再重新打开，或按布局分独立进程执行 |
| 点/线图层在成图里离奇消失 | 不透明栅格（如 KDE/DEM）排在点/线图层上方 | 用 `moveLayer` 或 `vector_symbols.py --apply-order` 把点/线移到栅格上方，并用 `--strict-carto` 拦截 |

## 深入资源

- **完整 CIM 符号代码模板**（dict_to_cim、DLTB 三调配色案例、stylx 读取）：
  见 `references/symbology/cim-symbol-patterns.md` 与 `references/symbology-and-themes.md`
- 排查未知 CIM 属性时，直接在目标图层/元素上执行 `getDefinition("V3")` 并用 `dir(obj)` 读取真实字段。
