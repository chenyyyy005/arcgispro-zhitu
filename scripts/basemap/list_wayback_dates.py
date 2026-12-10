# -*- coding: utf-8 -*-
"""
list_wayback_dates.py - 拉 Esri World Imagery Wayback 历史影像时间点列表

Esri Wayback 是全球公开的卫星影像服务,无需 API Key,有数百个历史时间点。
本脚本从 WMTS Capabilities XML 解析所有可用时间点,按年分组输出,供用户选择后
用 load_wayback_history.py 加载。

来源:CCTool AddHistoryMap.xaml.cs 的 ParseReleases 方法,用 Python 重新实现。
(用 xml.etree.ElementTree 替代 LINQ,处理 XML 命名空间更稳)

用法:
    python list_wayback_dates.py                          # 列出全部(按年分组)
    python list_wayback_dates.py --year 2024              # 只列 2024 年
    python list_wayback_dates.py --latest                 # 只看最新一期
    python list_wayback_dates.py --refresh                # 强制刷新(忽略缓存)
    python list_wayback_dates.py --json out.json          # 导出为 JSON
"""
import argparse
import json
import os
import sys
import urllib.request
import urllib.error
from datetime import datetime
from xml.etree import ElementTree as ET

# ============ CONFIG(可改)============
WAYBACK_CAPABILITIES_URL = "https://wayback-a.maptiles.arcgis.com/arcgis/rest/services/World_Imagery/MapServer/WMTS/1.0.0/WMTSCapabilities.xml"
CACHE_DIR = os.path.join(os.path.expanduser("~"), ".arcgis_wayback_cache")
CACHE_FILE = os.path.join(CACHE_DIR, "wayback-wmts-capabilities.xml")
CACHE_HOURS = 8            # 缓存有效期(小时)
HTTP_TIMEOUT = 30          # HTTP 超时秒
USER_AGENT = "ArcGIS-Wayback-Client/1.0"
DATE_FORMAT = "%Y-%m-%d"
# =====================================


