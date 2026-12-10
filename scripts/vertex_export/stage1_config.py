# -*- coding: utf-8 -*-
"""
快速版图则批量出图 —— 阶段 1：配置 + 自检
布局自动装配（v3.1 严格顺序：先建/复用「主图区域」「缩略图」两地图并硬对齐坐标系+固化渲染，
后绑定图框；模板占位地图一律不复用，绑定后清理全破损残留）-> 行政区名称回填（XZQ 空间连接，可降级）
-> 折点转点 -> X/Y 三行标注（无背景三点牵引线 + 面障碍 + 无符号）-> 表格框绑定 -> 缩略图三层 -> round-trip 自检

用法（ArcGIS Pro 内置 ArcPy 环境；后台独立执行须改写为显式工程副本）：
  stage1_config.py --layer <SRC_LAYER> --out <EXPORT_DIR>
  stage1_config.py --layer <SRC_LAYER> --data <要素类绝对路径> --out <EXPORT_DIR>   # 工程未加载图层时

前置：已在工程副本中通过 `aprx.importDocument("<本地自备重点地块图则.pagx>")` 导入布局模板（无需用户手动重定向数据源——装配段自动接管）。
自检全部通过后先向用户确认主图效果（用户可在主图上补充要素），确认后携带
--confirm-passed 执行 stage2_export.py（stage2 未传该凭证会拒绝启动）。
"""
import argparse
import os
import re

# ===================== argparse 参数区（逻辑主体勿改） =====================
p = argparse.ArgumentParser(description='快速版图则批量出图-阶段1：布局装配+配置+自检')
p.add_argument('--layer', required=True, help='地块面图层名（工程已有则复用；没有则须配 --data 自动加载）')
p.add_argument('--out', required=True, help='PNG 导出目录')
p.add_argument('--layout', default='重点地块图则', help='布局名（由本地自备图则 .pagx 导入生成，或通过 --layout 指定）')
p.add_argument('--data', default=None, help='地块要素类绝对路径（工程无 --layer 图层时必填，脚本自动建图加载）')
p.add_argument('--xzq', default=None, help='XZQ 行政区乡面图层名（启用缩略图联动时必填；--no-thumb 时可选）')
p.add_argument('--cjdcq', default=None, help='CJDCQ 行政区村面图层名（启用缩略图联动时必填；--no-thumb 时可选）')
p.add_argument('--yjybnt', default=None, help='永久基本农田图层名（容缺：在则按固化符号渲染，缺则跳过）')
p.add_argument('--czkfbj', default=None, help='城镇开发边界图层名（容缺：同上）')
p.add_argument('--map', dest='map_name', default='主图区域', help='主地图名（v3.0 默认「主图区域」；同名复用否则新建，坐标系自动对齐地块 SR）')
p.add_argument('--frame', default='地图框', help='主图框元素名（pagx 默认名）')
p.add_argument('--thumb-map', dest='thumb_map', default='缩略图', help='缩略图地图名（v3.0 默认「缩略图」；由 --xzq/--cjdcq 构造 XZQ/CJDCQ/CJDCQ_HL 三层）')
p.add_argument('--no-context', action='store_true', help='不自动补齐 pagx 模板配套图层（城镇开发边界/永久基本农田/DLTB/XZQ/CJDCQ）')
p.add_argument('--context-layers', default='CZKFBJ,YJJBNTBHTB,DLTB,XZQ,CJDCQ', help='配套图层 dataset 清单（逗号分隔，按 pagx 模板主地图组合）')
p.add_argument('--tf', dest='tf', default='表格框', help='布局中表格框元素名（pagx 默认名，按实际改）')
p.add_argument('--tf-fields', default=None, help='表格列字段，逗号分隔；缺省=自动取图层前 --max-tf-fields 个属性字段')
p.add_argument('--max-tf-fields', type=int, default=8, help='未指定 --tf-fields 时自动选取的最大属性列数（默认 8）')
p.add_argument('--offset-pt', type=float, default=25.0, help='拐点坐标标注牵引线偏移距离（磅，默认 25）')
p.add_argument('--coord-decimals', type=int, default=3, help='拐点 X/Y 坐标标注小数位数（默认 3）')
p.add_argument('--no-thumb', action='store_true', help='禁用缩略图联动（缺三层时也会自动降级跳过）')
p.add_argument('--thumb-frame', default='地图框 1', help='缩略图图框名：按图框反查其绑定地图（勿改成主图框名）')
p.add_argument('--thumb-field', default='ZLDWDM', help='地块图层直读村码字段')
p.add_argument('--xzq-field', default='XZQDM', help='XZQ 层乡镇代码字段')
p.add_argument('--village-fields', default='ZLDWDM;ZLDWDM', help='村界显示字段;红村字段（同名可省）')
p.add_argument('--xzq-mc-field', default='XZQMC', help='行政区名称回填：XZQ 层名称字段（缺 XZQ 层自动降级跳过）')
args = p.parse_args()

if not args.no_thumb and (not args.xzq or not args.cjdcq):
    p.error('启用缩略图联动时必须提供 --xzq 和 --cjdcq（如不需要缩略图请传 --no-thumb）')
if args.coord_decimals < 0:
    p.error('--coord-decimals 必须为非负整数')
if args.max_tf_fields <= 0:
    p.error('--max-tf-fields 必须为正整数')

import arcpy
import arcpy.cim as _cim

SRC_LAYER   = args.layer
EXPORT_DIR  = args.out
LAYOUT_NAME = args.layout
DATA_PATH   = args.data
MAP_NAME    = args.map_name
FRAME_NAME  = args.frame
THUMB_MAP   = args.thumb_map
CONTEXT     = not args.no_context
CONTEXT_LIST = args.context_layers
TF_NAME     = args.tf
TF_FIELDS   = [s.strip() for s in args.tf_fields.split(',')] if args.tf_fields else None
MAX_TF_FIELDS = args.max_tf_fields
USE_THUMB   = not args.no_thumb
THUMB_FRAME = args.thumb_frame
THUMB_FIELD = args.thumb_field
XZQ_FIELD   = args.xzq_field
VILLAGE_FIELDS = args.village_fields
XZQ_MC_FIELD   = args.xzq_mc_field
XZQ_NAME       = args.xzq        # 启用缩略图时必填；--no-thumb 时可选
CJDCQ_NAME     = args.cjdcq      # 启用缩略图时必填；--no-thumb 时可选
YJ_NAME        = args.yjybnt
CZ_NAME        = args.czkfbj

