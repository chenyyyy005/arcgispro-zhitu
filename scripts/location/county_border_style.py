# -*- coding: utf-8 -*-
"""
county_border_style.py - 县级界线「玫红虚线主线 + 双层粉晕」渐变符号
====================================================================

把任意面状界线图层一键渲染为经实拍验收的县级渐变县界样式
（用户无需事先准备模板图层 / .lyrx / .stylx）：

    [主线] 1.50pt 深红 RGB(188,14,9)  交替虚线 [9,3,9,3,9,3,3,3](pt)
    [中晕] 5.00pt 粉   RGB(244,134,214) 向外偏移 2pt
    [外晕] 8.00pt 浅粉 RGB(239,192,223) 向外偏移 7pt
    无填充层，端点 Butt / 拐角 Round

实现：纯 CIM 定义操作（getDefinition -> replace renderer -> setDefinition），
遵循 symbology-apply 铁律（工厂方法创建 CIM 对象，不用 GP 符号化工具，
不用 lyr.symbology 属性赋值），Pro UI 即时刷新。

用法 A（模块导入，ArcPy 脚本中）::

    import arcpy
    import county_border_style as cb
    m = arcpy.mp.ArcGISProject('CURRENT').activeMap
    cb.apply_to_layer(m.listLayers('县界')[0])

    （模块定位：先 sys.path.insert(0, 本脚本所在目录)）

用法 B（CLI）::

    python scripts/location/county_border_style.py --layer 县界 [--map 区位图1] [--fc <GDB>\县域_完整]

    --fc 仅当目标图层不存在时使用：自动 addDataFromPath 添加后渲染。

注意：色值/宽度/虚线/偏移均为 2026-08 实拍验收值；如需整体换色只改
下方 COLOR/WIDTH 常量，不要动符号结构（结构已被验收）。
"""
import sys
import argparse

import arcpy

# ---------------------------------------------------------------- 参数区 ---
MAIN_COLOR = (188, 14, 9, 100)       # 主线 深红 Alpha=100(百分比尺度!)
MID_COLOR = (244, 134, 214, 100)     # 中晕 粉
OUT_COLOR = (239, 192, 223, 100)     # 外晕 浅粉
DASH_TEMPLATE = [9.0, 3.0, 9.0, 3.0, 9.0, 3.0, 3.0, 3.0]  # 主线交替虚线(pt)
MAIN_WIDTH, MID_WIDTH, OUT_WIDTH = 1.5, 5.0, 8.0          # 各层宽(pt)
MID_OFFSET, OUT_OFFSET = 2.0, 7.0                          # 光晕向外偏移(pt)


# ------------------------------------------------------------ CIM 构建 ----
def _cim(cls_name, version='V2'):
    """工厂创建 CIM 对象——setDefinition 接受的唯一合法创建途径"""
    return arcpy.cim.CreateCIMObjectFromClassName(cls_name, version)


def _rgb(rgba):
    c = _cim('CIMRGBColor')
    c.values = list(rgba)           # [R,G,B,A] R/G/B=0-255 A=0-100 百分比
    return c


def _stroke(width, rgba, effects=None):
    s = _cim('CIMSolidStroke')
    s.width = width
    s.color = _rgb(rgba)
    s.capStyle = 'Butt'
    s.joinStyle = 'Round'
    if effects:
        s.effects = effects
    return s


def _dashes(pattern):
    e = _cim('CIMGeometricEffectDashes')   # 类名勿写成 CIMPolygonGeometricEffect(会LookupError)
    e.dashTemplate = list(pattern)
    return e


def _offset(value):
    e = _cim('CIMGeometricEffectOffset')
    e.offset = value                        # 正值=向外(线右侧视数据方向而定,经验收为外侧光晕)
    return e


def build_renderer(version='V2'):
    """构建渐变县界的 CIMSimpleRenderer。

    symbolLayers 顺序 = [主线, 中晕, 外晕]（与已验收模板图层的存储顺序一致：
    列表首元素最后画、压顶，故深红虚线主线在最上层视觉可见）。
    """
    poly = _cim('CIMPolygonSymbol', version)
    poly.symbolLayers = [
        _stroke(MAIN_WIDTH, MAIN_COLOR, [_dashes(DASH_TEMPLATE)]),
        _stroke(MID_WIDTH, MID_COLOR, [_offset(MID_OFFSET)]),
        _stroke(OUT_WIDTH, OUT_COLOR, [_offset(OUT_OFFSET)]),
    ]
    ref = _cim('CIMSymbolReference', version)
    ref.symbol = poly
    renderer = _cim('CIMSimpleRenderer', version)
    renderer.symbol = ref
    return renderer


