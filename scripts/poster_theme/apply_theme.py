# -*- coding: utf-8 -*-
r"""
apply_theme.py
==============
把海报级艺术化主题配色应用到指定 ArcGIS Pro 工程的已有图层上。

通过 arcgis-pro-bridge 的 execute_arcpy_code 导入调用，工程对象使用桥接器注入的
arcgis_project；也可用 ArcGIS Pro Python 直接执行，传入工程路径和 JSON 配置。

命令行示例：
    python apply_theme.py <path-to-project-copy.aprx> '{"theme":"noir","background":true,"layers":[
        {"name":"城市道路","role":"road","grade_field":"道路等级",
         "grade_mapping":{"高速":"motorway","国道":"primary","省道":"secondary",
                          "县道":"tertiary","乡村道":"residential"}},
        {"name":"河流水面","role":"water"},
        {"name":"公园绿地","role":"parks"}
    ]}'

角色 role 取值：
    water / parks                          -> 面要素，SimpleRenderer 纯色填充
    road                                    -> 线要素，有 grade_field 则分5档，无则单色
    road_motorway / road_primary /          -> 线要素，单独图层用对应档位单色
    road_secondary / road_tertiary /
    road_residential

主题键 -> 角色对应：
    bg            -> 地图背景色（改 Map CIM backgroundColor）
    water         -> 水系面
    parks         -> 绿地面
    road_motorway / road_primary / road_secondary / road_tertiary / road_residential
                  -> 道路 5 档
    road_default  -> 道路无等级字段时的统一色

依赖：仅 arcpy + 标准库（json/os/sys）。不需要 osmnx/geopandas/matplotlib。
"""

import json
import os
import re
import sys

_HEX_COLOR_RE = re.compile(r'^#?(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$')


# =========================================
# 颜色工具（不依赖 arcpy，可独立验证）
# =========================================

def hex_to_rgb(hex_str):
    """
    hex 颜色字符串 -> [R, G, B] (0-255)。

    支持 '#RRGGBB' / 'RRGGBB' / '#RGB' / 'RGB' 格式。
    解析失败时抛 ValueError（调用方负责捕获）。
    """
    if not isinstance(hex_str, str):
        raise ValueError("颜色格式无效: %r（需字符串 #RRGGBB）" % (hex_str,))
    raw = hex_str.strip()
    if not _HEX_COLOR_RE.match(raw):
        raise ValueError("颜色格式无效: %r（需 #RRGGBB 或 #RGB）" % hex_str)
    s = raw.lstrip('#')
    if len(s) == 3:
        s = ''.join(c * 2 for c in s)
    return [int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16)]


# =========================================
# 主题加载（不依赖 arcpy，可独立验证）
# =========================================

# 角色取值白名单
VALID_ROLES = {
    'water', 'parks', 'road',
    'road_motorway', 'road_primary', 'road_secondary',
    'road_tertiary', 'road_residential',
}

# 道路分档档位 -> 主题键
ROAD_GRADE_KEYS = {
    'motorway': 'road_motorway',
    'primary': 'road_primary',
    'secondary': 'road_secondary',
    'tertiary': 'road_tertiary',
    'residential': 'road_residential',
}


def load_theme(theme_name, themes_dir):
    """
    加载主题 JSON。

    Args:
        theme_name: 主题名（不含 .json，如 'noir'）
        themes_dir: themes 目录绝对路径

    Returns:
        dict，主题 JSON 解析结果。

    Raises:
        FileNotFoundError: 主题文件不存在。
        ValueError: 主题 JSON 解析失败。
    """
    # 防路径穿越（含 Windows 盘符相对路径如 "D:evil" 与符号链接逃逸）
    if not isinstance(theme_name, str) or not theme_name or theme_name in ('.', '..'):
        raise ValueError("主题名无效: %r" % (theme_name,))
    if (':' in theme_name or '/' in theme_name or '\\' in theme_name
            or os.path.sep in theme_name or '..' in theme_name):
        raise ValueError("主题名含非法路径字符，疑似路径穿越: %r" % theme_name)
    base_dir = os.path.realpath(themes_dir)
    path = os.path.realpath(os.path.join(base_dir, theme_name + '.json'))
    try:
        inside = os.path.commonpath([base_dir, path]) == base_dir
    except ValueError:
        inside = False
    if not inside:
        raise ValueError("主题路径越界: %r" % theme_name)
    if not os.path.isfile(path):
        raise FileNotFoundError("主题文件不存在: %s" % path)
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        raise ValueError("主题 JSON 解析失败 (%s): %s" % (path, e))


