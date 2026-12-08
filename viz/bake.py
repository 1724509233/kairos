#!/usr/bin/env python3
"""把 data/ 当前数据「烤」进 viz/telemetry.html → 生成内嵌快照 viz/telemetry.baked.html。

用法：
    python viz/bake.py                     # data/ → viz/telemetry.baked.html
    python viz/bake.py --data 某目录 --out 某文件

纯 stdlib；对 data/ 只读，绝不修改数据文件。快照含真实遥测（用户行为元数据），
按数据本地化红线请勿入库（建议 .gitignore：viz/*.baked.html）。

baked-data 钩子 schema（页面优先读取；键缺失当空）：
    {"telemetry":[...], "events":[...], "priors":[...], "validation":[...],
     "proposed":[...], "corrections":[...],          ← 可选扩展
     "baked_at":"ISO 时间", "priorsMeta":{"built_from":[...]},
     "judgeParams":{...}}                            ← 决策参数（见下）

judgeParams（防漂移·单一真相源）：用 AST 从 kairos/adaptive/decision/judge.py
提取阈值/通道权重/公式常量注入（只读 judge.py，不碰数据目录）。页面下钻优先用
注入值；提取失败项记入 judgeParams.fallbacks，页面回退内置镜像并在烤制时告警。
"""
from __future__ import annotations

import argparse
import ast
import json
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATE = HERE / "telemetry.html"
MARK_START = '<script type="application/json" id="baked-data">'
MARK_END = "</script>"


def read_jsonl(path: Path) -> tuple[list[dict], int]:
    """JSONL → (rows, bad)；缺失 → ([], 0)；坏行跳过计数（与页面/审计面同口径）。"""
    if not path.exists():
        return [], 0
    rows: list[dict] = []
    bad = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            bad += 1
            continue
        if isinstance(d, dict):
            rows.append(d)
        else:
            bad += 1
    return rows, bad


def read_priors(path: Path) -> tuple[list[dict], list[str] | None]:
    """先验 JSON → (entries, built_from)；缺失/损坏 → ([], None)（快照不因缺文件失败）。"""
    if not path.exists():
        return [], None
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError):
        return [], None
    if isinstance(raw, list):
        return [e for e in raw if isinstance(e, dict)], None
    if isinstance(raw, dict) and isinstance(raw.get("entries"), list):
        entries = [e for e in raw["entries"] if isinstance(e, dict)]
        built_from = raw.get("built_from")
        return entries, built_from if isinstance(built_from, list) else None
    return [], None


# ---------------------------------------------------------------------------
# judge.py 参数提取（防漂移：阈值/权重/公式常量以 judge.py 为单一真相源）
# 只读解析；任何一项提不出来都记入 fallbacks（不猜、不静默——页面回退内置镜像，
# 烤制时打印告警）。页面侧：baked-data.judgeParams 优先，缺项回退 JUDGE_FALLBACK。
# ---------------------------------------------------------------------------

