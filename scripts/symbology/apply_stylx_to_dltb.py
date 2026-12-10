# -*- coding: utf-8 -*-
"""把 .stylx 中的完整矢量符号按字段值应用到指定 ArcGIS Pro 工程图层。"""

import argparse
import copy
import json
import sqlite3
from pathlib import Path

try:
    import arcpy
except ImportError:
    arcpy = None


def dict_to_cim(obj, cim_version="V3", class_name=None):
    """递归把 stylx JSON 对象转换为可序列化的 CIM 对象。"""
    if not isinstance(obj, dict):
        return obj
    name = obj.get("type", class_name)
    if not name:
        return obj
    cim_obj = arcpy.cim.CreateCIMObjectFromClassName(name, cim_version)
    for key, value in obj.items():
        if key == "type":
            continue
        if isinstance(value, dict):
            value = dict_to_cim(value, cim_version)
        elif isinstance(value, list):
            value = [dict_to_cim(item, cim_version) if isinstance(item, dict) else item for item in value]
        setattr(cim_obj, key, value)
    return cim_obj


def split_top_level_json(text):
    """切分 stylx CONTENT 字段中连续存放的顶层 JSON 对象（正确处理字符串内的花括号与转义）。"""
    parts, depth, start = [], 0, None
    in_str, esc = False, False
    for index, char in enumerate(text):
        if in_str:
            if esc:
                esc = False
            elif char == "\\":
                esc = True
            elif char == '"':
                in_str = False
            continue
        if char == '"':
            in_str = True
        elif char == "{":
            if depth == 0:
                start = index
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0 and start is not None:
                parts.append(text[start:index + 1])
                start = None
    return parts


def load_stylx_symbols(stylx_path, symbol_type="Polygon Symbol", cim_version="V3", names=None):
    """读取指定类型的 stylx 符号，返回 ``{符号名: CIMSymbolReference}``。
    传入 ``names`` 时仅加载所需符号名，避免对大型 .stylx 全量反序列化未用符号。"""
    path = Path(stylx_path).resolve()
    if path.suffix.lower() != ".stylx" or not path.is_file():
        raise ValueError("样式库路径无效: %s" % path)

    want_names = sorted({str(n) for n in names}) if names is not None else None
    with sqlite3.connect(str(path)) as connection:
        if want_names is None:
            rows = connection.execute(
                "SELECT I.NAME, I.CONTENT FROM ITEMS I "
                "JOIN CLASSES C ON I.CLASS = C.id WHERE C.name = ?",
                (symbol_type,),
            ).fetchall()
        else:
            has_type = connection.execute(
                "SELECT 1 FROM ITEMS I JOIN CLASSES C ON I.CLASS = C.id WHERE C.name = ? LIMIT 1",
                (symbol_type,),
            ).fetchone()
            if not has_type:
                raise ValueError("样式库中没有 %r 类型的符号" % symbol_type)
            rows = []
            for start in range(0, len(want_names), 500):
                chunk = want_names[start:start + 500]
                if not chunk:
                    continue
                placeholders = ",".join("?" for _ in chunk)
                rows.extend(
                    connection.execute(
                        "SELECT I.NAME, I.CONTENT FROM ITEMS I "
                        "JOIN CLASSES C ON I.CLASS = C.id "
                        "WHERE C.name = ? AND I.NAME IN (%s)" % placeholders,
                        [symbol_type] + chunk,
                    ).fetchall()
                )

    symbols = {}
    for name, content in rows:
        parts = split_top_level_json(content.replace("\x00", "").strip())
        if not parts:
            raise ValueError("符号 %r 不含可解析的 CIM JSON" % name)
        symbol = dict_to_cim(json.loads(parts[0]), cim_version)
        reference = arcpy.cim.CreateCIMObjectFromClassName("CIMSymbolReference", cim_version)
        reference.symbol = symbol
        symbols[name] = reference
    if want_names is None and not symbols:
        raise ValueError("样式库中没有 %r 类型的符号" % symbol_type)
    return symbols