def get_role_color(theme, role):
    """
    从主题取某角色对应的 hex 颜色。

    Args:
        theme: 主题 dict
        role: 角色名（water/parks/road/road_motorway 等）

    Returns:
        hex 字符串（如 '#0A0A0A'）。

    Raises:
        KeyError: 角色在主题中无对应键。
    """
    if role in theme:
        return theme[role]
    if role == 'road':
        return theme['road_default']
    raise KeyError("角色 %r 在主题中无对应颜色键" % role)


# =========================================
# 配置解析（不依赖 arcpy，可独立验证）
# =========================================

def parse_config(config_json_str, themes_dir):
    """
    解析 JSON 配置块 + 加载主题，返回 (config_dict, theme_dict)。

    执行全部输入校验，校验失败时抛 ValueError（含可读错误信息）。

    Returns:
        (config, theme)
    """
    # 1. 解析 JSON
    try:
        config = json.loads(config_json_str)
    except json.JSONDecodeError as e:
        raise ValueError("配置 JSON 解析失败: %s" % e)
    if not isinstance(config, dict):
        raise ValueError("配置必须是 JSON 对象")

    # 2. theme 必需
    theme_name = config.get('theme')
    if not theme_name:
        raise ValueError("缺少必需字段 'theme'（主题名，如 'noir'）")
    theme = load_theme(theme_name, themes_dir)

    # 3. background 可选，默认 true
    background = config.get('background', True)
    if not isinstance(background, bool):
        raise ValueError("字段 'background' 必须是布尔值")

    # 4. layers 必需，非空数组
    layers = config.get('layers')
    if not isinstance(layers, list) or len(layers) == 0:
        raise ValueError("缺少必需字段 'layers'（图层-角色映射数组）或为空")

    # 5. 逐个校验 layer
    for i, layer in enumerate(layers):
        if not isinstance(layer, dict):
            raise ValueError("layers[%d] 不是 JSON 对象" % i)
        name = layer.get('name')
        if not name:
            raise ValueError("layers[%d] 缺少 'name'" % i)
        role = layer.get('role')
        if role not in VALID_ROLES:
            raise ValueError(
                "layers[%d] (%s) 的 role 无效: %r（合法值: %s）"
                % (i, name, role, sorted(VALID_ROLES)))
        grade_field = layer.get('grade_field')
        grade_mapping = layer.get('grade_mapping')
        if role == 'road' and grade_field:
            if not isinstance(grade_mapping, dict) or not grade_mapping:
                raise ValueError(
                    "layers[%d] (%s) 有 grade_field 则必须提供非空 grade_mapping"
                    % (i, name))
            for field_val, grade in grade_mapping.items():
                if grade not in ROAD_GRADE_KEYS:
                    raise ValueError(
                        "layers[%d] (%s) grade_mapping 的档位无效: %r（合法值: %s）"
                        % (i, name, grade, sorted(ROAD_GRADE_KEYS.keys())))
        custom_color = layer.get('color')
        if custom_color is not None:
            if not isinstance(custom_color, str):
                raise ValueError("layers[%d] (%s) 的 color 必须是十六进制颜色字符串" % (i, name))
            hex_to_rgb(custom_color)
        width = layer.get('width')
        if width is not None:
            if isinstance(width, bool) or not isinstance(width, (int, float)) or width <= 0:
                raise ValueError("layers[%d] (%s) 的 width 必须是正数" % (i, name))
        grade_widths = layer.get('grade_widths')
        if grade_widths is not None:
            if not isinstance(grade_widths, dict):
                raise ValueError("layers[%d] (%s) 的 grade_widths 必须是 JSON 对象" % (i, name))
            for k, w in grade_widths.items():
                if isinstance(w, bool) or not isinstance(w, (int, float)) or w <= 0:
                    raise ValueError(
                        "layers[%d] (%s) grade_widths[%r] 必须是正数" % (i, name, k))
        stroke_width = layer.get('stroke_width')
        if stroke_width is not None:
            if isinstance(stroke_width, bool) or not isinstance(stroke_width, (int, float)) or stroke_width < 0:
                raise ValueError("layers[%d] (%s) 的 stroke_width 必须是非负数" % (i, name))
        keep_stroke = layer.get('keep_stroke')
        if keep_stroke is not None and not isinstance(keep_stroke, bool):
            raise ValueError("layers[%d] (%s) 的 keep_stroke 必须是布尔值" % (i, name))

    config['background'] = background
    return config, theme


