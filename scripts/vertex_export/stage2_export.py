# -*- coding: utf-8 -*-
"""
快速版图则批量出图 —— 阶段 2：批量导出 PNG
文本1/文本2 动态文本绑定（行政区名称 XZQMC，URI 随 --layer 动态改写）-> 逐要素 setExtent -> 选中联动表格框 -> 立即取消选中 -> 缩略图查询刷新 -> exportToPNG

用法（ArcGIS Pro 内置 ArcPy 环境；后台独立执行须改写为显式工程副本）：
  stage2_export.py --layer <SRC_LAYER> --out <EXPORT_DIR>
分批（要素 >80 防超时）：
  stage2_export.py --layer <SRC_LAYER> --out <EXPORT_DIR> --row-start 81 --row-end 160

前置：stage1_config.py 自检全部通过 + **用户已确认主图**（v3.3：AI 不主动发起主图确认
——不截图回传、不代替用户判断；用户自行在 Pro 查看/补充要素后明确告知 AI 已确认；
脚本内 --confirm-passed 为该确认的落地凭证，未传即拒绝启动）。
缩略图联动与阶段 1 同口径：三层+图框全齐才启用，探测不齐自动降级继续导出（不是失败）。
"""
import argparse
import os
import re

# ===================== argparse 参数区（逻辑主体勿改） =====================
p = argparse.ArgumentParser(description='快速版图则批量出图-阶段2：批量导出PNG')
p.add_argument('--layer', required=True, help='地块面图层名（同阶段 1）')
p.add_argument('--out', required=True, help='PNG 导出目录（同阶段 1）')
p.add_argument('--layout', default='重点地块图则', help='布局名（同阶段 1）')
p.add_argument('--zoom', type=float, default=3, help='图框范围 = 要素范围 × 此值（默认 3）')
p.add_argument('--dpi', type=int, default=300, help='导出分辨率（默认 300）')
p.add_argument('--prefix', default='图斑', help='文件名前缀（默认 图斑）')
p.add_argument('--name-field', default=None, help='命名字段；缺省=自动探测（DK_BH/DKMC/JZBH/BH/MC/地块编号/地块名称），退 OID')
p.add_argument('--no-select', action='store_true', help='禁用逐要素选中联动（表格框联动需要选中，勿关）')
p.add_argument('--row-start', type=int, default=1, help='分批起始行号（1 起，要素 >80 防超时用）')
p.add_argument('--row-end', type=int, default=None, help='分批结束行号；缺省=到末尾')
p.add_argument('--no-thumb', action='store_true', help='禁用缩略图联动（探测不齐也会自动降级）')
p.add_argument('--thumb-frame', default='地图框 1', help='缩略图图框名（与阶段 1 一致：按图框反查绑定地图）')
p.add_argument('--thumb-field', default='ZLDWDM', help='地块图层直读村码字段')
p.add_argument('--xzq-field', default='XZQDM', help='XZQ 层乡镇代码字段')
p.add_argument('--village-fields', default='ZLDWDM;ZLDWDM', help='村界显示字段;红村字段')
p.add_argument('--xzq-mc-field', default='XZQMC', help='行政区名称动态文本取值字段；同时用于阶段1回填校验')
p.add_argument('--region-texts', default='文本1,文本2', help='需绑定行政区动态文本的元素名清单（逗号分隔，默认 文本1,文本2）')
p.add_argument('--thumb-pad', type=float, default=0.55, help='缩略图相机边距系数（乡镇范围×0.55，约四周各留 10 个百分点边距）')
p.add_argument('--xzq', default='XZQ', help='缩略图 XZQ 层名（v3.1 缺省固定 XZQ=阶段1构造名；除用户自定义 --thumb-map 外勿传实际名「行政区乡」）')
p.add_argument('--cjdcq', default='CJDCQ', help='缩略图 CJDCQ 层名（v3.1 缺省固定 CJDCQ；HL 副本自动按 CJDCQ_HL/<名>_HL 查找）')
p.add_argument('--confirm-passed', action='store_true',
               help='v3.2：用户已确认主图（可在主图补充要素后确认）的凭证，未传即拒绝导出')