# 标注样式（默认值已实测，可通过 CLI 参数覆写）
OFFSET_PT, LEADER_STYLE, COORD_DECIMALS = args.offset_pt, "ThreePoint", args.coord_decimals
GAP_PT, MARGIN_L, MARGIN_R = 0, 0, 0
# ==========================================================================

aprx = arcpy.mp.ArcGISProject('CURRENT')
ws = aprx.defaultGeodatabase
arcpy.env.workspace = ws
arcpy.env.overwriteOutput = True

def find_layer(m, name):
    # 必须传 '*'：默认 listLayers() 不递归组图层
    for lyr in m.listLayers('*'):
        if lyr.name == name:
            return lyr
    return None

def rgb(r, g, b, a=100):
    c = _cim.CIMRGBColor(); c.values = [r, g, b, a]   # 无 .r/.g/.b 属性
    return c

# ---- v3.0 渲染常量与工厂（2026-08-29 参考图层实测提取；工厂方法创建，setDefinition 合法）----
def _stroke(color, width):
    s = _cim.CIMSolidStroke()
    s.color = color; s.width = width
    s.capStyle = 'Round'; s.joinStyle = 'Round'; s.enable = True
    return s

def _fill(color):
    f = _cim.CIMSolidFill(); f.color = color; f.enable = True; return f

def _hatch(rot, sep, line_color, line_width):
    h = _cim.CIMHatchFill()
    h.rotation = rot; h.separation = sep; h.offsetX = 0; h.offsetY = 0; h.enable = True
    ls = _cim.CIMLineSymbol(); ls.symbolLayers = [_stroke(line_color, line_width)]
    h.lineSymbol = ls; return h

def _poly_renderer(layers):
    ps = _cim.CIMPolygonSymbol(); ps.symbolLayers = layers
    ref = _cim.CIMSymbolReference(); ref.symbol = ps
    r = _cim.CIMSimpleRenderer(); r.symbol = ref; return r

SYM_PARCEL  = [_stroke(rgb(255, 0, 0, 100), 2.0), _fill(rgb(191.86, 200.95, 252.45, 0))]      # 红边2pt+透明填充
SYM_YJJ     = [_stroke(rgb(255, 255, 0, 100), 1.0), _hatch(45, 5, rgb(255, 255, 0, 100), 1.0)]  # 黄边+45°黄斜线@5
SYM_CZKFBJ  = [_stroke(rgb(255, 167, 127, 100), 2.5), _hatch(45, 10, rgb(78, 78, 78, 100), 0.2)]# 橙红边+45°灰斜线@10
SYM_XZQ     = [_stroke(rgb(40, 40, 40, 100), 1.0), _fill(rgb(0, 0, 0, 0))]                     # 深灰边+透明填充
SYM_CJDCQ   = [_stroke(rgb(0, 0, 0, 100), 1.0)]                                                # 黑边

def render_direct(mm, name, layers, required=False):
    tgt = find_layer(mm, name)
    if tgt is None or not getattr(tgt, 'isFeatureLayer', True):
        if required:
            raise RuntimeError(f'必选图层「{name}」不在地图「{mm.name}」')
        print(f'  渲染容缺: 「{name}」不在「{mm.name}」，跳过'); return
    c = tgt.getDefinition('V3'); c.renderer = _poly_renderer(layers); tgt.setDefinition(c)
    print(f'  渲染: 「{name}」已按固化符号着色')

# ---- 0. 定位布局（步骤 0 的两个内置工具调用产出）----
lyt = next((l for l in aprx.listLayouts() if l.name == LAYOUT_NAME), None)
if lyt is None:
    raise RuntimeError(f'布局「{LAYOUT_NAME}」不存在：请先通过 aprx.importDocument 导入本地自备 '
                       f'.pagx 布局模板并确认布局名后再重跑')

# ---- 0a. 布局自动装配（v2.0 新增，替代旧"用户在 Pro 里手动重定向数据源"）----
# pagx 模板经 ImportItem 导入后自带两张模板地图：主图框「地图框」->「地图」、缩略图框
# 「地图框 1」->「地图211」，其图层全部指向占位 GDB（template_placeholder.gdb，破损红叹号）。
# 本段参考 location-map skill 的做法自动完成"生成地图 + 绑定图框"：
#   ① 定位 SRC 数据源（--data 显式 > 全工程现有图层）
#   v3.1 严格顺序：先建图后绑定，模板占位地图一律不复用（坐标系旧值会复现 setExtent
#   静默失效事故）：
#   ② 主地图 = --map 同名已有地图 > createMap 新建（建图后立即硬对齐地块 SR，失败抛错）；
#      破损层 rewire 修数据源（保留符号）修不动才删；SRC 与 pagx 配套图层自动加载
#      → mf.map 属性赋值绑主图框 → 绑定后清理模板带入的全破损占位地图（0c 段）
#   ③ 缩略图地图同理先建图后绑定 XZQ/CJDCQ/CJDCQ_HL 三层 → mf1.map 绑缩略图框（失败走降级不阻断）
# 坑（location-map 坑14 移植）：图框改绑必须 mf.map = Map对象 属性赋值；CIM 路
# cim.map=Map 后 setDefinition 序列化崩溃（MappingMapObject 不能塞回 CIM JSON）。

CONTEXT_DISPLAY = {'CZKFBJ': '城镇开发边界', 'YJJBNTBHTB': '永久基本农田'}

def _broken(lyr):
    # v3.3：非要素层（栅格/组/底图）不再一律按坏处理，只按 isBroken 判——否则 _heal_map/
    # 0c 会把用户在复用地图里加的影像、组图层当坏层删掉（数据破坏）；真正破损的非要素
    # 占位层 isBroken=True 仍走删除路径，模板占位地图清理能力不丢。
    try:
        if not getattr(lyr, 'isFeatureLayer', False):
            return bool(getattr(lyr, 'isBroken', False))
        ds = lyr.dataSource          # v3.1：dataSource/connectionProperties 读不出也按坏
        return (not ds) or (not arcpy.Exists(ds))
    except Exception:
        return True

def _broken_layer_names(m):
    """v3.1：返回地图内全部坏图层对象（含 addDataFromPath 残留的 isFeatureLayer=False 层，
    这类层 isBroken 可能仍为 False，_rewire 也修不动，只能删）。"""
    return [l0 for l0 in m.listLayers('*') if _broken(l0)]

