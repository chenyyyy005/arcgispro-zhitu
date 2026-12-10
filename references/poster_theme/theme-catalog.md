# map-poster-theme 主题目录

18 套艺术化主题配色，源自 maptoposter 项目。每套主题包含 7 个语义角色的颜色：
背景(bg)、水系(water)、绿地(parks)、道路 5 档(road_motorway -> road_residential)、道路默认色(road_default)。

## 主题速查表

| 主题名 | 名称 | 观感 | 背景 | 水系 | 绿地 | 主干道 | 支路 |
|--------|------|------|------|------|------|--------|------|
| autumn | Autumn | 焦橙深红金黄，秋色 | #FBF7F0 | #D8CFC0 | #E8E0D0 | #8B2500 | #E8C888 |
| blueprint | Blueprint | 经典建筑蓝图，技术蓝 | #1A3A5C | #0F2840 | #1E4570 | #E8F4FF | #5A96C0 |
| contrast_zones | Contrast Zones | 强对比，都市密度 | #FFFFFF | #B0B0B0 | #ECECEC | #000000 | #5A5A5A |
| copper_patina | Copper Patina | 氧化铜绿，工业风 | #E8F0F0 | #C0D8D8 | #D8E8E0 | #B87333 | #A8CCCC |
| emerald | Emerald City | 翠绿薄荷，森林城市 | #062C22 | #0D4536 | #0F523E | #4ADEB0 | #155C46 |
| feature_based | Feature-Based Shading | 按道路类型分层阴影 | #FFFFFF | #C0C0C0 | #F0F0F0 | #0A0A0A | #4A4A4A |
| forest | Forest | 深绿鼠尾草，有机植物 | #F0F4F0 | #B8D4D4 | #D4E8D4 | #2D4A3E | #A0C8B0 |
| gradient_roads | Gradient Roads | 中心到边缘平滑渐变 | #FFFFFF | #D5D5D5 | #EFEFEF | #050505 | #555555 |
| japanese_ink | Japanese Ink | 传统水墨，极简红点缀 | #FAF8F5 | #E8E4E0 | #F0EDE8 | #8B2500 | #B8B8B8 |
| midnight_blue | Midnight Blue | 深海军蓝背景，金铜道路 | #0A1628 | #061020 | #0F2235 | #D4AF37 | #6B5B4F |
| monochrome_blue | Monochrome Blue | 单色蓝家族，商务清爽 | #F5F8FA | #D0E0F0 | #E0EAF2 | #1A3A5C | #A8C4E0 |
| neon_cyberpunk | Neon Cyberpunk | 暗背景电光粉青，赛博 | #0D0D1A | #0A0A15 | #151525 | #FF00FF | #006870 |
| noir | Noir | 纯黑背景白灰道路，极简 | #000000 | #0A0A0A | #111111 | #FFFFFF | #505050 |
| ocean | Ocean | 蓝绿色系，沿海港口 | #F0F8FA | #B8D8E8 | #D8EAE8 | #1A5F7A | #A0D0E0 |
| pastel_dream | Pastel Dream | 柔和粉彩，灰蓝灰紫 | #FAF7F2 | #D4E4ED | #E8EDE4 | #7B8794 | #D8D2D8 |
| sunset | Sunset | 日落橙粉，柔和蜜桃 | #FDF5F0 | #F0D8D0 | #F8E8E0 | #C45C3E | #F5D0C8 |
| terracotta | Terracotta | 地中海陶土，焦橙 | #F5EDE4 | #A8C4C4 | #E8E0D0 | #A0522D | #E5C4B0 |
| warm_beige | Warm Beige | 暖中性色，复古棕褐 | #F5F0E8 | #DDD5C8 | #E8E4D8 | #8B7355 | #D9CFC2 |

## 主题选择建议

### 按背景色调

- **深色背景（海报感最强）**：noir（纯黑白线）、midnight_blue（海军蓝金）、emerald（深翠绿）、blueprint（深蓝图）、neon_cyberpunk（暗黑霓虹）
- **浅色背景（清新/商务）**：warm_beige（复古棕褐）、pastel_dream（柔和粉彩）、monochrome_blue（单色蓝）、ocean（海洋蓝）、forest（森林绿）
- **白色背景（经典地图）**：contrast_zones、feature_based、gradient_roads（三者键结构相同，仅灰度梯度不同）

### 按城市/场景特征

- **网格型现代都市（纽约/芝加哥）**：noir、contrast_zones
- **亚洲城市（东京/北京）**：japanese_ink（水墨风，[推荐]）
- **绿色生态城市（西雅图/波特兰）**：emerald、forest
- **沿海港口城市**：ocean、midnight_blue
- **欧洲古城（巴黎/罗马）**：warm_beige、terracotta
- **运河城市（威尼斯/阿姆斯特丹）**：blueprint
- **夜景大都市**：neon_cyberpunk
- **温带城市秋景**：autumn
- **工业城市**：copper_patina
- **西海岸日落**：sunset

### 按风格倾向

- 极简/画廊风：noir
- 传统艺术：japanese_ink
- 技术感：blueprint、monochrome_blue
- 梦幻柔和：pastel_dream、sunset
- 复古怀旧：warm_beige、autumn
- 赛博朋克：neon_cyberpunk

## 道路 5 档颜色速查

每套主题的道路按等级分 5 档，主干道(road_motorway)最醒目，支路(road_residential)最暗淡，
中间 3 档(road_primary/road_secondary/road_tertiary)递减。读取具体主题 JSON
（`assets/poster_theme/themes/<主题名>.json`）可看全部档位的完整颜色。

灰阶变体（contrast_zones / feature_based / gradient_roads）的颜色键结构与标准主题完全相同，
仅灰度梯度策略不同。