def _const_num(node: ast.AST) -> float | None:
    """AST 节点 → 数字常量（bool 不算）；非数字 → None。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
        return float(node.value)
    return None


def _nums_in_order(node: ast.AST) -> list[float]:
    """表达式内全部数字常量（源码顺序，深度优先）。"""
    out: list[float] = []

    def rec(x: ast.AST) -> None:
        for ch in ast.iter_child_nodes(x):
            c = _const_num(ch)
            if c is not None:
                out.append(c)
            else:
                rec(ch)

    rec(node)
    return out


def extract_judge_params(judge_path: Path) -> dict:
    """AST 解析 judge.py → 决策参数。

    返回：{"thresholds":{speak/probe/downgrade/uncertainty_delay/importance_override},
           "sourceWeights":{...}, "uncertaintyBonus":{...}, "defaultWeight":float|None,
           "formula":{urgent_mult/breakpoint_mult/aging_cap/aging_rate/cost_base/cost_focus/
                      unc_base/unc_conf_weight/unc_strength_weight/unc_breakpoint_factor/
                      speak_unc_cap},
           "fallbacks":[提取失败项]}
    """
    params: dict = {"thresholds": {}, "sourceWeights": {}, "uncertaintyBonus": {},
                    "defaultWeight": None, "formula": {}, "fallbacks": []}
    fallbacks = params["fallbacks"]
    if not judge_path.exists():
        fallbacks.append("judge.py 不存在")
        return params
    try:
        tree = ast.parse(judge_path.read_text(encoding="utf-8"))
    except (SyntaxError, UnicodeDecodeError) as e:
        fallbacks.append(f"judge.py 解析失败：{e}")
        return params

    # --- 模块级常量：分级阈值（*_THRESHOLD）与通道权重/噪声 dict ---
    # 注意带类型标注的赋值（SOURCE_WEIGHTS: dict[str, float] = {...}）是 AnnAssign
    for node in tree.body:
        if isinstance(node, ast.AnnAssign):
            if node.value is None or not isinstance(node.target, ast.Name):
                continue
            node = ast.Assign(targets=[node.target], value=node.value)
        elif not (isinstance(node, ast.Assign) and len(node.targets) == 1
                  and isinstance(node.targets[0], ast.Name)):
            continue
        name = node.targets[0].id
        try:
            if name.endswith("_THRESHOLD"):
                v = _const_num(node.value)
                if v is None:
                    raise ValueError("非数字常量")
                params["thresholds"][name.lower().replace("_threshold", "")] = v
            elif name == "SOURCE_WEIGHTS":
                params["sourceWeights"] = {str(k): float(v)
                                           for k, v in ast.literal_eval(node.value).items()}
            elif name == "SOURCE_UNCERTAINTY_BONUS":
                params["uncertaintyBonus"] = {str(k): float(v)
                                              for k, v in ast.literal_eval(node.value).items()}
        except Exception:  # noqa: BLE001 —— 单项失败不致命，记账回退
            fallbacks.append(name)

    # --- Judge.judge 方法内的公式常量 ---
    judge_fn = None
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef) and node.name == "Judge":
            for sub in node.body:
                if isinstance(sub, ast.FunctionDef) and sub.name == "judge":
                    judge_fn = sub
    if judge_fn is None:
        fallbacks.append("Judge.judge 方法")
        return params

    assigns: dict[str, list] = {}
    aug: dict[str, list] = {}
    for n in ast.walk(judge_fn):
        if isinstance(n, ast.Assign) and len(n.targets) == 1 and isinstance(n.targets[0], ast.Name):
            assigns.setdefault(n.targets[0].id, []).append(n.value)
        elif isinstance(n, ast.AugAssign) and isinstance(n.target, ast.Name):
            aug.setdefault(n.target.id, []).append(n)

    F = params["formula"]
    # cost = 0.20 + 0.30 * world.focus → [基础打断成本, 专注权重]
    if assigns.get("cost"):
        cs = _nums_in_order(assigns["cost"][0])
        if len(cs) == 2:
            F["cost_base"], F["cost_focus"] = cs
        else:
            fallbacks.append("cost 公式")
    # urgency = 1.5 if urgent else 1.0；*= 1.2（断点）；*= min(2.0, 1+0.015*age)（老化）
    if assigns.get("urgency"):
        v = assigns["urgency"][0]
        urgent_mult = _const_num(v.body) if isinstance(v, ast.IfExp) else None
        if urgent_mult is not None:
            F["urgent_mult"] = urgent_mult
        else:
            fallbacks.append("urgent_mult")
        for a in aug.get("urgency", []):
            c = _const_num(a.value)
            if c is not None:
                F["breakpoint_mult"] = c                      # urgency *= 1.2
            elif (isinstance(a.value, ast.Call) and getattr(a.value.func, "id", None) == "min"
                  and len(a.value.args) == 2):
                cap = _const_num(a.value.args[0])             # min(cap, 1 + rate*age)
                if cap is not None:
                    F["aging_cap"] = cap
                rate = None
                for n2 in ast.walk(a.value.args[1]):
                    if isinstance(n2, ast.BinOp) and isinstance(n2.op, ast.Mult):
                        for side in (n2.left, n2.right):
                            c2 = _const_num(side)
                            if c2 is not None and c2 != cap:
                                rate = c2
                                break
                    if rate is not None:
                        break
                if rate is not None:
                    F["aging_rate"] = rate
                else:
                    fallbacks.append("aging_rate")
            else:
                fallbacks.append("urgency 加成式")
    # unc = 0.10 + 0.55*(1−conf) + 0.25*(1−strength) + 噪声；断点 *= 0.7
    # 按结构匹配：Add 链里的纯常量项 → base；k*(1.0−ev.<attr>) 项 → 对应权重
    if assigns.get("unc"):
        def add_terms(node: ast.AST) -> list:
            if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
                return add_terms(node.left) + add_terms(node.right)
            return [node]

        def gap_weight(term: ast.AST, attr: str) -> float | None:
            if isinstance(term, ast.BinOp) and isinstance(term.op, ast.Mult):
                for a, b in ((term.left, term.right), (term.right, term.left)):
                    if (_const_num(a) is not None and isinstance(b, ast.BinOp)
                            and isinstance(b.op, ast.Sub)
                            and isinstance(b.right, ast.Attribute) and b.right.attr == attr):
                        return _const_num(a)
            return None

        terms = add_terms(assigns["unc"][0])
        base = next((c for c in (_const_num(t) for t in terms) if c is not None), None)
        if base is not None:
            F["unc_base"] = base
        else:
            fallbacks.append("unc_base")
        wc = next((w for w in (gap_weight(t, "confidence") for t in terms) if w is not None), None)
        ws = next((w for w in (gap_weight(t, "strength") for t in terms) if w is not None), None)
        if wc is not None:
            F["unc_conf_weight"] = wc
        else:
            fallbacks.append("unc_conf_weight")
        if ws is not None:
            F["unc_strength_weight"] = ws
        else:
            fallbacks.append("unc_strength_weight")
        for a in aug.get("unc", []):
            c = _const_num(a.value)
            if c is not None:
                F["unc_breakpoint_factor"] = c                # unc *= 0.7
            else:
                fallbacks.append("unc_breakpoint_factor")
    # 开口把握闸：unc <= 0.30（score >= SPEAK_THRESHOLD and unc <= 0.30 → 开口）
    cap = None
    for n in ast.walk(judge_fn):
        if isinstance(n, ast.Compare) and len(n.ops) == 1 and isinstance(n.ops[0], (ast.LtE, ast.Lt)):
            for side, other in ((n.left, n.comparators[0]), (n.comparators[0], n.left)):
                if isinstance(side, ast.Name) and side.id == "unc" and _const_num(other) is not None:
                    cap = _const_num(other)
                    break
        if cap is not None:
            break
    if cap is not None:
        F["speak_unc_cap"] = cap
    else:
        fallbacks.append("speak_unc_cap")
    # 缺省通道权重：weights.get(ev.source, 0.5)
    dw = None
    for n in ast.walk(judge_fn):
        if (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "get"
                and len(n.args) == 2 and _const_num(n.args[1]) is not None
                and isinstance(n.args[0], ast.Attribute) and n.args[0].attr == "source"):
            dw = _const_num(n.args[1])
            break
    if dw is not None:
        params["defaultWeight"] = dw
    else:
        fallbacks.append("default_weight")
    return params


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成内嵌数据快照（只读 data/）")
    ap.add_argument("--data", default=str(HERE.parent / "data"), help="数据目录（默认仓库 data/）")
    ap.add_argument("--out", default=str(HERE / "telemetry.baked.html"), help="输出 HTML")
    ap.add_argument("--template", default=str(TEMPLATE), help="模板 HTML（默认 viz/telemetry.html）")
    args = ap.parse_args(argv)

    data = Path(args.data)
    template_path = Path(args.template)
    if not template_path.exists():
        print(f"[err] 模板不存在：{template_path}")
        return 1

    payload: dict = {"baked_at": datetime.now().isoformat(timespec="seconds")}
    bad_counts: dict[str, int] = {}
    summary: list[str] = []

    for key, fname in (("telemetry", "telemetry.jsonl"), ("events", "events.jsonl"),
                       ("validation", "validation.log"), ("corrections", "corrections.jsonl")):
        rows, bad = read_jsonl(data / fname)
        payload[key] = rows
        if bad:
            bad_counts[key] = bad
        note = f"{len(rows)} 条" + (f"（坏行 {bad} 已跳过）" if bad else "")
        summary.append(f"{key}: {note}" if (data / fname).exists() else f"{key}: 文件缺失 → 空")

    priors, built_from = read_priors(data / "user_priors.json")
    payload["priors"] = priors
    summary.append(f"priors: {len(priors)} 条" if (data / "user_priors.json").exists() else "priors: 文件缺失 → 空")
    proposed, _ = read_priors(data / "priors.proposed.json")
    payload["proposed"] = proposed
    summary.append(f"proposed: {len(proposed)} 条" if (data / "priors.proposed.json").exists() else "proposed: 文件缺失 → 空")
    if built_from:
        payload["priorsMeta"] = {"built_from": built_from}
    if bad_counts:
        payload["badCounts"] = bad_counts  # 页面顶部来源条会提示坏行数（与文件加载同口径）

    # 决策参数（单一真相源 judge.py，只读）→ 页面下钻「为什么是这个动作」用
    jp = extract_judge_params(HERE.parent / "kairos" / "adaptive" / "decision" / "judge.py")
    payload["judgeParams"] = jp
    n_f = len(jp["formula"])
    jp_note = (f"judgeParams: 阈值 {len(jp['thresholds'])}/5 · 通道权重 {len(jp['sourceWeights'])}"
               f" · 公式常量 {n_f}/11")
    if jp["fallbacks"]:
        jp_note += f" · ⚠ 回退项 {len(jp['fallbacks'])}：{'、'.join(jp['fallbacks'])}（页面用内置镜像值）"
    else:
        jp_note += "（全部提取成功）"
    summary.append(jp_note)

    html = template_path.read_text(encoding="utf-8")
    i = html.find(MARK_START)
    j = html.find(MARK_END, i)
    if i < 0 or j < 0:
        print(f"[err] 模板缺 baked-data 钩子（{MARK_START}…{MARK_END}）")
        return 1
    # "</" 转义为 "<\/"（合法 JSON 转义，防脚本标签提前闭合）
    blob = json.dumps(payload, ensure_ascii=False).replace("</", "<\\/")
    out_html = html[: i + len(MARK_START)] + blob + html[j:]
    out_path = Path(args.out)
    out_path.write_text(out_html, encoding="utf-8")

    print(f"[ok] 快照已生成：{out_path}（{out_path.stat().st_size / 1024:.0f} KB）")
    for line in summary:
        print("     " + line)
    print("     打开方式：浏览器直接打开该文件（file:// 即可，无需服务器）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())