# =========================================
# CIM 渲染层（依赖 arcpy）—— 复用 symbology-apply 已验证的 CIM 操作模式
# =========================================

import copy
try:
    import arcpy
except ImportError:
    # 系统无 arcpy（如纯逻辑验证场景）：置 None，CIM 函数调用时报错，
    # 不影响 hex_to_rgb/load_theme/get_role_color/parse_config 等纯逻辑导入。
    arcpy = None


def rgb_to_hsv(r, g, b):
    """RGB (0-255) -> HSV [H:0-360, S:0-100, V:0-100, A:100]"""
    r_n, g_n, b_n = r / 255.0, g / 255.0, b / 255.0
    cmax, cmin = max(r_n, g_n, b_n), min(r_n, g_n, b_n)
    delta = cmax - cmin
    if delta == 0:
        h = 0.0
    elif cmax == r_n:
        h = 60.0 * (((g_n - b_n) / delta) % 6)
    elif cmax == g_n:
        h = 60.0 * ((b_n - r_n) / delta + 2)
    else:
        h = 60.0 * ((r_n - g_n) / delta + 4)
    s = 0.0 if cmax == 0 else (delta / cmax) * 100.0
    v = cmax * 100.0
    return [round(h, 1), round(s, 1), round(v, 1), 100]


def make_cim_rgb_color(r, g, b, alpha=100, cim_version='V3'):
    """用 ArcGIS Pro CIM 工厂构造可序列化颜色。"""
    color = arcpy.cim.CreateCIMObjectFromClassName('CIMRGBColor', cim_version)
    color.values = [r, g, b, alpha]
    return color


def hex_to_cim_color(hex_str, cim_version='V3'):
    """hex -> CIMRGBColor 对象"""
    r, g, b = hex_to_rgb(hex_str)
    return make_cim_rgb_color(r, g, b, 100, cim_version)


def _set_symbol_color(sl, rgb):
    """给 CIMSolidFill/CIMSolidStroke 层设颜色，兼容 HSV 颜色类型。

    Fill 和 Stroke 的颜色属性接口相同，故统一一个函数。
    """
    if hasattr(sl, 'color') and sl.color is not None:
        if type(sl.color).__name__ == 'CIMHSVColor':
            sl.color.values = rgb_to_hsv(rgb[0], rgb[1], rgb[2])
        else:
            sl.color.values = [rgb[0], rgb[1], rgb[2], 100]


def apply_background_color(map_obj, theme, cim_version='V3'):
    """
    把主题 bg 色应用为目标地图的背景色。

    Map 对象不暴露 backgroundColor 属性，必须通过 CIM 修改。
    """
    hex_str = theme.get('bg')
    if not hex_str:
        print("  [跳过] 主题无 bg 键，不改背景色")
        return
    cim_map = map_obj.getDefinition(cim_version)
    cim_map.backgroundColor = hex_to_cim_color(hex_str, cim_version)
    map_obj.setDefinition(cim_map)
    print("  [OK] 地图背景色 -> %s (%s)" % (hex_str, theme.get('name', '?')))


