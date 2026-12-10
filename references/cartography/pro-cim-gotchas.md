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

> **决策原则：原生接口/结构化工具能做的不要手写 CIM。** 只有常规接口未覆盖的渲染器（上表后 5 行）才用 ArcPy + CIM。

---

## 比例符号（CIMProportionalRenderer）模板

标记面积 ∝ 数值字段（如 `votes`），用于"计数"类数据。

```python
import arcpy, copy

aprx = arcgis_project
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
> 设置前用 `arcpy_help` 工具查询渲染器 schema，或先用 `getDefinition` 查看已有比例符号图层的
> renderer 结构作为参考。

---

## 查看现有图层 CIM 结构（调试用）

构建新渲染器前，先看一个已有类似渲染器的图层的 CIM 结构，照着改最稳妥：

```python
import arcpy, json

aprx = arcgis_project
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

## 常见陷阱速查

| 现象 | 原因 | 解决 |
|------|------|------|
| `setDefinition` 后符号变 None | 用了 `CIMPolygonSymbol()` 直接构造 | 改用 `CreateCIMObjectFromClassName('...', 'V3')` |
| 渲染器改了但地图不变 | 改了 `layer.symbology.*` 属性 | 走 `getDefinition/setDefinition` |
| `copy` 后引用丢失 | 没用 deepcopy | CIM 对象必须 `copy.deepcopy` |
| `lyr.symbology = sym` 报 NameError | Pro 3.4 已知 | 改用 getDefinition/setDefinition |
| 分级后所有要素同色 | 分类字段值类型不匹配 | 确认字段是数值型；分级后 `zoom_to_layer` 确认 |
| `arcpy.sa` 报 ERROR 000824 | 没检出 Spatial Analyst | 开头加 `arcpy.CheckOutExtension("Spatial")` |

---

## 深入资源

- **完整 CIM 符号代码模板**（dict_to_cim、DLTB 三调配色案例、stylx 读取）：
  见 `references/symbology/cim-symbol-patterns.md` 与 `references/symbology-and-themes.md`
- 用 `arcpy_help` 工具查询任意 GP 工具/渲染器的参数 schema