args = p.parse_args()

if not args.confirm_passed:
    raise SystemExit('[拦截] v3.3 执行纪律：导出前须用户已确认主图效果'
                     '（用户可在主图上补充新要素）。用户确认后'
                     '再携带 --confirm-passed 重新执行本脚本。')

import arcpy

SRC_LAYER   = args.layer
EXPORT_DIR  = args.out
LAYOUT_NAME = args.layout
ZOOM_FACTOR = args.zoom
DPI         = args.dpi
PREFIX      = args.prefix
NAME_FIELD  = args.name_field
SELECT_EACH = not args.no_select
ROW_START, ROW_END = args.row_start, args.row_end
USE_THUMB   = not args.no_thumb
THUMB_FRAME = args.thumb_frame
THUMB_FIELD = args.thumb_field
XZQ_FIELD   = args.xzq_field
VILLAGE_FIELDS = args.village_fields
XZQ_MC_FIELD   = args.xzq_mc_field
REGION_TEXTS   = {s.strip().replace(' ', '') for s in args.region_texts.split(',') if s.strip()}
THUMB_CAM_PAD = args.thumb_pad
XZQ_L = (args.xzq or 'XZQ').strip()
CJ_L  = (args.cjdcq or 'CJDCQ').strip()
HL_CANDIDATES = ['CJDCQ_HL', CJ_L + '_HL']   # 红村副本层名依次探测
# ================================================================

def safe_name(s):
    return re.sub(r'[\\/:*?"<>|\s]+', '_', str(s).strip()) or 'unnamed'

aprx = arcpy.mp.ArcGISProject('CURRENT')
ws = aprx.defaultGeodatabase
arcpy.env.workspace = ws
arcpy.env.overwriteOutput = True

# ---- 定位布局/主图框（图框反查，不依赖 activeMap——配缩略图后活动视图会漂移）----
lyt = next((l for l in aprx.listLayouts() if l.name == LAYOUT_NAME), None)
if lyt is None:
    raise RuntimeError(f'布局「{LAYOUT_NAME}」不存在')
mf = None
for f in lyt.listElements('MAPFRAME_ELEMENT'):
    if any(l.name == SRC_LAYER for l in f.map.listLayers('*')):
        mf = f; break
if mf is None:
    raise RuntimeError(f'布局 {LAYOUT_NAME} 中没有绑定含「{SRC_LAYER}」图层的图框：'
                       f'先跑 stage1_config.py（阶段 1 含布局自动装配）再执行本阶段')
m = mf.map
src_lyr = next(l for l in m.listLayers('*') if l.name == SRC_LAYER)

# ---- 文本1/文本2：行政区名称动态文本绑定当前地块图层（URI 不能写死，图层名每次随 --layer 变）----
# pagx 模板里 dyn 标签的 mapMemberUri 指向建模板时的旧图层，换图层后取不到值；
# 启动时把两个文本元素的 dyn 标签 mapMemberUri/mapFrame/field 改写为当前图层，
# 静态文字（孝昌县…/人民政府）原样保留。命名元素未命中时兜底接管 field=XZQMC 的
# 表格 dyn 文本元素（防模板改名漏绑；不动其他字段的动态文本）。
region_notes = ['未找到任何可绑定的行政区名称动态文本（跳过，不影响导出）']
if XZQ_MC_FIELD in [f.name for f in arcpy.ListFields(src_lyr)]:
    src_uri = src_lyr.getDefinition('V3').uRI
    _cand = [el for el in lyt.listElements('TEXT_ELEMENT')
             if '<dyn type="table"' in (el.text or '')]
    _want = REGION_TEXTS
    _named = [el for el in _cand if el.name.replace(' ', '') in _want]
    _extra = [el for el in _cand
              if el not in _named and f'field="{XZQ_MC_FIELD}"' in (el.text or '')]
    txt_regs = _named + _extra
    if txt_regs:
        region_notes = []
        for el in txt_regs:
            def _fix_tag(mm):
                tag = mm.group(0)
                tag = re.sub(r'mapFrame="[^"]*"', lambda _: f'mapFrame="{mf.name}"', tag)
                tag = re.sub(r'mapMemberUri="[^"]*"', lambda _: f'mapMemberUri="{src_uri}"', tag)
                tag = re.sub(r'field="[^"]*"', lambda _: f'field="{XZQ_MC_FIELD}"', tag)
                return tag
            el.text = re.sub(r'<dyn\b[^>]*type="table"[^>]*/?>', _fix_tag, el.text, count=1)
            region_notes.append(f'行政区名称文本「{el.name}」已绑定 {SRC_LAYER}.{XZQ_MC_FIELD}')