# ------------------------------------------------------------- 应 用 ------
def verify(layer):
    """回读自检（内存态不可信原则：以 getDefinition 回读值为准）"""
    chk = layer.getDefinition('V2').renderer.symbol.symbol
    layers = chk.symbolLayers
    ok = (
        len(layers) == 3
        and abs(layers[0].width - MAIN_WIDTH) < 0.01
        and abs(layers[1].width - MID_WIDTH) < 0.01
        and abs(layers[2].width - OUT_WIDTH) < 0.01
        and tuple(layers[0].color.values[:3]) == MAIN_COLOR[:3]
        and tuple(layers[1].color.values[:3]) == MID_COLOR[:3]
        and tuple(layers[2].color.values[:3]) == OUT_COLOR[:3]
        and any(getattr(e, 'dashTemplate', None) for e in layers[0].effects or [])
        and any(getattr(e, 'offset', None) == MID_OFFSET for e in layers[1].effects or [])
        and any(getattr(e, 'offset', None) == OUT_OFFSET for e in layers[2].effects or [])
    )
    return ok, [
        '[%d] %s w=%s 色=%s 效果=%s' % (
            i, sl.__class__.__name__, sl.width,
            tuple(sl.color.values),
            ','.join(e.__class__.__name__.replace('CIMGeometricEffect', '')
                     for e in sl.effects or []) or '-')
        for i, sl in enumerate(layers)
    ]


def apply_to_layer(layer):
    """把渐变县界渲染器应用到图层（幂等，重复调用结果一致）。

    返回 True/False。若地图未刷新，参照 SKILL.md 坑7：开关图层可见性或
    lyrx 往返重载激活显示管线。
    """
    cim = layer.getDefinition('V2')
    cim.renderer = build_renderer()
    layer.setDefinition(cim)
    ok, detail = verify(layer)
    print('[apply_to_layer] 图层=%s 校验=%s' % (layer.name, 'OK' if ok else 'FAIL'))
    for d in detail:
        print('   ', d)
    return ok


def ensure_layer(map_obj, layer_name, fc=None):
    """查找目标图层；不存在且给定了 FC 路径时自动添加（返回新图层引用）"""
    for l in map_obj.listLayers():
        try:
            if l.name == layer_name:
                return l
        except Exception:
            continue
    if fc:
        if not arcpy.Exists(fc):
            raise SystemExit('--fc 指定的数据不存在: %s' % fc)
        lyr = map_obj.addDataFromPath(fc)
        try:
            lyr.name = layer_name
        except Exception:
            pass
        return lyr
    raise SystemExit('地图[%s]中未找到图层[%s]，可用 --fc 指定数据源路径'
                     % (getattr(map_obj, 'name', '?'), layer_name))


# ------------------------------------------------------------- CLI --------
def main(argv=None):
    ap = argparse.ArgumentParser(
        description='县级界线「玫红虚线+双粉晕」渐变渲染（免模板一键套用）')
    ap.add_argument('--map', default=None, help='目标地图名（默认当前活动地图）')
    ap.add_argument('--layer', default='县界', help='目标图层名（默认 县界）')
    ap.add_argument('--fc', default=None,
                    help='数据源FC路径（仅当目标图层不存在时自动添加）')
    args = ap.parse_args(argv)

    aprx = arcpy.mp.ArcGISProject('CURRENT')
    if args.map:
        maps = aprx.listMaps(args.map)
        if not maps:
            raise SystemExit('未找到地图: %s' % args.map)
        m = maps[0]
    else:
        m = aprx.activeMap

    lyr = ensure_layer(m, args.layer, args.fc)
    ok = apply_to_layer(lyr)
    print('[done] 渐变县界渲染%s' % ('完成' if ok else '异常，请检查上方回读详情'))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
