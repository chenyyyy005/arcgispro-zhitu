# 各平台 API Key 申请方法

> **安全红线**:本 skill 包内绝不硬编码任何真实 Key。所有需 Key 的底图,优先通过本机环境变量（`TIANDITU_KEY` / `MAPBOX_ACCESS_TOKEN` / `AMAP_KEY`）传入，避免把真实 Key 贴进聊天或命令行历史；`--key` 仅作显式覆盖保留。脚本生成的 lyrx 文件留在用户工作目录，skill 包内模板一律用 `__API_KEY__` 占位符。

---

## 一、天地图 Key(免费,最常用)

天地图是国家地理信息公共服务平台,国土规划用得最多。

### 申请步骤

1. 访问 `https://www.tianditu.gov.cn`,右上角注册账号(个人/企业均可,手机号验证)
2. 登录后进入「控制台」→「应用管理」→「创建新应用」
3. 填写应用信息:
   - 应用名:随意(如「ArcGIS Pro 底图加载」)
   - 应用类型:**必须选「服务器端」**（ArcGIS Pro 桌面直连不带浏览器 Referer，浏览器端 Key 会返回 HTTP 403 / 错误码 `301012`）
   - 域名/IP:按控制台要求留空或配置当前出口 IP
4. 创建后获得 `tk`(32 位十六进制字符串),形如 `a1b2c3d4e5f67890a1b2c3d4e5f67890`(示例,非真实Key)
5. Key 即时生效,可用于所有天地图服务(img/vec/ter/cia/cva/cva 等)

### 配额

- 个人免费版:默认每日访问上限较低(具体看官网公告),适合个人开发/测试
- 企业版:需认证,配额更高
- 超配额后当天该 Key 返回空白瓦片,次日恢复

### 用法

```powershell
$env:TIANDITU_KEY = "<你的天地图服务端tk>"
py -3 scripts/basemap/generate_basemap_lyrx.py --basemap tianditu_img -o <工作目录>/img.lyrx
```

---

## 二、高德 Key(瓦片直连实际不强校验,但合规应配)

### 申请步骤

1. 访问 `https://lbs.amap.com`,注册高德开放平台账号
2. 进入「控制台」→「应用管理」→「我的应用」→「创建新应用」
3. 选择应用类型「Web 端(JS API)」或「Web 服务」
4. 获得 Key(32 位字符串)
5. **注**:高德的瓦片直连 URL(`webst0X.is.autonavi.com/appmaptile`)实际**不强制校验 Key**,可裸连。但合规使用应配 Key,且高德可能随时收紧策略

### 配额

- 个人开发者:每日一定免费额度,超出需认证升级
- 瓦片服务无独立配额统计,属"灰色使用"

### 用法

高德底图默认 `generate_basemap_lyrx.py --basemap gaode_img` **不传 Key** 也能用（裸连）；合规场景优先通过环境变量传入：
```powershell
$env:AMAP_KEY = "<你的高德Key>"
py -3 scripts/basemap/generate_basemap_lyrx.py --basemap gaode_img -o <工作目录>/gaode.lyrx
```

---

## 三、MapBox Access Token(免费层有限额)

### 申请步骤

1. 访问 `https://www.mapbox.com`,注册账号(需邮箱验证)
2. 登录后进入「Account」→「Access tokens」
3. 点「Create a token」:
   - Name:随意
   - Scopes:勾选 `styles:read`、`tiles:read`(瓦片访问必需)
   - URL restrictions:可限制特定域名(本地用可留空)
4. 获得 token(以 `pk.` 开头,形如 `pk.<你的token>`,一长串字符)

### 配额

- 免费层:每月 50,000 次瓦片请求(轻量使用足够,重度商用需付费)
- 超额:服务返回 429 错误,瓦片加载失败

### 用法

```powershell
$env:MAPBOX_ACCESS_TOKEN = "pk.<你的token>"
py -3 scripts/basemap/generate_basemap_lyrx.py --basemap mapbox_img -o <工作目录>/mapbox.lyrx
```

**注**:token 较长且含特殊字符,命令行传入时建议加引号。

---

## 四、星图地球 Key(商业服务)

### 申请步骤

1. 访问星图地球官方平台(搜索"星图地球开放平台")
2. 注册企业账号(通常需企业认证)
3. 创建应用获取 Key
4. **注**:星图地球的瓦片服务 URL 各版本不一,CCTool 的 lyrx 是 VectorTile 样式(非标准 XYZ),建议用户从其控制台获取完整 URL 后用 `--custom-url` 模式生成

---

## 五、Key 安全注意事项

1. **绝不把 Key 提交到 git**:本 skill 包已用占位符,用户生成的 lyrx 文件若含 Key,**不要提交到版本库**。建议在 `.gitignore` 加 `*.lyrx`
2. **Key 泄露后果**:他人可盗用你的配额,导致当天服务不可用;商业 Key 泄露可能产生费用
3. **定期轮换**:各平台控制台支持删除旧 Key、创建新 Key,建议定期更换
4. **服务端代理**(高级):高频访问时,自建服务端代理转发瓦片请求(Key 藏在服务端,前端只见代理 URL),避免 Key 暴露到客户端 lyrx

---

## 六、无需 Key 的服务(优先用)

以下 Esri 公开服务**无需任何 Key**,全球可用,是本 skill 最稳妥的能力:

| 服务 | URL / 方式 | 用途 |
|------|-----|------|
| World Imagery Wayback | 由 `scripts/basemap/load_wayback_history.py` 生成默认 XYZ 瓦片 `.lyrx`（仅从 `WMTSCapabilities.xml` 读取时间点，不推荐直接用易在 Pro 白屏的 WMTS 连接） | 历史卫星影像(数百时间点) |
| World Ocean Base | `https://server.arcgisonline.com/ArcGIS/rest/services/Ocean/World_Ocean_Base/MapServer/tile/{level}/{row}/{col}`（用 `server.` 子域，避开国内 SSL 易失败的 `services.`） | 海洋底图 |
| World Hillshade | `https://server.arcgisonline.com/ArcGIS/rest/services/Elevation/World_Hillshade/MapServer/tile/{level}/{row}/{col}`（用 `server.` 子域） | 地形阴影 |

**推荐**:无 Key 场景优先使用上述官方 Esri 服务（Wayback 历史影像、实时影像、海洋与山影），稳定性最佳；脚本中另保留非官方 `google_img` 镜像预设，仅作备选且不保证长期可用。
