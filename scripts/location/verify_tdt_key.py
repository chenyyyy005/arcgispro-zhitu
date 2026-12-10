# -*- coding: utf-8 -*-
"""验证天地图服务端 Key 是否可用。
用法:
  python scripts/location/verify_tdt_key.py                 # 自动读环境变量 TIANDITU_KEY
  python scripts/location/verify_tdt_key.py --key <Key>     # 显式覆盖（仅当环境变量缺失/失效时）
返回: [OK] Key 有效 / [FAIL] + 诊断建议。退出码 0=有效 1=无效。
"""
import sys, os, argparse
import urllib.request, urllib.error

try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--key", default=None,
                   help="天地图服务端 Key（缺省自动读环境变量 TIANDITU_KEY；显式传入用于覆盖）")
    p.add_argument("--xy", default="209,106,8", help="测试瓦片 col,row,zoom（默认湖北孝昌 z8）")
    a = p.parse_args()
    key = a.key or os.environ.get("TIANDITU_KEY", "")
    if not key:
        print("[FAIL] 未提供 Key：--key 未传且环境变量 TIANDITU_KEY 为空/未配置。")
        print("       请先在本机设置环境变量 TIANDITU_KEY（在 console.tianditu.gov.cn 申请'服务端'类型 Key），或用 --key 覆盖。")
        return 1
    src = "环境变量 TIANDITU_KEY" if not a.key else "--key 参数"
    print("Key 来源: {} (长度 {})".format(src, len(key)))
    col, row, z = [int(x) for x in a.xy.split(",")]
    url = ("https://t0.tianditu.gov.cn/vec_w/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile"
           "&LAYER=vec&STYLE=default&FORMAT=tiles&TILEMATRIXSET=w"
           "&TILEMATRIX={z}&TILEROW={row}&TILECOL={col}&tk={k}").format(z=z, row=row, col=col, k=key)
    try:
        req = urllib.request.Request(url)  # 不带 UA：模拟服务端调用
        resp = urllib.request.urlopen(req, timeout=15)
        data = resp.read(4)
        if resp.status == 200 and data[:4] == b"\x89PNG":
            print("[OK] Key 有效，瓦片正常返回 PNG")
            return 0
        print("[FAIL] HTTP {s}, 返回开头: {d}".format(s=resp.status, d=data))
        return 1
    except urllib.error.HTTPError as e:
        body = e.read()[:200].decode("utf-8", "ignore")
        print("[FAIL] HTTP {c}: {b}".format(c=e.code, b=body))
        if "301001" in body:
            print("诊断: 301001 非法key -> Key 已失效或填错，让用户到 console.tianditu.gov.cn 重新申请服务端(Key 类型选'服务端')")
        elif e.code == 403:
            print("诊断: 403 -> 可能是浏览器端 Key 或配额限制，建议重申服务端 Key")
        return 1
    except Exception as e:
        print("[FAIL] {t}: {m}".format(t=type(e).__name__, m=e))
        print("诊断: 网络异常 -> 检查本机能否访问 t0.tianditu.gov.cn")
        return 1


if __name__ == "__main__":
    sys.exit(main())