else:
    region_notes = [f'地块图层无 {XZQ_MC_FIELD} 字段（阶段 1 未回填或 XZQ 层未加载？），'
                    f'文本元素保持原样']
for _n in region_notes:
    print(_n)

# ---- 缩略图联动预备（三层+图框全齐才启用；否则降级打印原因继续导出）----
lyr_xz = lyr_cjdcq = lyr_hl = None
mf1 = None
oid2cu, xz_ext = {}, {}
VF = VILLAGE_FIELDS.split(';')[0].strip()
HLF = VILLAGE_FIELDS.split(';')[1].strip()
if USE_THUMB:
    mf1 = next((f for f in lyt.listElements('MAPFRAME_ELEMENT') if f.name == THUMB_FRAME), None)
    m_thumb = mf1.map if mf1 else None
    if m_thumb is not None:
        lyr_xz    = next((l for l in m_thumb.listLayers('*') if l.name == XZQ_L), None)
        lyr_cjdcq = next((l for l in m_thumb.listLayers('*') if l.name == CJ_L), None)
        lyr_hl    = next((l for l in m_thumb.listLayers('*')
                          if l.name in HL_CANDIDATES), None)
    if not (m_thumb and lyr_xz and lyr_cjdcq and lyr_hl and mf1):
        USE_THUMB = False
        _have = [l.name for l in m_thumb.listLayers('*')] if m_thumb else []
        print(f'缩略图三层未配齐（图框绑定地图: {m_thumb.name if m_thumb else "无"}，现有图层: {_have}，'
              f'查找目标: {XZQ_L}/{CJ_L}/{HL_CANDIDATES}），本次导出不联动缩略图（其余不受影响）'
              f'——v3.1 提示：阶段 1 用实际名建图后，本阶段缩略图三层固定名 XZQ/CJDCQ/CJDCQ_HL，'
              f'勿传 --xzq/--cjdcq 实际图层名')

if USE_THUMB:
    with arcpy.da.SearchCursor(lyr_xz.dataSource, [XZQ_FIELD, 'SHAPE@']) as cur:
        for dm, g in cur:                       # 乡镇范围缓存：跨乡镇相机切换用
            if dm: xz_ext[str(dm).strip()] = g.extent
    src_flds = [f.name for f in arcpy.ListFields(src_lyr)]
    if THUMB_FIELD in src_flds:
        for oid, cu in arcpy.da.SearchCursor(src_lyr, ['OID@', THUMB_FIELD]):
            if cu: oid2cu[int(oid)] = str(cu).strip()
    else:
        arcpy.management.FeatureToPoint(src_lyr, 'DK_PTS_TMP', 'INSIDE')
        arcpy.analysis.SpatialJoin('DK_PTS_TMP', lyr_cjdcq.dataSource, 'CJDCQ_Join_TMP')
        for of, zl in arcpy.da.SearchCursor('CJDCQ_Join_TMP', ['ORIG_FID', VF]):
            if zl: oid2cu[int(of)] = str(zl).strip()
    print(f'缩略图联动就绪: 村码 {len(oid2cu)} | 乡镇 {len(xz_ext)} | 图框 {mf1.name} -> 地图 {m_thumb.name}')

# ---- 文件命名字段自动探测 ----
if NAME_FIELD is None:
    src_flds2 = [f.name for f in arcpy.ListFields(src_lyr)]
    for cand in ['DK_BH', 'DKMC', 'JZBH', 'BH', 'MC', '地块编号', '地块名称']:
        if cand in src_flds2:
            NAME_FIELD = cand
            break
    if NAME_FIELD:
        print(f'命名字段自动探测: {NAME_FIELD}')

