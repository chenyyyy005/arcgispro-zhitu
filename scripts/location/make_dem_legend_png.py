#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_dem_legend_png.py —— location-map skill：DEM 高程图例 PNG 生成（v5.2）

背景：QWT3_DEM 是分级设色×山影相乘的 3 波段 RGB 栅格，Pro 原生图例读不出
高程-颜色映射；本脚本把 relief_dem.py 写入 .legend.json 的分级(breaks_inner)
与颜色(colors)渲染成一张**白底 PNG**（纯 Pillow 绘制，不经布局元素），
用户导入布局当图片元素摆好位置后存回模板，后续换村庄只需重跑本脚本——
图片元素按文件路径自动引用，PNG 原路径覆盖即整版更新，模板占位永不动。

用法：
  "<arcgispro-py3>/python.exe" scripts/location/make_dem_legend_png.py --out <工作目录>/dem_legend.png

设计（250x330px，300dpi ≈ 21.2x28mm 放置尺寸）：
  - 白底，顶部标题「高程 (m)」，其下按上开下闭分档色块行（大值在上）：
    "> 60" / "50–60" / "40–50" / "30–40" / "≤ 30"
  - 色块 40px 见方 + 文字 7.5pt（75px 字高），档数任意（跟 --classes）
  - 幂等：纯文件生成，覆盖写；颜色/断点从 默认GDB/QWT3_DEM.legend.json 读
    （--legend 可指定），重渲 DEM 后重跑一次即可刷新图例。

字体：优先微软雅黑/黑体/宋体（environ 无 Pillow 时降级 PIL 默认字体并 WARN）。
"""
import argparse
import json
import os
import sys


def fail(msg):
    print("[FAIL] " + msg)
    sys.exit(2)


def main():
    ap = argparse.ArgumentParser(description="生成 DEM 高程图例 PNG（白底）")
    ap.add_argument("--legend", default=None, help="QWT3_DEM.legend.json 路径")
    ap.add_argument("--out", default=None, help="输出 PNG 路径（默认 工程目录/exports/dem_legend.png）")
    ap.add_argument("--title", default="高程 (m)")
    ap.add_argument("--width", type=int, default=250, help="图例宽 px（所有版面指标按宽等比缩放）")
    ap.add_argument("--dpi", type=int, default=300, help="目标放置 DPI（默认 300）")
    args = ap.parse_args()

    if args.width <= 0:
        ap.error("--width 必须为正整数")
    if args.dpi <= 0:
        ap.error("--dpi 必须为正整数")

    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        fail("Pro 内置 Python 缺 Pillow（Pro 3.x 默认自带；若报缺请换 interpreter=system）")

    import arcpy
    aprx = arcpy.mp.ArcGISProject("CURRENT")

    legend = args.legend or os.path.join(aprx.defaultGeodatabase, "QWT3_DEM.legend.json")
    if not os.path.exists(legend):
        fail("找不到 %s——先跑 relief_dem.py 再生成图例" % legend)
    with open(legend, encoding="utf-8") as f:
        lg = json.load(f)
    breaks = list(lg["breaks_inner"])
    colors = list(lg["colors"])
    if len(colors) != len(breaks) + 1:
        fail("legend.json 数据异常：colors=%d breaks=%d（应为 breaks+1）" % (len(colors), len(breaks)))
    n = len(colors)

    labels = []
    for i in range(n):
        if i == 0:
            labels.append(f"≤ {breaks[0]:g}")
        elif i == n - 1:
            labels.append(f"> {breaks[-1]:g}")
        else:
            labels.append(f"{breaks[i - 1]:g}–{breaks[i]:g}")

    # ---------- 版面（px，按 --width 相对基准 250px 等比缩放） ----------
    W = args.width
    scale = W / 250.0
    margin = max(6, round(18 * scale))
    title_h = max(20, round(52 * scale))
    sw = max(14, round(40 * scale))            # 色块边长
    row_h = max(20, round(56 * scale))         # 行高
    title_font_px = max(12, round(34 * scale))
    body_font_px = max(10, round(30 * scale))
    outline_w = max(1, round(2 * scale))
    pad_x = max(6, round(16 * scale))
    title_y = max(4, round(14 * scale))
    sw_y_off = max(2, round(8 * scale))
    txt_y_off = max(3, round(10 * scale))
    H = title_h + row_h * n + margin
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)

    # 字体：雅黑粗体/雅黑/黑体 逐个尝试（标题与正文同一族）
    font_dir = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    title_font = body_font = None
    for name in ("msyhbd.ttc", "msyh.ttc", "simhei.ttf"):
        p = os.path.join(font_dir, name)
        if not os.path.exists(p):
            continue
        try:
            title_font = ImageFont.truetype(p, title_font_px)
            body_font = ImageFont.truetype(p, body_font_px)
            break
        except Exception:
            continue
    if title_font is None:
        title_font = body_font = ImageFont.load_default()
        print("  [WARN] 未找到中文字体，标题可能乱码——检查 %s" % font_dir)

    # 标题（水平居中）
    tw = d.textlength(args.title, font=title_font)
    d.text(((W - tw) / 2, title_y), args.title, fill=(0, 0, 0), font=title_font)
    # 行：色块 + 区间文字（大值在上）
    for i in range(n):
        y = title_h + row_h * (n - 1 - i)
        d.rectangle(
            [margin, y + sw_y_off, margin + sw, y + sw_y_off + sw],
            fill=colors[i],
            outline=(0, 0, 0),
            width=outline_w,
        )
        d.text((margin + sw + pad_x, y + txt_y_off), labels[i], fill=(0, 0, 0), font=body_font)

    out = args.out or os.path.join(os.path.dirname(aprx.filePath), "exports", "dem_legend.png")
    out_dir = os.path.dirname(os.path.abspath(out))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    img.save(out, "PNG", dpi=(args.dpi, args.dpi))
    print("WROTE %s  (%dx%d px, %ddpi≈%.1fx%.1f mm, %d 档)" % (
        out, W, H, args.dpi, W * 25.4 / args.dpi, H * 25.4 / args.dpi, n))
    print("[OK] 图例 PNG 完成——导入布局定位后存回模板，后续只重跑本脚本覆盖此文件即可")


if __name__ == "__main__":
    main()
