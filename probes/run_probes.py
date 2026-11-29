#!/usr/bin/env python3
"""验收探针：flask.route_audit.audit_routes"""
import sys, time, traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

RESULTS = []
def check(name):
    def deco(fn):
        RESULTS.append((name, fn)); return fn
    return deco

def build_app():
    from flask import Flask
    from werkzeug.routing import Rule
    app = Flask("probe_app")
    app.url_map.add(Rule("/dup", endpoint="a", methods=["GET"]))
    app.url_map.add(Rule("/dup", endpoint="b", methods=["GET"]))
    app.url_map.add(Rule("/ep", endpoint="c", methods=["GET"]))
    app.url_map.add(Rule("/ep/<int:x>", endpoint="c", methods=["GET"]))
    app.url_map.add(Rule("/d", endpoint="d", methods=["GET"], defaults={"page": 1}))
    app.url_map.add(Rule("/d", endpoint="e", methods=["GET"]))
    return app

@check("返回三段结构")
def c1():
    from flask.route_audit import audit_routes
    out = audit_routes(build_app())
    assert isinstance(out, dict)
    assert set(out) == {"routes", "conflicts", "stats"}, out.keys()

@check("routes 字段与排序")
def c2():
    from flask.route_audit import audit_routes
    out = audit_routes(build_app())
    rows = out["routes"]
    assert rows and all(set(r) == {"rule", "endpoint", "methods", "defaults"} for r in rows)
    assert [r["rule"] for r in rows] == sorted(r["rule"] for r in rows)
    assert "HEAD" not in sum((r["methods"] for r in rows), [])
    d = [r for r in rows if r["rule"] == "/d" and r["endpoint"] == "d"][0]
    assert d["defaults"] == ["page"]

@check("冲突码覆盖 shadowed/endpoint_taken")
def c3():
    from flask.route_audit import audit_routes
    codes = {c["code"] for c in audit_routes(build_app())["conflicts"]}
    assert "shadowed" in codes, codes
    assert "endpoint_taken" in codes, codes
    for c in audit_routes(build_app())["conflicts"]:
        assert set(c) >= {"code", "rule", "endpoints"}

@check("stats 自洽")
def c4():
    from flask.route_audit import audit_routes
    out = audit_routes(build_app())
    st = out["stats"]
    assert set(st) >= {"rules", "endpoints", "conflicts", "by_code"}
    assert st["rules"] == len(out["routes"])
    assert sum(st["by_code"].values()) == len(out["conflicts"])

@check("幂等、不改映射、类型校验")
def c5():
    from flask.route_audit import audit_routes
    app = build_app()
    n = len(list(app.url_map.iter_rules()))
    a, b = audit_routes(app), audit_routes(app)
    assert a == b
    assert len(list(app.url_map.iter_rules())) == n
    try:
        audit_routes(object())
    except TypeError:
        pass
    else:
        raise AssertionError("非 Flask 对象未抛 TypeError")

@check("200 条规则 1 秒内")
def c6():
    from flask import Flask
    from werkzeug.routing import Rule
    from flask.route_audit import audit_routes
    app = Flask("perf_app")
    for i in range(200):
        app.url_map.add(Rule(f"/p{i}", endpoint=f"e{i}"))
    t = time.time(); audit_routes(app); dt = time.time() - t
    assert dt < 1.0, dt


@check("CI 门禁按冲突码判定")
def c7():
    from flask.route_audit import audit_routes, gate
    conflicts = audit_routes(build_app())["conflicts"]
    hit = gate(conflicts, fail_on=("shadowed",))
    assert set(hit) == {"failed", "matched"} and hit["failed"] is True
    assert hit["matched"] == ["shadowed"], hit
    ok = gate(conflicts, fail_on=())
    assert ok["failed"] is False and ok["matched"] == []
    assert gate([], fail_on=("shadowed",))["failed"] is False

@check("路由对照表格式与稳定排序")
def c8():
    from flask.route_audit import audit_routes, route_table
    app = build_app()
    lines = route_table(app)
    assert isinstance(lines, list) and all(isinstance(x, str) for x in lines)
    assert len(lines) == len(audit_routes(app)["routes"])
    assert lines == sorted(lines)
    assert any("-> c" in l for l in lines), lines
    assert all(l.count("->") == 1 for l in lines)
    import time
    app2 = build_app()
    from werkzeug.routing import Rule
    for i in range(300):
        app2.url_map.add(Rule(f"/q{i}", endpoint=f"q{i}", methods=["GET"]))
    t = time.time(); route_table(app2); assert time.time() - t < 0.5

def main():
    ok = 0
    for name, fn in RESULTS:
        try:
            fn(); print(f"  PASS  {name}"); ok += 1
        except Exception as e:
            print(f"  FAIL  {name}: {type(e).__name__}: {e}")
    print(f"\n探针结果：{ok}/{len(RESULTS)}")
    return 0 if ok == len(RESULTS) else 1

if __name__ == "__main__":
    sys.exit(main())
