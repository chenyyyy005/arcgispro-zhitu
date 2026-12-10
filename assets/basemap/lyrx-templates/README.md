# lyrx 模板说明

本目录提供预制的 `.lyrx` 图层文件模板,**可直接用**或**用脚本参数化生成**。

## 模板清单

| 模板 | 底图 | 需 Key | 用法 |
|------|------|--------|------|
| `tianditu_img.lyrx` | 天地图影像(球面墨卡托) | 是 | 替换 `__API_KEY__` 为天地图 tk 后拖入 Pro |
| `tianditu_vec.lyrx` | 天地图矢量(球面墨卡托) | 是 | 同上 |
| `gaode.lyrx` | 高德影像 | 否(GCJ-02偏移) | 直接拖入 Pro |
| `esri_wayback.lyrx` | Esri Wayback 历史 WMTS 示例(WB_2024_R12 / 2024-11-18) | 否 | 历史参考；实际推荐用 `load_wayback_history.py` 生成 XYZ 瓦片 `.lyrx`（避免 Pro 中 WMTS 白屏） |

## 两种使用方式

### 方式 A:直接替换占位符后用(适合天地图)

1. 复制 `tianditu_img.lyrx` 到你的工作目录
2. 用文本编辑器把 `__API_KEY__` 替换成你的天地图 Key(32位十六进制)
3. 在 ArcGIS Pro「添加图层」选择该文件,或拖入地图

### 方式 B:用脚本参数化生成(推荐,Key 不落盘到模板)

```powershell
# 天地图影像(优先读取本机环境变量 TIANDITU_KEY，不把明文写进命令历史)
$env:TIANDITU_KEY = "<你的天地图服务端Key>"
python scripts/basemap/generate_basemap_lyrx.py --basemap tianditu_img -o D:/tmp/img.lyrx

# 高德影像(无需 Key)
python scripts/basemap/generate_basemap_lyrx.py --basemap gaode_img -o D:/tmp/gaode.lyrx

# Esri Wayback 历史影像(需先查日期，默认生成稳定 XYZ 瓦片)
python scripts/basemap/list_wayback_dates.py --latest
python scripts/basemap/load_wayback_history.py --date 2024-11-18 -o D:/tmp/wayback.lyrx
```

## 安全提醒

- 模板里的 `__API_KEY__` 是**占位符**,不是真实 Key
- 你用脚本生成 / 手动替换后的 lyrx 文件会含你的真实 Key —— **这是你自己的工作文件,不要提交到 git 或分享**
- 建议在工程的 `.gitignore` 加 `*.lyrx`

## 协议

lyrx 结构提炼自 CCTool(LGPL-3.0)的 `Data/Layers/ImageLayer/*.lyrx`,见 `../lgpl-notice.txt`。
