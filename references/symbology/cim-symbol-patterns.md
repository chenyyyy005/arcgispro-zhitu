# CIM 符号模式

仅在完整 stylx、渲染器深拷贝或颜色模型排错时读取。运行通道统一为
arcgis-pro-bridge.execute_arcpy_code，传入明确 project_path；代码使用桥接器注入的
arcgis_project，不使用 CURRENT、activeMap 或旧 run_arcpy 接口。ArcGIS Pro 3.x
统一使用 CIM V3。

## 可靠规则

1. 从图层取得 getDefinition("V3")，修改后调用 setDefinition。
2. 图层间复制 renderer 或 symbol 时必须 copy.deepcopy。
3. 新 CIM 对象使用 arcpy.cim.CreateCIMObjectFromClassName，不能直接调用 CIM 类构造器。
4. CIMUniqueValueClass.values 必须包含 CIMUniqueValue 对象，不能直接放字符串。
5. 每次写入后重新 getDefinition，并核对渲染器类型、字段和分类数量。
6. 工程所有目标图层成功后才 save；失败时不保存部分结果。

## 只替换颜色

目标图层已有正确唯一值渲染器、只需换色时，保留原符号结构并修改颜色层：

~~~python
def set_symbol_rgb(symbol_reference, rgb):
    symbol = getattr(symbol_reference, "symbol", symbol_reference)
    for layer in getattr(symbol, "symbolLayers", []):
        color = getattr(layer, "color", None)
        if color is None:
            continue
        if type(color).__name__ == "CIMHSVColor":
            import colorsys
            h, s, v = colorsys.rgb_to_hsv(*(value / 255 for value in rgb))
            color.values = [h * 360, s * 100, v * 100, 100]
        else:
            color.values = [*rgb, 100]
~~~

只修改与目标含义对应的 CIMSolidFill 或 CIMSolidStroke。字符标记、图案填充及多层线
可能包含多个颜色层，不能不加区分地全部改色。

## stylx 匹配诊断

`scripts/symbology/apply_stylx_to_dltb.py` 按“字段字符串值 = stylx 符号名”匹配。返回结果中的
unmatched 是真实未匹配值；优先修正符号名或建立有依据的辅助字段，不猜映射。

stylx 是 SQLite 文件，脚本从 ITEMS 与 CLASSES 表读取 CONTENT，再用 CIM 工厂递归构建
完整符号。字符标记显示为方块通常表示 fontFamilyName 对应字体未安装；先查实际符号
引用的字体，不把某个示例字体名称当成所有样式库的固定依赖。

## 图层间复制前检查

- 源、目标图层几何类型相同。
- 源渲染器依赖的字段在目标图层存在且含义一致。
- 分类字段值域兼容；否则复制渲染器可能成功，但目标要素全部落入默认符号。
- 保存副本后导出预览，检查图例分类、字符字体、透明度和最终尺寸。