def _strip_basemaps(m):
    """v3.2：剥离地图自带在线底图（createMap 默认挂 World Topographic/地形図等，图则不需要）。"""
    n = 0
    for l0 in list(m.listLayers('*')):
        if getattr(l0, 'isBasemapLayer', False):
            try:
                m.removeLayer(l0); n += 1
            except Exception:
                pass
    if n:
        print(f'  「{m.name}」剥离在线底图 {n} 层')
    return n

def _gdb_ws(ds):
    if not ds:
        return None
    pth = str(ds).replace('/', '\\')
    i = pth.lower().rfind('.gdb')
    return pth[:i + 4] if i >= 0 else None

def _rewire(lyr, new_ws):
    """破损图层修数据源（保留模板符号/标注/可见性）。深拷贝 connectionProperties 改库后回写。"""
    import copy as _copy
    try:
        cp = lyr.connectionProperties
        cp_new = _copy.deepcopy(cp)
        ci = cp_new.get('connection_info') or {}
        ci['database'] = new_ws
        cp_new['connection_info'] = ci
        lyr.updateConnectionProperties(cp, cp_new)
        return not _broken(lyr)
    except Exception:
        return False

def _heal_map(m, ws):
    """全图破损层处理：能 rewire 修则修（模板符号保留），修不动才删。"""
    fixed = removed = 0
    for l0 in list(m.listLayers('*')):
        if not _broken(l0):
            continue
        if ws and _rewire(l0, ws):
            fixed += 1
            continue
        try:
            m.removeLayer(l0)
            removed += 1
        except Exception:
            pass
    return fixed, removed

def _add_renamed(m, fc, name):
    """addDataFromPath 后把顶层新图层改名（同 FC 加两次造 CJDCQ_HL 副本用）。"""
    m.addDataFromPath(fc)
    added = m.listLayers('*')[0] if m.listLayers('*') else None
    if added is not None and added.name != name:
        try: added.name = name
        except Exception: pass

def _load_ctx(m, ds, ws):
    """补齐配套图层（真实 GDB 同名 FC > 全工程同名图层）。已存在返回 None，失败返回原因。
    v3.2：存在性按目标 FC 的 dataSource 判断（层名可能是 XZQ/CJDCQ 也可能是 FC 实名
    如「行政区乡」——仅按名判断会导致每次重跑重复 addDataFromPath 增殖一层）。"""
    disp = CONTEXT_DISPLAY.get(ds, ds)
    fc = None
    if ws and arcpy.Exists(ws + '\\' + ds):
        fc = ws + '\\' + ds
    else:
        for mm in aprx.listMaps('*'):
            cl = find_layer(mm, ds) or find_layer(mm, disp)
            if cl is not None and not _broken(cl):
                fc = cl.dataSource
                break
    if fc is None:
        return f'{disp}: 无数据源跳过'
    for l0 in m.listLayers('*'):                 # v3.2：按 dataSource 判存在
        try:
            if getattr(l0, 'isFeatureLayer', False) and l0.dataSource == fc:
                return None
        except Exception:
            continue
    try:
        m.addDataFromPath(fc)
        return f'{disp}: 已加载'
    except Exception as e:
        return f'{disp}: 加载失败({e})'

frames = {f.name: f for f in lyt.listElements('MAPFRAME_ELEMENT')}
mf0 = frames.get(FRAME_NAME)
if mf0 is None:
    raise RuntimeError(f'布局「{LAYOUT_NAME}」无主图框「{FRAME_NAME}」（实际图框: {list(frames)}）；'
                       f'用 --frame 传实际主图框名重跑')
_prev_main = mf0.map                       # v3.1：改绑前捕获原绑定地图（模板占位地图，绑定后删）

# ① SRC 数据源
SRC_FC = DATA_PATH
src_hint = None
if SRC_FC is None:
    for mm in aprx.listMaps('*'):
        cl = find_layer(mm, SRC_LAYER)
        if cl is not None and not _broken(cl):
            SRC_FC = cl.dataSource
            src_hint = mm.name
            break
if SRC_FC is None:
    raise RuntimeError(f'工程里找不到可用图层「{SRC_LAYER}」且未传 --data：'
                       f'要么先把图层加载进工程再跑，要么传 --data <要素类绝对路径> 由脚本自动建图加载')
REAL_WS = _gdb_ws(SRC_FC) or ''
print(f'[0/6] 装配: SRC={SRC_LAYER} <- {SRC_FC}' + (f'（发现于地图「{src_hint}」）' if src_hint else ''))

# ①v 行政区图层校验 + 字段检测（启用缩略图联动时 --xzq/--cjdcq 必填；--no-thumb 时容缺跳过）
def _find_layer_global(name):
    if not name:
        return None, None
    for mm in aprx.listMaps('*'):
        l0 = find_layer(mm, name)
        if l0 is not None and getattr(l0, 'isFeatureLayer', True):
            return l0, mm.name
    return None, None

xzq_lyr, xzq_in  = _find_layer_global(XZQ_NAME)
cjdcq_lyr, cj_in = _find_layer_global(CJDCQ_NAME)
_missing = []
if XZQ_NAME and xzq_lyr is None:
    _missing.append(XZQ_NAME)
if CJDCQ_NAME and cjdcq_lyr is None:
    _missing.append(CJDCQ_NAME)
if _missing:
    _avail = sorted({l0.name for mm in aprx.listMaps('*') for l0 in mm.listLayers('*')})
    raise RuntimeError(f'指定行政区图层缺失: {_missing}；工程可用图层: {_avail}'
                       f'（--xzq/--cjdcq 传实际图层名，如 行政区乡 / 行政区村）')
VF_NAME  = VILLAGE_FIELDS.split(';')[0].strip()
HLF_NAME = VILLAGE_FIELDS.split(';')[1].strip() if ';' in VILLAGE_FIELDS else VF_NAME

def _require_fields(lyr, flds, tag):
    _have = [f.name for f in arcpy.ListFields(lyr.dataSource)]
    _lack = [f0 for f0 in flds if f0 not in _have]
    if _lack:
        raise RuntimeError(f'必选图层「{lyr.name}」({tag}) 缺字段 {_lack}；现有字段: {_have}')

if xzq_lyr is not None:
    _require_fields(xzq_lyr, [XZQ_FIELD, XZQ_MC_FIELD], 'XZQ')
