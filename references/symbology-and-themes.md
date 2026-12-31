# 完整符号系统、样式库与海报艺术主题

上级入口：[SKILL.md](../SKILL.md)

普通单色、简单唯一值和常规分级色优先用配套符号脚本或 ArcPy 原生 `symbology` 完成；仅在需要复杂完整符号或明确要求艺术海报配色时读取本页。

- `.stylx` 提取颜色与 CIM V3 复杂模式排查：[CIM 符号模式参考](symbology/cim-symbol-patterns.md)
- 18 套海报艺术配色完整清单与适用场景：[艺术主题目录](poster_theme/theme-catalog.md)

## 一、复制图层完整渲染器（CIM V3）

当两图层几何类型一致且分类字段结构兼容时，在工程副本中深拷贝渲染器并复读验证：

```python
import copy
import arcpy

aprx = arcpy.mp.ArcGISProject(r"<工程副本绝对路径.aprx>")
maps = [m for m in aprx.listMaps() if m.name == "<地图名>"]
if len(maps) != 1:
    raise ValueError("目标地图必须唯一")
src = [l for l in maps[0].listLayers() if l.name == "<源图层>"]
dst = [l for l in maps[0].listLayers() if l.name == "<目标图层>"]
if len(src) != 1 or len(dst) != 1:
    raise ValueError("源图层和目标图层必须唯一")

src_cim = src[0].getDefinition("V3")
dst_cim = dst[0].getDefinition("V3")
dst_cim.renderer = copy.deepcopy(src_cim.renderer)
dst[0].setDefinition(dst_cim)
if type(dst[0].getDefinition("V3").renderer) is not type(src_cim.renderer):
    raise RuntimeError("渲染器复制验证失败")
aprx.save()
```

字段缺失或几何类型不匹配时禁止强行复制。

## 二、从 `.stylx` 样式库套用完整符号

用于保留填充、描边、字符标记与复杂线型图案的唯一值渲染。通过 `scripts/symbology/apply_stylx_to_dltb.py` 执行：

```python
import importlib.util
from pathlib import Path
import arcpy

aprx = arcpy.mp.ArcGISProject(r"<工程副本绝对路径.aprx>")
script_path = Path("<skill-root>") / "scripts" / "symbology" / "apply_stylx_to_dltb.py"
spec = importlib.util.spec_from_file_location("symbology_apply", script_path)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
result = mod.apply_stylx_to_layer(
    aprx,
    stylx_path="<样式库绝对路径.stylx>",
    layer_name="<目标图层>",
    classify_field="<分类字段>",
    symbol_type="Polygon Symbol",  # 或 Line Symbol / Point Symbol
    map_name="<地图名>",
)
```

执行与验收要点：
- 符号名必须与字段值精确匹配，不猜测映射；汇报已匹配与未匹配清单，未匹配项保留默认符号且不得称为完整匹配。
- 套用前检查匹配符号引用的 `fontFamilyName`；本机缺字体时先停下提示安装字体，防止字符标记显示成方块。

## 三、海报级艺术配色主题（18 套）

仅在用户明确提出海报风、艺术风、水墨风、黑底白线、`noir`、`emerald`、`japanese_ink`、`midnight_blue` 等需求时触发；用户仅说“美观/专业”时走常规制图规范，不套艺术主题。

- **业务保护红线**：艺术主题只作用于地图背景（`bg`）及水系（`water`）、绿地（`parks`）、分级道路（`road` / `road_motorway` 至 `road_residential`）等辅助层；绝不覆盖规划地类或统计分级等承载业务含义的渲染器。
- **角色核对**：先列出图层与几何类型、推断角色及道路等级字段映射；图层含义存疑时先向用户确认再写工程。
- **执行脚本**：直接运行或导入 `scripts/poster_theme/apply_theme.py`，主题目录指向 `assets/poster_theme/themes`，向 `apply_theme_main(config_json, themes_dir, aprx, map_name="<地图名>")` 传入映射配置；任一图层失败即报错中止，不静默部分保存。
