# 专题图型路由与视觉质量深化

上级入口：[SKILL.md](../SKILL.md)

先按研究问题确定图型，再按需查阅对应深层参考资料，不先选炫技效果再硬套数据：

- [图型 S# 详细规范](cartography/map-specs.md)：各图型的符号、分类断点与标注细则。
- [ArcPy 空间分析片段](cartography/arcpy-analysis-snippets.md)：IDW、KDE、热点、泰森多边形、等值线与地形分析模板。
- [草图与终稿视觉检查](cartography/cartographic-quality.md)：整页与密集局部的细粒度 QA 项。
- [Pro CIM V3 常见坑](cartography/pro-cim-gotchas.md)：比例符号、双变量、RGB 色彩与布局 CIM 避坑。

## 研究问题到图型路由

| 研究问题 | 首选图型表达 | 深读编号 |
| --- | --- | --- |
| 类别或类型空间分布 | 分类图、唯一值渲染 | S2 |
| 面单元上的标准化密度或比率 | 分级设色（先判断是否按面积或人口标准化） | S3 |
| 点或面的绝对总量 | 比例符号，必要时标准化后分级 | S4 |
| 点要素在何处聚集 | 核密度（KDE）或六边形聚合 | S5 |
| 聚集是否具统计显著性 | Gi* 热点分析 | S5 |
| 离散采样点推估连续表面 | IDW 或克里金（按样本分布和假设选择） | S6 |
| 地形起伏与连续栅格 | 拉伸或分级 + 山体阴影 + 等值线 | S7 |
| 距离邻近或缓冲区 | 缓冲区；真实可达性需用路网服务区 | S8 |
| 起讫流向或路径网络 | OD 流线、最短路径、服务区 | S9 |
| 时空演变、区域分幅或线性廊道分幅 | 统一范围与断点的系列图、格网地图系列或带状地图索引 | S10 |
| 少量重点目标解释 | 选择性标注或限量引注 | S11 |

## 版式风格与脚本选型（避免千图一面）

不要把所有成图套进同一种风格，先按交付用途和研究区长宽比选择 `scripts/core/build_editorial_layout.py --preset` 或专项脚本：

| 交付场景与图幅特征 | 推荐预设 / 入口 | 视觉特征 |
| --- | --- | --- |
| 论文插图、遥感实验、科研报告（常规比例） | `journal_a4_landscape` | 纯白纸面、顶居中黑体标题、经典度分秒经纬网刻度、框内白衬活比例尺与指北针、右侧独立图例 |
| 学术图且研究区东西扁长、图例项偏多 | `journal_bottom_legend` | 纯白纸面、上方宽幅主图带经纬网、下方 3 栏横向图例条 |
| 规划汇报、区域综合专题、展示简报 | `sidebar_a4_landscape` | 暖米白纸底、左侧满幅主图（可选 `--outer-mask` 柔雾逆掩膜）、右侧细框信息栏统一收拢标题/图例/比例尺/落款 |
| 南北狭长研究区、竖屏汇报或报告插页 | `a4_portrait` | 暖米白纸底竖版、顶部主图 + 底部紧凑信息栏 |
| 多框层级区位联图 / 折点图则 / 城市海报 | `scripts/location/`、`vertex_export/`、`poster_theme/` | 按专项工作流独立装配 |

- **中文版式意图直译表（禁止手写 `changePageSize` 手工挪元素）**：
  - 「图在左、图例在右」→ 直接传 `--legend-pos right`（学术经纬网选 `--preset journal_a4_landscape`，杂志侧栏选 `--preset sidebar_a4_landscape`）
  - 「图在上、图例在下」→ 直接传 `--legend-pos bottom`（学术底栏多栏图例选 `--preset journal_bottom_legend`，杂志竖版选 `--preset a4_portrait`）
  - 「换 16:9 宽屏 / A3 / 竖版 / 自定义毫米画幅」→ 直接传 `--page-size 16x9|a3|a3_portrait|180x128` + `--overwrite-layout`，脚本自动按画幅参数化重算全部防重叠坐标。
- 高频空间前处理（CSV 转点、密集路网 SQL 提纯、DEM 投影山影、Excel/CSV 挂接、城际 OD 矩阵去重分档建线）统一走 `scripts/core/prep_layers.py`（`csv-points` / `extract` / `hillshade` / `table-join` / `od-lines`）。
- 矢量单符号配色、空心描边、面/线双层外框（`--casing`，线要素自动开启 `CIMSymbolLayerDrawing`）、图层顺序与自动投影走 `scripts/symbology/vector_symbols.py`；矢量 S3 统计分级设色走 `scripts/symbology/classify_vector.py`（锁定 `normalizationType='Nothing'` 与 `valueExpressionInfo=None` 防空心白图）；栅格分级、连续拉伸与离散地类唯一值配色走 `scripts/symbology/classify_raster.py --mode classify|stretch|unique`（`unique` 模式只保留声明地类，杜绝裸数字编码漏进图例），零手写 CIM V3。**注意**：对图层使用 `--rename` 改名后，后续 `build_editorial_layout.py` 的 `--focus-layer`、`--legend-include`、`--legend-order` 须传改后的新图层名。
- 草图迭代重建版面直接给 `build_editorial_layout.py` 加 `--overwrite-layout`；指北针默认 `--north-corner auto` 自动避开研究区主体落到留白角；默认自动清除 `Blank.aprx` 模板残留的 `Topographic` 底图（需要保留时加 `--keep-basemap`）；`--outer-mask` 在学术预设下自动用纯白柔雾、杂志预设用暖米白柔雾；可用 `--margin-ratio` 微调自动比例尺留白、`--label-where` 按 SQL 筛选标注（不挖面洞）、`--accent-color` 在同系列多图间切换主题强调色（保持画布与主图框完全对齐）。

## 视觉层级与执行提醒

- 专题主体层占据最高视觉对比度并靠近页面视觉中心（略高于几何中心）；行政边界、底图与背景上下文降低饱和度和线宽，必要时以晕渲、阴影或羽化增强图底分离。
- 先锁定版幅、方向、地图框范围、参考比例尺与视觉平衡，再放置辅助要素；参考资料里的旧工具名仅表示分析能力，实际执行一律通过当前 ArcPy 或结构化工具在工程副本中完成。
- 导出优先使用 `scripts/core/export_layout.py`：草图预检用 `100–150 dpi`（可加 `--allow-overflow` 便于排查溢出），屏显/汇报用 `150–300 dpi` PNG，需矢量编辑或正式排版优先导出嵌字体 PDF，印刷/期刊按目标要求导出 `300–600 dpi` TIF/PNG（大幅展板可取 `150–200 dpi`）。