if cjdcq_lyr is not None:
    _require_fields(cjdcq_lyr, [VF_NAME, HLF_NAME], 'CJDCQ')
print(f'  校验: 地块={SRC_LAYER} | XZQ={xzq_lyr.name if xzq_lyr else "跳过"}'
      + (f'（{xzq_in}）' if xzq_in else '')
      + f' | CJDCQ={cjdcq_lyr.name if cjdcq_lyr else "跳过"}'
      + (f'（{cj_in}）' if cj_in else ''))

# ② 主地图（v3.1 严格先建图后绑定：--map 同名复用 > createMap 新建；模板占位地图一律不复用）
m_main = None
if MAP_NAME and aprx.listMaps(MAP_NAME):
    m_main = aprx.listMaps(MAP_NAME)[0]        # --map 同名已有地图（幂等重跑复用）
if m_main is None:
    m_main = aprx.createMap(MAP_NAME)           # 新建（绝不吃主图框绑定的模板旧地图）
_strip_basemaps(m_main)                     # v3.2：剥离 createMap 自带在线底图（地形图等）
n_fix, n_rm = _heal_map(m_main, REAL_WS)
if find_layer(m_main, SRC_LAYER) is None:
    _add_renamed(m_main, SRC_FC, SRC_LAYER)
if len(_broken_layer_names(m_main)) > 0:        # v3.1：addDataFromPath 残留坏层一律删（本次事故根修）
    for _b in _broken_layer_names(m_main):
        try: m_main.removeLayer(_b)
        except Exception: pass
    if find_layer(m_main, SRC_LAYER) is None:
        _add_renamed(m_main, SRC_FC, SRC_LAYER)
# v3.0 坑修：新建/复用地图若坐标系与地块数据源不一致（新建默认 WebMercator），
# mf.camera.setExtent 会静默失效（范围不动、不报错，导出图不缩放）——强制对齐。
# 坑：Map 的 CIM spatialReference 是 dict（{'wkid':..,'latestWkid':..}），不是 SR 对象，
# .wkid 属性访问会 AttributeError（此前被 except 静默吞掉=对齐从未生效）。
def _sr_wkid(sp):
    if isinstance(sp, dict):
        return sp.get('latestWkid') or sp.get('wkid')
    return getattr(sp, 'latestWkid', None) or getattr(sp, 'wkid', None)

def _sr_code(sr):
    """SR 对象取 EPSG 码。无坐标系数据源（如无 .prj 的 shp）访问 factoryCode/wkid
    会抛 AttributeError（v3.3：统一防御，装配/缩略图/自检三处共用）。"""
    if sr is None:
        return None
    try:
        return sr.factoryCode or sr.wkid
    except AttributeError:
        return None

_sr_main = arcpy.Describe(SRC_FC).spatialReference
_code = _sr_code(_sr_main)
if not _code:
    raise RuntimeError(f'主地图坐标系对齐失败：数据源 {SRC_FC} 无可用 EPSG 码'
                       f'（factoryCode/wkid 均为空）。请先在数据源上定义投影（Define Projection）'
                       f'后再重跑')
_md = m_main.getDefinition('V3')
if _sr_wkid(_md.spatialReference) != _code:
    _md.spatialReference = {'wkid': _code, 'latestWkid': _code}
    m_main.setDefinition(_md)
    # v3.1：回读验证，写失败立即抛错（本 run 实测 _code=0 即无 factoryCode 时
    # setDefinition 对齐无效且被 try/except 吞掉，setExtent 静默失效事故根因）
    _chk = m_main.getDefinition('V3')
    if _sr_wkid(_chk.spatialReference) != _code:
        raise RuntimeError(f'主地图坐标系对齐失败（数据源 {_sr_main.name} factoryCode={_code}，'
                           f'当前 {_sr_wkid(_chk.spatialReference)}）：坐标无 EPSG 码时请先在'
                           f'数据源上定义投影后再重跑')
    print(f'  主地图坐标系对齐 -> {_sr_main.name}（修复 setExtent 静默失效风险）')
ctx_notes = []
if CONTEXT:
    for _ds in [s.strip() for s in CONTEXT_LIST.split(',') if s.strip()]:
        _n = _load_ctx(m_main, _ds, REAL_WS)
        if _n: ctx_notes.append(_n)
mf0.map = m_main                            # 主图框绑定（坑14：属性赋值）
print(f'  主地图「{m_main.name}」（修复 {n_fix} 层/清理 {n_rm} 破损层）| 主图框「{FRAME_NAME}」已绑定'
      + (f' | 配套: {"; ".join(ctx_notes)}' if ctx_notes else ' | 配套图层齐'))