def _ensure_simple_renderer(cim, geom_kind, cim_version='V3'):
    """确保 cim.renderer 为带 symbol 的 CIMSimpleRenderer（兼容原为 UniqueValue/ClassBreaks 等渲染器）。"""
    renderer = cim.renderer
    if hasattr(renderer, 'symbol') and renderer.symbol is not None:
        return renderer

    base_symbol = None
    if getattr(renderer, 'defaultSymbol', None) is not None:
        base_symbol = copy.deepcopy(renderer.defaultSymbol)
    elif getattr(renderer, 'groups', None):
        for grp in renderer.groups:
            classes = getattr(grp, 'classes', None) or []
            if classes and getattr(classes[0], 'symbol', None) is not None:
                base_symbol = copy.deepcopy(classes[0].symbol)
                break
    elif getattr(renderer, 'breaks', None):
        if renderer.breaks and getattr(renderer.breaks[0], 'symbol', None) is not None:
            base_symbol = copy.deepcopy(renderer.breaks[0].symbol)

    if base_symbol is None:
        base_symbol = arcpy.cim.CreateCIMObjectFromClassName('CIMSymbolReference', cim_version)
        if geom_kind == 'polygon':
            sym = arcpy.cim.CreateCIMObjectFromClassName('CIMPolygonSymbol', cim_version)
            fill = arcpy.cim.CreateCIMObjectFromClassName('CIMSolidFill', cim_version)
            fill.color = make_cim_rgb_color(0, 0, 0, 100, cim_version)
            sym.symbolLayers = [fill]
        else:
            sym = arcpy.cim.CreateCIMObjectFromClassName('CIMLineSymbol', cim_version)
            stroke = arcpy.cim.CreateCIMObjectFromClassName('CIMSolidStroke', cim_version)
            stroke.color = make_cim_rgb_color(0, 0, 0, 100, cim_version)
            stroke.width = 1.0
            sym.symbolLayers = [stroke]
        base_symbol.symbol = sym

    simple = arcpy.cim.CreateCIMObjectFromClassName('CIMSimpleRenderer', cim_version)
    simple.symbol = base_symbol
    cim.renderer = simple
    return simple


def apply_polygon_fill(lyr, hex_str, cim_version='V3', stroke_width=0, keep_stroke=False):
    """
    把面图层的渲染器设为 SimpleRenderer + CIMSolidFill 纯色填充。
    默认去描边（stroke_width=0）；可通过 keep_stroke=True 保留原描边或用 stroke_width 指定线宽。
    """
    cim = lyr.getDefinition(cim_version)
    renderer = _ensure_simple_renderer(cim, 'polygon', cim_version)
    old_symbol = copy.deepcopy(renderer.symbol)
    poly_sym = old_symbol.symbol if hasattr(old_symbol, 'symbol') else old_symbol

    rgb = hex_to_rgb(hex_str)
    for sl in getattr(poly_sym, 'symbolLayers', []):
        sl_type = type(sl).__name__
        if sl_type == 'CIMSolidFill':
            _set_symbol_color(sl, rgb)
        elif sl_type == 'CIMSolidStroke' and not keep_stroke:
            sl.width = float(stroke_width)

    renderer.symbol = old_symbol
    lyr.setDefinition(cim)
    stroke_note = "keep_stroke" if keep_stroke else ("stroke_width=%s" % stroke_width)
    print("    [OK] 面填充 -> %s (%s)" % (hex_str, stroke_note))


def apply_line_single(lyr, hex_str, width=1.0, cim_version='V3'):
    """
    把线图层设为 SimpleRenderer + CIMSolidStroke 单色。
    """
    cim = lyr.getDefinition(cim_version)
    renderer = _ensure_simple_renderer(cim, 'line', cim_version)
    old_symbol = copy.deepcopy(renderer.symbol)
    line_sym = old_symbol.symbol if hasattr(old_symbol, 'symbol') else old_symbol

    rgb = hex_to_rgb(hex_str)
    for sl in getattr(line_sym, 'symbolLayers', []):
        if type(sl).__name__ == 'CIMSolidStroke':
            _set_symbol_color(sl, rgb)
            sl.width = width

    renderer.symbol = old_symbol
    lyr.setDefinition(cim)
    print("    [OK] 线单色 -> %s (width=%s)" % (hex_str, width))