def fetch_capabilities(force_refresh=False, cache_hours=CACHE_HOURS, timeout=HTTP_TIMEOUT):
    """获取 WMTS Capabilities XML(带本地缓存)。返回 (xml_text, source_label)。"""
    os.makedirs(CACHE_DIR, exist_ok=True)

    # 1. 尝试缓存(< cache_hours 小时)
    if not force_refresh and cache_hours > 0 and os.path.exists(CACHE_FILE):
        mtime = datetime.fromtimestamp(os.path.getmtime(CACHE_FILE))
        age = (datetime.now() - mtime).total_seconds() / 3600
        if age < cache_hours:
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return f.read(), "本地缓存({})".format(mtime.strftime("%Y-%m-%d %H:%M"))

    # 2. 在线拉取
    try:
        req = urllib.request.Request(
            WAYBACK_CAPABILITIES_URL,
            headers={"User-Agent": USER_AGENT},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            xml_text = resp.read().decode("utf-8")
        with open(CACHE_FILE, "w", encoding="utf-8") as f:
            f.write(xml_text)
        return xml_text, "官方在线服务(wayback-a.maptiles.arcgis.com)"
    except Exception as e:
        # 在线失败,退回缓存(哪怕过期)
        if os.path.exists(CACHE_FILE):
            mtime = datetime.fromtimestamp(os.path.getmtime(CACHE_FILE))
            with open(CACHE_FILE, "r", encoding="utf-8") as f:
                return f.read(), "本地缓存[已过期 {}]".format(mtime.strftime("%Y-%m-%d %H:%M"))
        raise RuntimeError("无法获取 WMTS Capabilities,且无本地缓存。原因:{}".format(e))


def local_name(elem):
    """去掉 XML 命名空间前缀,返回 localName(等价于 C# 的 elem.Name.LocalName)。"""
    tag = elem.tag
    return tag.split("}")[-1] if "}" in tag else tag


def find_child_text(elem, name):
    """在直接子节点里找 localName==name 的元素,返回其文本(去空白)。找不到返回空串。"""
    for child in elem:
        if local_name(child) == name:
            return (child.text or "").strip()
    return ""


def find_child_attr(elem, name, attr):
    """在直接子节点里找 localName==name 的元素,返回其指定属性值。找不到返回空串。"""
    for child in elem:
        if local_name(child) == name:
            return child.get(attr, "") or ""
    return ""


def parse_releases(xml_text):
    """解析 WMTS Capabilities XML,提取所有 Wayback 历史影像时间点。
    返回 list of dict,按日期降序,首个标记 is_latest=True。
    """
    root = ET.fromstring(xml_text)
    releases = []

    for layer_elem in root.iter():
        if local_name(layer_elem) != "Layer":
            continue

        identifier = find_child_text(layer_elem, "Identifier")
        title = find_child_text(layer_elem, "Title")
        tile_template = find_child_attr(layer_elem, "ResourceURL", "template")

        # 只要 WB_ 开头的图层(Wayback 批次),过滤掉主图层 World_Imagery
        if not identifier or not identifier.upper().startswith("WB_"):
            continue
        if not title:
            continue

        # 从 Title 提取日期(形如 "World_Imagery (Wayback 2024-11-18)")
        date_str = ""
        # 查找 "Wayback YYYY-MM-DD" 模式
        import re
        m = re.search(r"Wayback\s(\d{4}-\d{2}-\d{2})", title)
        if not m:
            continue
        date_str = m.group(1)
        try:
            release_date = datetime.strptime(date_str, DATE_FORMAT)
        except ValueError:
            continue

        releases.append({
            "identifier": identifier,
            "title": title,
            "date": date_str,
            "year": release_date.year,
            "tile_template": tile_template or "",
            "is_latest": False,
        })

    # 按日期降序,再按 identifier 降序(同日多批次时)
    releases.sort(key=lambda r: (r["date"], r["identifier"]), reverse=True)
    if releases:
        releases[0]["is_latest"] = True

    return releases


def group_by_year(releases):
    """按年分组(降序)。返回 list of (year, [releases])。"""
    groups = {}
    for r in releases:
        groups.setdefault(r["year"], []).append(r)
    return sorted(groups.items(), key=lambda x: x[0], reverse=True)


def print_releases(releases, year_filter=None, latest_only=False, source_label=""):
    """人类可读打印。"""
    print("=" * 60)
    print("Esri World Imagery Wayback 历史影像时间点")
    if source_label:
        print("数据来源:{}".format(source_label))
    print("=" * 60)

    if not releases:
        print("[!] 未解析到任何历史影像时间点。")
        print("    可能原因:Esri 服务不可达 / XML 结构变更。")
        return

    if latest_only:
        latest = releases[0]
        print("\n[最新一期]")
        print("  日期:{}".format(latest["date"]))
        print("  标识:{} ({})".format(latest["identifier"], latest["title"]))
        if latest["tile_template"]:
            print("  瓦片模板:{}".format(latest["tile_template"]))
        print("\n用以下命令加载:")
        print("  python load_wayback_history.py --date {}".format(latest["date"]))
        return

    year_groups = group_by_year(releases)
    print("共 {} 期 / {} 年\n".format(len(releases), len(year_groups)))

    for year, items in year_groups:
        if year_filter and year != year_filter:
            continue
        badge = " (含最新)" if items[0]["is_latest"] else ""
        print("--- {} 年({} 期){} ---".format(year, len(items), badge))
        for r in items:
            mark = "*" if r["is_latest"] else " "
            print("  {} {} | {}".format(mark, r["date"], r["identifier"]))
        print()

    print("加载命令示例:")
    print("  python load_wayback_history.py --date 2024-01-01")


def main():
    parser = argparse.ArgumentParser(
        description="拉 Esri World Imagery Wayback 历史影像时间点列表"
    )
    parser.add_argument("--year", type=int, help="只列指定年份(如 2024)")
    parser.add_argument("--latest", action="store_true", help="只看最新一期")
    parser.add_argument("--refresh", action="store_true", help="强制刷新缓存(忽略本地缓存有效期)")
    parser.add_argument("--cache-hours", type=float, default=CACHE_HOURS, help="本地缓存有效期(小时，默认 8)")
    parser.add_argument("--timeout", type=int, default=HTTP_TIMEOUT, help="HTTP 请求超时秒数(默认 30)")
    parser.add_argument("--json", metavar="PATH", help="导出为 JSON 文件(供程序读取)")
    args = parser.parse_args()

    try:
        xml_text, source_label = fetch_capabilities(
            force_refresh=args.refresh,
            cache_hours=args.cache_hours,
            timeout=args.timeout,
        )
        releases = parse_releases(xml_text)

        if not releases:
            print("[!] 未解析到任何历史影像时间点。", file=sys.stderr)
            sys.exit(1)

        # 导出 JSON
        if args.json:
            payload = {
                "source": source_label,
                "total": len(releases),
                "latest": releases[0] if releases else None,
                "releases": releases,
            }
            out_dir = os.path.dirname(os.path.abspath(args.json))
            if out_dir:
                os.makedirs(out_dir, exist_ok=True)
            with open(args.json, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False, indent=2)
            print("[OK] 已导出 {} 期到 {}".format(len(releases), args.json))

        # 打印
        print_releases(releases, year_filter=args.year, latest_only=args.latest, source_label=source_label)

    except Exception as e:
        print("[ERROR] {}".format(e), file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