# ③ 缩略图地图（v3.0：由已校验的 --xzq/--cjdcq 图层构造三层；失败不阻断，保留探测降级）
mf1 = frames.get(THUMB_FRAME)
thumb_align_fail = False                   # v3.1：坐标系对齐失败标记（置位则探测段降级）
m_thumb = None                             # v3.1：未装配分支下保持 None（0c 清理段引用）
_prev_thumb = mf1.map if mf1 is not None else None   # v3.1：改绑前捕获模板占位地图
if USE_THUMB and mf1 is not None:
    m_thumb = None
    if THUMB_MAP and aprx.listMaps(THUMB_MAP):
        m_thumb = aprx.listMaps(THUMB_MAP)[0]
    if m_thumb is None:
        for mm in aprx.listMaps('*'):       # 现成三层齐地图优先（向后兼容旧流程）
            if mm is m_main: continue
            _ls = [find_layer(mm, n0) for n0 in ('XZQ', 'CJDCQ', 'CJDCQ_HL')]
            if all(l0 is not None and not _broken(l0) for l0 in _ls):
                m_thumb = mm
                break
    if m_thumb is None:
        m_thumb = aprx.createMap(THUMB_MAP)   # v3.1：纯新建，不吃 mf1 绑定的模板占位地图
    _strip_basemaps(m_thumb)               # v3.2：剥离 createMap 自带在线底图（地形図等，图则不需要）
    _srcs = {'XZQ': xzq_lyr.dataSource, 'CJDCQ': cjdcq_lyr.dataSource, 'CJDCQ_HL': cjdcq_lyr.dataSource}
    for _name, _ds in _srcs.items():
        _lt = find_layer(m_thumb, _name)
        if _lt is not None and not _broken(_lt):
            continue
        if _lt is not None:
            try: m_thumb.removeLayer(_lt)
            except Exception: pass
        _add_renamed(m_thumb, _ds, _name)
    # v3.1 坑修：对齐用 dict 读写（CIM spatialReference 是 dict 非 SR 对象），失败置降级标记
    try:
        _sr = arcpy.Describe(cjdcq_lyr.dataSource).spatialReference
        _tcode = _sr_code(_sr)
        if not _tcode:
            thumb_align_fail = True
            print(f'  警告: 缩略图地图坐标系无 EPSG 码（{_sr.name}），缩略图联动将降级')
        else:
            _td = m_thumb.getDefinition('V3')
            if _sr_wkid(_td.spatialReference) != _tcode:
                _td.spatialReference = {'wkid': _tcode, 'latestWkid': _tcode}
                m_thumb.setDefinition(_td)
                if _sr_wkid(m_thumb.getDefinition('V3').spatialReference) == _tcode:
                    print(f'  缩略图地图坐标系对齐 -> {_sr.name}')
                else:
                    thumb_align_fail = True
                    print(f'  警告: 缩略图地图坐标系对齐失败（{_sr.name}），缩略图联动将降级')
    except Exception:
        thumb_align_fail = True
        print('  警告: 缩略图地图坐标系对齐异常，缩略图联动将降级')
    mf1.map = m_thumb                        # 缩略图框绑定（坑14：属性赋值）
    # 缩略图三层渲染（v3.0 常量构造，实测 2026-08-29）
    for _nm, _ly in (('XZQ', find_layer(m_thumb, 'XZQ')),
                     ('CJDCQ', find_layer(m_thumb, 'CJDCQ'))):
        if _ly is not None and getattr(_ly, 'isFeatureLayer', True):
            _c0 = _ly.getDefinition('V3')
            _c0.renderer = _poly_renderer(SYM_XZQ if _nm == 'XZQ' else SYM_CJDCQ)
            _ly.setDefinition(_c0)
    _hl = find_layer(m_thumb, 'CJDCQ_HL')
    if _hl is not None and getattr(_hl, 'isFeatureLayer', True):
        _hc = _hl.getDefinition('V3')
        _hc.renderer = _poly_renderer([_stroke(rgb(185, 0, 0, 100), 1.0),
                                       _fill(rgb(230, 40, 40, 27))])   # 红边+红晕填充(alpha 27)
        _hl.setDefinition(_hc)
    print(f'  缩略图地图「{m_thumb.name}」(XZQ<-{xzq_lyr.name}, CJDCQ/_HL<-{cjdcq_lyr.name})'
          f' | 缩略图框「{THUMB_FRAME}」已绑定 | 三层已渲染')
else:
    print('  缩略图: 未装配（--no-thumb 或布局无该图框）')

# ---- 0c. 删除孤儿模板地图（v3.1）----
# 两图框均已改绑新地图后，模板带入的占位地图（「地图」「地图211」，坐标系为建模板旧值、
# 图层指向占位 GDB）已无图框引用，留着会被后续重跑误复用（复现 setExtent 静默失效事故）。
# 仅当：无任何图框引用 + 自身全坏层，才从工程删除；删不动打印警告继续。
_mf_map_names = {f.map.name for f in lyt.listElements('MAPFRAME_ELEMENT') if f.map}
_keep_maps = [m_main] + ([m_thumb] if (USE_THUMB and mf1 is not None and m_thumb) else [])
for _m in list(aprx.listMaps('*')):
    if _m.name in _mf_map_names or any(_m is _k for _k in _keep_maps):
        continue
    if len(_broken_layer_names(_m)) == len(list(_m.listLayers('*'))) and len(list(_m.listLayers('*'))) > 0:
        try:
            _mname = _m.name          # v3.1：先取名，deleteItem 后 Map 对象属性即失效
            aprx.deleteItem(_m)
            print(f'  已删除孤儿模板地图「{_mname}」（占位旧图，防重跑误复用）')
        except Exception as _e:
            print(f'  警告: 孤儿模板地图删除失败({_e})，如后续复用该名请手动删除')

# ---- 0b. 定位主图框/SRC 图层（装配后应已就位；保留反查兜底）----
mf = mf0
m = mf.map
src_lyr = find_layer(m, SRC_LAYER)
if src_lyr is None:
    for f in lyt.listElements('MAPFRAME_ELEMENT'):
        if f.map and any(l.name == SRC_LAYER for l in f.map.listLayers('*')):
            mf = f; break
    m = mf.map
    src_lyr = find_layer(m, SRC_LAYER)
if src_lyr is None:
    raise RuntimeError(f'装配后主图框「{mf.name}」绑定的地图中仍无「{SRC_LAYER}」图层：'
                       f'检查 --layer 名与图层实际名是否一致（或 --data 的 FC 名），修正后重跑')
print(f'布局 {LAYOUT_NAME} | 主图框 {mf.name}（绑定 {m.name}）| 地块图层 {src_lyr.name}')

# ---- 1. 折点转点 + 去重 + 加入主图 ----
# v3.3：GDB 要素类名不能以数字开头（层名如「03巡店项目」直接拼 _vertices 必报
# ERROR 000354 名称包含无效的字符），统一清洗 + 字母前缀；1b 段的 SJ_TMP 同源复用该基名。
_PTS_BASE = re.sub(r'[^\w\u4e00-\u9fff]+', '_', SRC_LAYER).strip('_') or 'src'
PTS_LAYER = 'vtx_' + _PTS_BASE
if arcpy.Exists(PTS_LAYER):
    arcpy.management.Delete(PTS_LAYER)
arcpy.management.FeatureVerticesToPoints(src_lyr.dataSource, PTS_LAYER, "ALL")
n_all = int(arcpy.management.GetCount(PTS_LAYER)[0])
# v3.3：DeleteIdentical 的 Shape 字段比较是 Esri 明示的大数据集慢路径（几何两两比较，
# 百万级折点会指数恶化）。折点层只需剔同要素首尾重复点：先生成坐标字段拼字符串键，
# 再按字符串去重（排序算法，快几个量级）；去完即删临时字段。
# 坑：AddGeometryAttributes 的 geometry_properties 只支持整体枚举 'POINT_X_Y_Z_M'
# （生成 X/Y/Z/M 四字段，2D 数据 Z/M=0），没有单独的 'POINT_X_Y'（Pro 3.4 报参数无效）。
arcpy.management.AddGeometryAttributes(PTS_LAYER, 'POINT_X_Y_Z_M')
arcpy.management.AddField(PTS_LAYER, 'XYKEY', 'TEXT', field_length=64)
arcpy.management.CalculateField(PTS_LAYER, 'XYKEY',
                                'str(round(!POINT_X!, 6)) + "," + str(round(!POINT_Y!, 6))',
                                'PYTHON3')