def _resolve_map(aprx, map_name=None):
    maps = aprx.listMaps()
    if map_name:
        maps = [item for item in maps if item.name == map_name]
    if len(maps) != 1:
        raise ValueError("工程地图数量为 %d，请提供唯一的 map_name" % len(maps))
    return maps[0]


def _resolve_layer(map_obj, layer_name):
    layers = [item for item in map_obj.listLayers() if item.name == layer_name]
    if len(layers) != 1:
        raise ValueError("名称为 %r 的图层数量为 %d，必须唯一" % (layer_name, len(layers)))
    return layers[0]


def apply_stylx_to_layer(
    aprx,
    stylx_path,
    layer_name,
    classify_field,
    symbol_type="Polygon Symbol",
    map_name=None,
    cim_version="V3",
):
    """应用完整 stylx 符号并保存调用方传入的工程对象。"""
    if arcpy is None:
        raise RuntimeError("必须在 ArcGIS Pro Python 环境中运行")
    if aprx.isReadOnly:
        raise RuntimeError("工程为只读；请先另存副本并重新打开副本")

    map_obj = _resolve_map(aprx, map_name)
    layer = _resolve_layer(map_obj, layer_name)
    fields = {field.name for field in arcpy.ListFields(layer)}
    if classify_field not in fields:
        raise ValueError("图层 %r 缺少字段 %r" % (layer_name, classify_field))

    values = sorted({str(row[0]).strip() for row in arcpy.da.SearchCursor(layer, [classify_field]) if row[0] is not None})
    if not values:
        raise ValueError("分类字段 %r 没有非空值" % classify_field)
    symbols = load_stylx_symbols(stylx_path, symbol_type, cim_version, names=values)

    cim = layer.getDefinition(cim_version)
    renderer = cim.renderer
    if not hasattr(renderer, "groups"):
        base_symbol = copy.deepcopy(renderer.symbol)
        renderer = arcpy.cim.CreateCIMObjectFromClassName("CIMUniqueValueRenderer", cim_version)
        renderer.defaultSymbol = base_symbol
        cim.renderer = renderer
    if renderer.defaultSymbol is None:
        raise ValueError("图层渲染器没有默认符号，无法构造唯一值分类")

    renderer.fields = [classify_field]
    renderer.valueExpressionInfo = None
    group = arcpy.cim.CreateCIMObjectFromClassName("CIMUniqueValueGroup", cim_version)
    group.heading = classify_field
    group.classes = []
    for value in values:
        item = arcpy.cim.CreateCIMObjectFromClassName("CIMUniqueValueClass", cim_version)
        unique_value = arcpy.cim.CreateCIMObjectFromClassName("CIMUniqueValue", cim_version)
        unique_value.fieldValues = [value]
        item.values = [unique_value]
        item.label = value
        item.visible = True
        item.symbol = copy.deepcopy(symbols.get(value, renderer.defaultSymbol))
        group.classes.append(item)

    renderer.groups = [group]
    layer.setDefinition(cim)
    applied = layer.getDefinition(cim_version).renderer.groups[0].classes
    if len(applied) != len(values):
        raise RuntimeError("符号写入验证失败: 期望 %d 类，实际 %d 类" % (len(values), len(applied)))
    aprx.save()

    unmatched = [value for value in values if value not in symbols]
    return {
        "project": aprx.filePath,
        "map": map_obj.name,
        "layer": layer.name,
        "classes": len(values),
        "matched": len(values) - len(unmatched),
        "unmatched": unmatched,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("project_path")
    parser.add_argument("stylx_path")
    parser.add_argument("layer_name")
    parser.add_argument("classify_field")
    parser.add_argument("--symbol-type", default="Polygon Symbol")
    parser.add_argument("--map-name")
    args = parser.parse_args()
    if arcpy is None:
        raise RuntimeError("必须使用 ArcGIS Pro Python 运行此脚本")
    project = arcpy.mp.ArcGISProject(str(Path(args.project_path).resolve()))
    result = apply_stylx_to_layer(
        project,
        args.stylx_path,
        args.layer_name,
        args.classify_field,
        args.symbol_type,
        args.map_name,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