# ---- 遍历要素导出 ----
oid_field = arcpy.Describe(src_lyr).OIDFieldName
oid_delim = arcpy.AddFieldDelimiters(src_lyr, oid_field)
fields = ['OID@', 'SHAPE@'] + ([NAME_FIELD] if NAME_FIELD else [])
with arcpy.da.SearchCursor(src_lyr, fields) as cur:
    rows = list(cur)
pad_width = max(2, len(str(len(rows))))
end = len(rows) if ROW_END is None else min(ROW_END, len(rows))
sel = list(enumerate(rows, start=1))[ROW_START - 1:end]
os.makedirs(EXPORT_DIR, exist_ok=True)
print(f'共 {len(rows)} 个要素，本批导出第 {ROW_START}-{end}（{len(sel)} 张），DPI={DPI} ZOOM={ZOOM_FACTOR} 缩略图={"联动" if USE_THUMB else "关"}')

exported = []
prev_zh = None
prev_cu = None
for i, row in sel:
    oid, geom = row[0], row[1]
    nm = row[2] if NAME_FIELD else None
    cu = oid2cu.get(int(oid), '') if USE_THUMB else ''
    ext = geom.extent
    cx, cy = (ext.XMin + ext.XMax) / 2, (ext.YMin + ext.YMax) / 2
    hw, hh = ext.width * ZOOM_FACTOR / 2, ext.height * ZOOM_FACTOR / 2
    mf.camera.setExtent(arcpy.Extent(cx - hw, cy - hh, cx + hw, cy + hh))

    # 关键顺序：选中（驱动表格框联动）-> 立即取消（否则导出图斑是选中蓝色）-> 导出
    if SELECT_EACH:
        arcpy.management.SelectLayerByAttribute(src_lyr, 'NEW_SELECTION', f'{oid_delim} = {oid}')
        arcpy.management.SelectLayerByAttribute(src_lyr, 'CLEAR_SELECTION')

    if USE_THUMB:
        zh = cu[:9]
        if zh != prev_zh:
            lyr_xz.definitionQuery    = f"{XZQ_FIELD} = '{zh}'" if zh else ""
            lyr_cjdcq.definitionQuery = f"{VF} LIKE '{zh}%'" if zh else ""    # LIKE 保全镇村界
            if zh in xz_ext:                                                  # 相机切乡镇全域（不切=白图）
                ze = xz_ext[zh]
                zcx, zcy = (ze.XMin + ze.XMax) / 2, (ze.YMin + ze.YMax) / 2
                mf1.camera.setExtent(arcpy.Extent(zcx - ze.width * THUMB_CAM_PAD,
                                                  zcy - ze.height * THUMB_CAM_PAD,
                                                  zcx + ze.width * THUMB_CAM_PAD,
                                                  zcy + ze.height * THUMB_CAM_PAD))
            prev_zh = zh
        if cu != prev_cu:
            lyr_hl.definitionQuery = f"{HLF} = '{cu}'" if cu else ""          # 红村精确匹配
            prev_cu = cu
        if not cu:
            print(f'    警告: OID {oid} 未连上村界，红村未高亮')

    label = safe_name(nm) if nm else f'OID{oid}'
    out_png = os.path.join(EXPORT_DIR, f'{PREFIX}_{i:0{pad_width}d}_{label}.png')
    lyt.exportToPNG(out_png, resolution=DPI)
    exported.append(out_png)
    print(f'  [{i}/{len(rows)}] {os.path.basename(out_png)}')

# 收尾：清选择 + 删临时表
if SELECT_EACH:
    arcpy.management.SelectLayerByAttribute(src_lyr, 'CLEAR_SELECTION')
for tmp in ['DK_PTS_TMP', 'CJDCQ_Join_TMP']:
    if arcpy.Exists(tmp):
        arcpy.management.Delete(tmp)
tail = '' if end >= len(rows) else f'（剩余 {len(rows) - end} 张：--row-start 改为 {end + 1} 再跑本脚本）'
print(f'\n完成：本批导出 {len(exported)} 张至 {EXPORT_DIR}{tail}')