arcpy.management.DeleteIdentical(PTS_LAYER, ["XYKEY", "ORIG_FID"])
arcpy.management.DeleteField(PTS_LAYER, ['POINT_X', 'POINT_Y', 'XYKEY'])
n_dedup = int(arcpy.management.GetCount(PTS_LAYER)[0])
if not any(l.name == PTS_LAYER for l in m.listLayers('*')):
    m.addDataFromPath(ws + "\\" + PTS_LAYER)
print(f'[1/6] 折点转点: {n_all} -> {n_dedup}（剔首尾重复 {n_all - n_dedup} 个）')

# ---- 1a. 主图渲染（v3.0：常量直接构造，不再依赖模板参考图层；地块必选，其余容缺）----
render_direct(m, SRC_LAYER, SYM_PARCEL, required=True)
if YJ_NAME:
    render_direct(m, YJ_NAME, SYM_YJJ)   # 或传「永久基本农田」等实际名
if CZ_NAME:
    render_direct(m, CZ_NAME, SYM_CZKFBJ)
# v3.2：主图行政区乡/村按缩略图同款符号渲染并显示（深灰边/黑边；按 dataSource 匹配，
# 图层名任意兼容——配套加载层名可能叫 XZQ/CJDCQ 也可能叫 行政区乡/行政区村）
_xzq_ds = xzq_lyr.dataSource if xzq_lyr is not None else None
_cjds   = cjdcq_lyr.dataSource if cjdcq_lyr is not None else None
for lyr in m.listLayers('*'):
    try:
        if not getattr(lyr, 'isFeatureLayer', False):
            continue
        _ds = lyr.dataSource
    except Exception:
        continue
    if _xzq_ds and _ds == _xzq_ds:
        c0 = lyr.getDefinition('V3'); c0.renderer = _poly_renderer(SYM_XZQ); lyr.setDefinition(c0); lyr.visible = True
        print(f'  渲染: 「{lyr.name}」深灰边（同缩略图 XZQ）已显示')
    elif _cjds and _ds == _cjds:
        c0 = lyr.getDefinition('V3'); c0.renderer = _poly_renderer(SYM_CJDCQ); lyr.setDefinition(c0); lyr.visible = True
        print(f'  渲染: 「{lyr.name}」黑边（同缩略图 CJDCQ）已显示')
print('[1a] 主图渲染完成（地块红边+透明填充 | YJJBNT 黄斜线 | CZKFBJ 橙红边+灰斜线 | 行政区乡深灰边/村黑边，容缺跳过见上）')

# ---- 1b. 行政区名称回填（v3.0：复用已校验的 --xzq 图层；空间连接 XZQMC 回填 SRC）----
xzq_note = '跳过'
if xzq_lyr is None:
    xzq_note = '降级跳过（--xzq 图层不可用）'
elif XZQ_MC_FIELD not in [f.name for f in arcpy.ListFields(xzq_lyr.dataSource)]:
    raise RuntimeError(f'XZQ 层缺名称字段「{XZQ_MC_FIELD}」：用 --xzq-mc-field 指定实际字段后重跑')
else:
    src_flds0 = [f.name for f in arcpy.ListFields(src_lyr.dataSource)]
    if XZQ_MC_FIELD not in src_flds0:
        arcpy.management.AddField(src_lyr.dataSource, XZQ_MC_FIELD, 'TEXT', field_length=50,
                                  field_alias='行政区名称')
    SJ_TMP = 'tmp_' + _PTS_BASE + '_sj'
    if arcpy.Exists(SJ_TMP):
        arcpy.management.Delete(SJ_TMP)
    # SpatialJoin 不带 field_mapping（实测固化写法）：带出 Join_Count + XZQ 全部字段。
    # 坑：target 已含同名字段 XZQMC（本分支刚 AddField 过，新建必为 NULL）时，
    # join 层同名同类型字段的值会被改写到 XZQMC_1；直接读 XZQMC 只拿到 target 自身旧值
    # → 首跑全 NULL、命中 0/N。必须探测取 <字段>_1；无冲突（不存在 _1）时才读原名列。
    arcpy.analysis.SpatialJoin(src_lyr.dataSource, xzq_lyr.dataSource, SJ_TMP, 'JOIN_ONE_TO_ONE',
                               'KEEP_ALL', '', 'INTERSECT')
    sj_flds = [f.name for f in arcpy.ListFields(SJ_TMP)]
    mc_col = XZQ_MC_FIELD + '_1' if (XZQ_MC_FIELD + '_1') in sj_flds else XZQ_MC_FIELD
    vals = {int(r[0]): r[1] for r in arcpy.da.SearchCursor(SJ_TMP, ['TARGET_FID', mc_col]) if r[1]}
    # v3.3：CalculateField 全表回填替代逐行 UpdateCursor（10 万行 Python 循环约 30-60s 降为
    # 原生引擎一次算完）；统一走 dataSource 全量，避免图层带选择集时只更新子集。
    # 幂等语义不变：未匹配 m.get(oid) 返回 None = 置空。
    _oid_fld = arcpy.Describe(src_lyr.dataSource).OIDFieldName
    arcpy.management.CalculateField(src_lyr.dataSource, XZQ_MC_FIELD,
                                    f'_f(!{_oid_fld}!)', 'PYTHON3',
                                    f'm = {vals!r}\ndef _f(oid):\n    return m.get(oid)')
    arcpy.management.Delete(SJ_TMP)
    n_all_f = int(arcpy.management.GetCount(src_lyr.dataSource)[0])
    xzq_note = (f'XZQ.{XZQ_MC_FIELD} -> {SRC_LAYER}.{XZQ_MC_FIELD}'
                f'（命中 {len(vals)}/{n_all_f}，未匹配 {n_all_f - len(vals)} 置空）')
print(f'[2/6] 行政区名称: {xzq_note}')

