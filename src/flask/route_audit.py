"""路由体检：把 ``app.url_map`` 聚合成结构化的冲突报告与 CI 门禁。

只读 ``app.url_map``，不修改 Flask 应用或蓝图的任何既有行为。
"""

from __future__ import annotations

import typing as t

from .app import Flask

# 自动附加、不体现业务语义的方法，报告中统一剔除
_IMPLICIT_METHODS = {"HEAD", "OPTIONS"}

# 已知冲突码，保证 stats.by_code 结构稳定
_CONFLICT_CODES = ("shadowed", "endpoint_taken", "defaults_hidden")


def _check_app(app: t.Any) -> None:
    if not isinstance(app, Flask):
        raise TypeError(
            f"audit_routes 需要 Flask 应用对象，收到 {type(app).__name__!r}"
        )


def _methods_of(rule: t.Any) -> list[str]:
    methods = set(rule.methods or ()) - _IMPLICIT_METHODS
    return sorted(methods)


def _collect_routes(app: Flask) -> list[dict[str, t.Any]]:
    routes = []
    for rule in app.url_map.iter_rules():
        defaults = rule.defaults or {}
        routes.append(
            {
                "rule": rule.rule,
                "endpoint": rule.endpoint,
                "methods": _methods_of(rule),
                "defaults": sorted(defaults),
            }
        )
    routes.sort(key=lambda r: (r["rule"], r["endpoint"]))
    return routes


def _find_conflicts(app: Flask) -> list[dict[str, t.Any]]:
    rules = list(app.url_map.iter_rules())
    conflicts: list[dict[str, t.Any]] = []

    # 按 rule 字符串分组，检测同路径下的方法重叠与 defaults 遮挡
    by_rule: dict[str, list[t.Any]] = {}
    for rule in rules:
        by_rule.setdefault(rule.rule, []).append(rule)

    for rule_str, group in by_rule.items():
        # shadowed / defaults_hidden：同一 rule 下两两比较
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                if a.endpoint == b.endpoint:
                    continue
                shared = sorted(
                    (set(a.methods or ()) & set(b.methods or ()))
                    - _IMPLICIT_METHODS
                )
                if not shared:
                    continue
                endpoints = sorted({a.endpoint, b.endpoint})
                a_defaults = bool(a.defaults)
                b_defaults = bool(b.defaults)
                if a_defaults != b_defaults:
                    conflicts.append(
                        {
                            "code": "defaults_hidden",
                            "rule": rule_str,
                            "endpoints": endpoints,
                        }
                    )
                else:
                    conflicts.append(
                        {
                            "code": "shadowed",
                            "rule": rule_str,
                            "endpoints": endpoints,
                        }
                    )

    # endpoint_taken：同一 endpoint 挂在多个不同 rule 上
    rules_by_endpoint: dict[str, set[str]] = {}
    for rule in rules:
        rules_by_endpoint.setdefault(rule.endpoint, set()).add(rule.rule)

    for endpoint, rule_strs in rules_by_endpoint.items():
        if len(rule_strs) > 1:
            conflicts.append(
                {
                    "code": "endpoint_taken",
                    "rule": sorted(rule_strs)[0],
                    "endpoints": [endpoint],
                }
            )

    conflicts.sort(key=lambda c: (c["code"], c["rule"], c["endpoints"]))
    return conflicts


def audit_routes(app: Flask) -> dict[str, t.Any]:
    """审计 Flask 应用的 URL 映射，返回 routes / conflicts / stats 三段报告。

    幂等且只读：不改动 ``app.url_map``。非 Flask 对象抛 ``TypeError``。
    """
    _check_app(app)

    routes = _collect_routes(app)
    conflicts = _find_conflicts(app)

    by_code = {code: 0 for code in _CONFLICT_CODES}
    for conflict in conflicts:
        by_code[conflict["code"]] += 1

    stats = {
        "rules": len(routes),
        "endpoints": len({r["endpoint"] for r in routes}),
        "conflicts": len(conflicts),
        "by_code": by_code,
    }
    return {"routes": routes, "conflicts": conflicts, "stats": stats}


def gate(
    conflicts: list[dict[str, t.Any]],
    fail_on: t.Iterable[str] = ("shadowed", "endpoint_taken"),
) -> dict[str, t.Any]:
    """CI 门禁：直接消费 ``audit_routes`` 的 conflicts，按冲突码判定。"""
    fail_set = set(fail_on)
    matched = sorted({c["code"] for c in conflicts if c["code"] in fail_set})
    return {"failed": bool(matched), "matched": matched}


def route_table(app: Flask) -> list[str]:
    """每个规则一行文本：``METHODS RULE -> ENDPOINT``，按 (rule, endpoint) 排序。"""
    lines = []
    for row in _collect_routes(app):
        methods = ",".join(row["methods"]) if row["methods"] else "ANY"
        lines.append(f"{methods} {row['rule']} -> {row['endpoint']}")
    return lines
