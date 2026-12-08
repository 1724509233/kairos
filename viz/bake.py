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
     "baked_at":"ISO 时间", "priorsMeta":{"built_from":[...]}}
"""
from __future__ import annotations

import argparse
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