# ---- 2. 标注（Maplex + X/Y 三行 + 无背景三点牵引线 + 面障碍 + 无符号）----
mc = m.getDefinition('V3')
if not isinstance(mc.generalPlacementProperties, _cim.CIMMaplexGeneralPlacementProperties):
    mc.generalPlacementProperties = _cim.CIMMaplexGeneralPlacementProperties()
    m.setDefinition(mc)

vlyr = find_layer(m, PTS_LAYER)
cim = vlyr.getDefinition('V3')
lc = cim.labelClasses[0]
lc.expressionEngine = 'Arcade'
_fmt_dec = '#' if COORD_DECIMALS == 0 else ('#.' + '0' * COORD_DECIMALS)
xv = 'Text(Geometry($feature).x, "' + _fmt_dec + '")'
yv = 'Text(Geometry($feature).y, "' + _fmt_dec + '")'
lc.expression = ('Concatenate(["X=" + ' + xv
                 + ', TextFormatting.NewLine, "────────", TextFormatting.NewLine'
                 + ', "Y=" + ' + yv + '])')

ts = lc.textSymbol.symbol
bg_sym = _cim.CIMPolygonSymbol(); bg_sym.symbolLayers = []    # 无背景全透明，不遮盖周边要素
ln_stroke = _cim.CIMSolidStroke()
ln_stroke.color = rgb(0, 0, 0); ln_stroke.width = 1
ln_stroke.capStyle = 'Round'; ln_stroke.joinStyle = 'Round'
ln_sym = _cim.CIMLineSymbol(); ln_sym.symbolLayers = [ln_stroke]
callout = _cim.CIMBackgroundCallout()
callout.backgroundSymbol = bg_sym        # 裸对象！包 CIMSymbolReference 会被静默丢弃
callout.leaderLineSymbol = ln_sym
callout.leaderOffset = 1; callout.leaderTolerance = 0
callout.gap = GAP_PT
mg = _cim.CIMTextMargin()
mg.left = MARGIN_L; mg.right = MARGIN_R; mg.top = 5; mg.bottom = 5
callout.margin = mg
callout.lineStyle = LEADER_STYLE
ts.callout = callout
lmp = lc.maplexLabelPlacementProperties
if lmp is None:
    lmp = _cim.CIMMaplexLabelPlacementProperties()
    lc.maplexLabelPlacementProperties = lmp
lmp.pointPlacementMethod = 'AroundPoint'
lmp.enablePointPlacementPriorities = True
lmp.canShiftPointLabel = True
lmp.primaryOffset = OFFSET_PT
lmp.primaryOffsetUnit = 'Point'
vlyr.setDefinition(cim)
vlyr.showLabels = True                  # Layer 对象级开关，不在 CIM 里！漏了一个字不渲染

pcim = src_lyr.getDefinition('V3')
if not pcim.labelClasses:
    lc0 = _cim.CIMLabelClass()
    lc0.name = '障碍'; lc0.expression = "''"
    lc0.expressionEngine = 'Arcade'; lc0.visibility = False
    pcim.labelClasses = [lc0]
for plc in pcim.labelClasses:
    pmp = plc.maplexLabelPlacementProperties
    if pmp is None:
        pmp = _cim.CIMMaplexLabelPlacementProperties()
        plc.maplexLabelPlacementProperties = pmp
    pmp.featureWeight = 'High'          # 面权重障碍：标签牵到图斑外侧
    pmp.polygonBoundaryWeight = 'High'
    plc.visibility = False
src_lyr.setDefinition(pcim)
src_lyr.showLabels = True               # 开关必须开，权重才生效

cim = vlyr.getDefinition('V3')
ref = cim.renderer.symbol
sym = ref.symbol if type(ref).__name__ == 'CIMSymbolReference' else ref
sym.symbolLayers = []                   # 点符号置空（只显示标注）
vlyr.setDefinition(cim)
print(f'[2/6] 标注: X/Y 三行 + {LEADER_STYLE} 牵引线(偏移{OFFSET_PT}磅) + 无背景 + 无符号 + 面障碍 High 完成')

# ---- 3. 表格框绑定图层 + 表格列 ----
src_flds = [f.name for f in arcpy.ListFields(src_lyr.dataSource)]
tf = None
for el in lyt.listElements('TABLEFRAME_ELEMENT'):
    if TF_NAME in el.name:
        tf = el; break
if tf is None:
    raise RuntimeError(f'布局中找不到表格框「{TF_NAME}」：请用户在布局里添加 TableFrameElement 后重跑')
tcim = tf.getDefinition('V3')
tcim.mapMemberURI = src_lyr.getDefinition('V3').uRI   # 属性名是小写 uRI

if TF_FIELDS:
    cols = list(TF_FIELDS)
else:
    skip = {'objectid', 'shape', 'shape_length', 'shape_area', 'globalid', 'orig_fid'}
    cols = [f.name for f in arcpy.ListFields(src_lyr.dataSource)
            if f.name.lower() not in skip and f.type not in ('OID', 'Blob', 'Raster', 'GUID')][:MAX_TF_FIELDS]
if not cols:
    raise RuntimeError(f'图层「{SRC_LAYER}」没有可用属性字段配表格列，请显式提供 --tf-fields')
df = tcim.defaultTableFrameField
new_fields = []
for fname in cols:
    f = _cim.CIMTableFrameField()
    f.name = fname
    for a in df.__dict__:
        if a != 'name':
            try: setattr(f, a, getattr(df, a))
            except Exception: pass
    new_fields.append(f)
tcim.fields = new_fields
tf.setDefinition(tcim)
print(f'[3/6] 表格框: 已绑定 {SRC_LAYER} | 列({len(cols)}): {", ".join(cols)}')