def apply_line_graded(
    lyr,
    theme,
    grade_field,
    grade_mapping,
    cim_version='V3',
    grade_widths=None,
    default_width=None,
):
    """
    把线图层设为 UniqueValueRenderer，按 grade_field 分档。
    未在 grade_mapping 中的字段值落到 road_default；可选按 grade_widths / default_width 调整线宽。
    """
    # 1. 读字段唯一值
    field_vals = set()
    with arcpy.da.SearchCursor(lyr, [grade_field]) as cur:
        for row in cur:
            if row[0] is not None:
                field_vals.add(str(row[0]).strip())
    field_vals = sorted(field_vals)

    # 2. 确保 UniqueValueRenderer
    cim = lyr.getDefinition(cim_version)
    if not hasattr(cim.renderer, 'groups'):
        old_symbol = copy.deepcopy(cim.renderer.symbol)
        cim.renderer = arcpy.cim.CreateCIMObjectFromClassName('CIMUniqueValueRenderer', cim_version)
        cim.renderer.defaultSymbol = old_symbol
        cim.renderer.fields = [grade_field]
        # 清除 valueExpressionInfo，否则 Pro 优先走表达式路径而非 fields，
        # 空表达式会导致所有 class 匹配失效、渲染器无字段
        cim.renderer.valueExpressionInfo = None
        lyr.setDefinition(cim)
        cim = lyr.getDefinition(cim_version)

    renderer = cim.renderer
    # 确保渲染器知道按哪个字段分类（无论新建还是已有渲染器都必须设置）
    renderer.fields = [grade_field]
    # 清除 valueExpressionInfo，否则 Pro 优先走表达式路径而非 fields，
    # 空表达式会导致所有 class 匹配失效、渲染器无字段（symbology-apply 经验）
    renderer.valueExpressionInfo = None
    default_symbol = copy.deepcopy(renderer.defaultSymbol) if renderer.defaultSymbol else None
    if default_symbol is None:
        # 图层无 defaultSymbol（合法但少见），无法作为各分类的兜底符号基础。
        # 报错而非后续 None.symbol 抛 AttributeError，让调用方能定位问题。
        raise ValueError("图层 %r 的渲染器无 defaultSymbol，无法构造分档渲染器。"
                         "请先给该图层设一个基础符号再重试。" % lyr.name)

    # 3. 构建分组
    group = arcpy.cim.CreateCIMObjectFromClassName('CIMUniqueValueGroup', cim_version)
    group.heading = grade_field
    group.classes = []

    matched = 0
    unmatched = 0
    for val in field_vals:
        grade = grade_mapping.get(val)
        theme_key = ROAD_GRADE_KEYS.get(grade) if grade else None
        cls = arcpy.cim.CreateCIMObjectFromClassName('CIMUniqueValueClass', cim_version)
        uv = arcpy.cim.CreateCIMObjectFromClassName('CIMUniqueValue', cim_version)
        uv.fieldValues = [val]
        cls.values = [uv]
        cls.label = val
        cls.visible = True

        sym = copy.deepcopy(default_symbol)
        # 决定用哪个主题键的颜色与可选线宽
        use_key = theme_key if (theme_key and theme_key in theme) else 'road_default'
        chosen_width = None
        if isinstance(grade_widths, dict):
            for k in (val, grade, use_key, 'default', 'road_default'):
                if k is not None and k in grade_widths:
                    chosen_width = float(grade_widths[k])
                    break
        if chosen_width is None and default_width is not None:
            chosen_width = float(default_width)
        line_sym = sym.symbol if hasattr(sym, 'symbol') else sym
        if use_key in theme:
            rgb = hex_to_rgb(theme[use_key])
            for sl in getattr(line_sym, 'symbolLayers', []):
                if type(sl).__name__ == 'CIMSolidStroke':
                    _set_symbol_color(sl, rgb)
                    if chosen_width is not None:
                        sl.width = chosen_width
            if theme_key and theme_key in theme:
                matched += 1
            else:
                unmatched += 1
        elif chosen_width is not None:
            for sl in getattr(line_sym, 'symbolLayers', []):
                if type(sl).__name__ == 'CIMSolidStroke':
                    sl.width = chosen_width
        cls.symbol = sym
        group.classes.append(cls)

    renderer.groups = [group]
    lyr.setDefinition(cim)
    print("    [OK] 线分档 -> 匹配 %d / 未匹配 %d（用 road_default）" % (matched, unmatched))


# =========================================
# 主流程
# =========================================

def resolve_map(aprx, map_name=None):
    """选择唯一目标地图；工程含多个地图时要求显式提供名称。"""
    matches = aprx.listMaps()
    if map_name:
        matches = [item for item in matches if item.name == map_name]
    if len(matches) != 1:
        raise ValueError("工程地图数量为 %d，请提供唯一的 map_name" % len(matches))
    return matches[0]


def find_layer_by_name(map_obj, name):
    """按精确名称查找唯一图层。"""
    matches = [lyr for lyr in map_obj.listLayers() if lyr.name == name]
    if len(matches) != 1:
        raise ValueError("名称为 %r 的图层数量为 %d，必须唯一" % (name, len(matches)))
    return matches[0]