# ---- 4. 缩略图三层（探测式：缺图框/缺层自动降级，不中断）----
# 按图框反查地图：THUMB_FRAME 绑定哪张地图就用哪张（地图名任意），不再按地图名硬编码查找
oid2cu = {}
thumb_note = '跳过（USE_THUMB=False）'
if USE_THUMB:
    miss = None
    lyr_xz = lyr_cjdcq = lyr_hl = None
    mf1 = next((f for f in lyt.listElements('MAPFRAME_ELEMENT') if f.name == THUMB_FRAME), None)
    if mf1 is None:
        miss = f'布局中无缩略图图框「{THUMB_FRAME}」'
    elif mf1.map is None:
        miss = f'缩略图图框「{THUMB_FRAME}」未绑定任何地图'
    else:
        m_thumb = mf1.map
        lyr_xz = find_layer(m_thumb, 'XZQ')
        lyr_cjdcq = find_layer(m_thumb, 'CJDCQ')
        lyr_hl = find_layer(m_thumb, 'CJDCQ_HL')
        if lyr_xz is None:      miss = f'「{THUMB_FRAME}」绑定的地图缺 XZQ 层'
        elif lyr_cjdcq is None: miss = f'「{THUMB_FRAME}」绑定的地图缺 CJDCQ 层'
        elif lyr_hl is None:    miss = f'「{THUMB_FRAME}」绑定的地图缺 CJDCQ_HL 层（CJDCQ 的同地图副本）'
    if miss:
        USE_THUMB = False
        thumb_note = f'降级跳过（{miss}；确认数据源 GDB 含 XZQ/CJDCQ 要素类后重跑阶段 1 即自动装配恢复联动）'
    elif thumb_align_fail:
        USE_THUMB = False
        thumb_note = '降级跳过（缩略图地图坐标系对齐失败，相机 setExtent 会静默失效，见装配段警告）'
    else:
        VF  = VILLAGE_FIELDS.split(';')[0].strip()
        HLF = VILLAGE_FIELDS.split(';')[1].strip()
        # 村码映射：① SRC 有 THUMB_FIELD 直读；② 缺字段中心点空间连接村界（点数据内部生成）
        if THUMB_FIELD in src_flds:
            for oid, cu in arcpy.da.SearchCursor(src_lyr, ['OID@', THUMB_FIELD]):
                if cu: oid2cu[int(oid)] = str(cu).strip()
        else:
            arcpy.management.FeatureToPoint(src_lyr.dataSource, 'DK_PTS_TMP', 'INSIDE')
            arcpy.analysis.SpatialJoin('DK_PTS_TMP', lyr_cjdcq.dataSource, 'CJDCQ_Join_TMP')  # 不带 field_mapping
            for of, zl in arcpy.da.SearchCursor('CJDCQ_Join_TMP', ['ORIG_FID', VF]):
                if zl: oid2cu[int(of)] = str(zl).strip()
            for tmp in ['DK_PTS_TMP', 'CJDCQ_Join_TMP']:
                if arcpy.Exists(tmp): arcpy.management.Delete(tmp)
        # 红村符号：红描边 1pt + 半透明红填充（v3.0 复用固化常量）
        hcim = lyr_hl.getDefinition('V3')
        hcim.renderer = _poly_renderer([_stroke(rgb(185, 0, 0, 100), 1.0),
                                        _fill(rgb(230, 40, 40, 27))])
        lyr_hl.setDefinition(hcim)
        # 初始查询（第一个地块所在乡镇/村；阶段 2 每张刷新）
        cu0 = next(iter(oid2cu.values()), '')
        zh0 = cu0[:9]                     # 乡镇码 = 村码（12位）前 9 位
        lyr_cjdcq.definitionQuery = f"{VF} LIKE '{zh0}%'" if zh0 else ""
        lyr_hl.definitionQuery = f"{HLF} = '{cu0}'" if cu0 else ""
        thumb_note = (f'三层就绪（XZQ/CJDCQ/CJDCQ_HL，图框 {mf1.name} -> 地图 {m_thumb.name}）'
                      f' | 村码映射 {len(oid2cu)} 个'
                      + ('（空间连接换算）' if THUMB_FIELD not in src_flds else '（字段直读）'))
print(f'[4/6] 缩略图: {thumb_note}')

# ---- 5. round-trip 自检（任何一项失败即抛错，不放行阶段 2）----
errs = []
if find_layer(m, SRC_LAYER) is None:
    errs.append('主地图缺地块图层')
if find_layer(mf1.map if (USE_THUMB and mf1 and mf1.map) else m, 'XZQ') is None and not USE_THUMB:
    pass  # 缩略图关闭时跳过
_sr_now = arcpy.Describe(SRC_FC).spatialReference
if _sr_wkid(m.getDefinition('V3').spatialReference) != _sr_code(_sr_now):
    errs.append(f'主地图坐标系({_sr_now.name})未对齐')
vc = vlyr.getDefinition('V3')
co = vc.labelClasses[0].textSymbol.symbol.callout
if type(co).__name__ == 'CIMSymbolReference':
    co = co.symbol
ln = getattr(co, 'leaderLineSymbol', None)
if ln is None or len(getattr(ln, 'symbolLayers', []) or []) == 0:
    errs.append('牵引线符号丢失')
if len(getattr(getattr(co, 'backgroundSymbol', None), 'symbolLayers', []) or []) > 0:
    errs.append('标注背景未置空')
vref = vc.renderer.symbol
vsym = vref.symbol if type(vref).__name__ == 'CIMSymbolReference' else vref
if len(vsym.symbolLayers) != 0:
    errs.append('折点符号未置空')
if not vlyr.showLabels:
    errs.append('折点 showLabels 未开')
t2 = tf.getDefinition('V3')
if not t2.mapMemberURI:
    errs.append('表格框 mapMemberURI 未绑定')
if not t2.fields:
    errs.append('表格框 fields 为空')
print('[5/6] 自检: ' + ('全部通过' if not errs else '发现问题 -> ' + '; '.join(errs)))
if errs:
    raise RuntimeError('阶段 1 自检未通过: ' + '; '.join(errs))

os.makedirs(EXPORT_DIR, exist_ok=True)
n_feat = int(arcpy.management.GetCount(src_lyr.dataSource)[0])
_xzq_tag = xzq_lyr.name if xzq_lyr is not None else '未指定'
_cj_tag = cjdcq_lyr.name if cjdcq_lyr is not None else '未指定'
print(f'\n阶段 1 完成（{n_feat} 个地块）。v3.2 流程：校验({SRC_LAYER}/{_xzq_tag}/{_cj_tag})'
      f' -> 先建图后绑定(主图区域/缩略图，坐标系对齐+剥底图) -> 固化渲染(地块红边/YJJBNT/CZKFBJ/'
      f'行政区乡深灰边/村黑边) -> 拐点标注 -> 表格框/缩略图联动 -> 自检全绿。\n'
      f'下一步（v3.3 必经）：等待用户确认主图效果（用户可在主图上补充要素，AI 不主动发起确认），'
      f'用户确认后携带 --confirm-passed 执行阶段 2 导出至 {EXPORT_DIR}')