def apply_theme_main(config_json_str, themes_dir, aprx, map_name=None, cim_version='V3'):
    """
    主入口：解析配置 -> 加载主题 -> 应用背景色 + 各图层渲染。

    Returns:
        dict，结果摘要
    """
    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro Python 环境中运行")
    if aprx.isReadOnly:
        raise RuntimeError("工程为只读；请先另存副本并重新打开副本")
    config, theme = parse_config(config_json_str, themes_dir)
    map_obj = resolve_map(aprx, map_name)
    print("=" * 50)
    print("主题: %s (%s)" % (config['theme'], theme.get('name', '?')))
    print("=" * 50)

    summary = {'theme': config['theme'], 'project': aprx.filePath,
               'map': map_obj.name, 'background': None, 'layers': []}

    # 2. 背景色
    if config['background']:
        apply_background_color(map_obj, theme, cim_version)
        summary['background'] = theme.get('bg', '')

    # 3. 各图层
    for layer_cfg in config['layers']:
        name = layer_cfg['name']
        role = layer_cfg['role']
        print("\n处理图层: %s (role=%s)" % (name, role))
        lyr = find_layer_by_name(map_obj, name)
        shape_type = arcpy.Describe(lyr).shapeType
        if role in ('water', 'parks') and shape_type != 'Polygon':
            raise ValueError("图层 %r 必须是面图层，实际为 %s" % (name, shape_type))
        if role.startswith('road') and shape_type != 'Polyline':
            raise ValueError("图层 %r 必须是线图层，实际为 %s" % (name, shape_type))
        if role in ('water', 'parks'):
            hex_str = layer_cfg.get('color') or get_role_color(theme, role)
            raw_sw = layer_cfg.get('stroke_width')
            stroke_width = 0.0 if raw_sw is None else float(raw_sw)
            raw_ks = layer_cfg.get('keep_stroke')
            keep_stroke = False if raw_ks is None else bool(raw_ks)
            apply_polygon_fill(
                lyr,
                hex_str,
                cim_version,
                stroke_width=stroke_width,
                keep_stroke=keep_stroke,
            )
            summary['layers'].append({
                'name': name,
                'role': role,
                'color': hex_str,
                'stroke_width': stroke_width,
                'keep_stroke': keep_stroke,
            })
        elif role == 'road':
            grade_field = layer_cfg.get('grade_field')
            if grade_field:
                apply_line_graded(
                    lyr,
                    theme,
                    grade_field,
                    layer_cfg['grade_mapping'],
                    cim_version,
                    grade_widths=layer_cfg.get('grade_widths'),
                    default_width=layer_cfg.get('width'),
                )
                summary['layers'].append({'name': name, 'role': role,
                                         'grade_field': grade_field})
            else:
                hex_str = layer_cfg.get('color') or get_role_color(theme, 'road')
                raw_w = layer_cfg.get('width')
                line_width = 1.0 if raw_w is None else float(raw_w)
                apply_line_single(lyr, hex_str, width=line_width, cim_version=cim_version)
                summary['layers'].append({'name': name, 'role': role, 'color': hex_str, 'width': line_width})
        elif role in ('road_motorway', 'road_primary', 'road_secondary',
                      'road_tertiary', 'road_residential'):
            hex_str = layer_cfg.get('color') or get_role_color(theme, role)
            raw_w = layer_cfg.get('width')
            line_width = 1.0 if raw_w is None else float(raw_w)
            apply_line_single(lyr, hex_str, width=line_width, cim_version=cim_version)
            summary['layers'].append({'name': name, 'role': role, 'color': hex_str, 'width': line_width})

    aprx.save()

    # 4. 摘要
    print("\n" + "=" * 50)
    print("完成: %d 个图层" % len(summary['layers']))
    print("=" * 50)
    return summary


if __name__ == '__main__':
    if len(sys.argv) < 3:
        print("用法: python apply_theme.py <工程.aprx> '<JSON配置块>' [地图名]")
        sys.exit(1)
    _SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
    _THEMES_DIR = os.path.join(_SCRIPT_DIR, '..', '..', 'assets', 'poster_theme', 'themes')
    _PROJECT = arcpy.mp.ArcGISProject(os.path.abspath(sys.argv[1]))
    _MAP_NAME = sys.argv[3] if len(sys.argv) > 3 else None
    _RESULT = apply_theme_main(sys.argv[2], _THEMES_DIR, _PROJECT, _MAP_NAME)
    print(json.dumps(_RESULT, ensure_ascii=False, indent=2))
