"""Deterministic research tables. Persist source inputs separately for independent recomputation."""

import csv
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ..llm.cli import read
from ..llm.plan import digest
from . import analyze


def table(header, rows):
    stream = StringIO(newline="")
    writer = csv.writer(stream)
    writer.writerow(header)
    for row in rows:
        writer.writerow(["'" + x if isinstance(x, str) and x.lstrip().startswith(("=", "-", "+", "@"))
                         else x for x in row])
    return stream.getvalue().encode("utf-8-sig")


def metrics(data, prefix=""):
    for name, value in sorted(data.items()):
        key = prefix + name
        if isinstance(value, dict):
            yield from metrics(value, key + ".")
        else:
            yield key, json.dumps(value, ensure_ascii=False)


def chart(report):
    purpose = {"trial": "试跑", "learning": "学习", "experiment": "实验"}[report["purpose"]]
    stats = report["statistics"]
    ref = (report["comparison"] or {}).get("comparison_id", report["snapshot"]["snapshot_id"])
    labels = dict(contains="包含", prerequisite="先修", contrasts="对比", applied_in="应用")
    series = [(name, color, [stats[k]["types"][t]["count"] for t in labels])
              for k, name, color in (("ppt", "课件", "#285da6"), ("sub", "字幕", "#137c74")) if k in stats]
    if report["comparison"]:
        series.append(("字幕独有候选", "#ac5428", [stats["candidate_types"][t]["count"] for t in labels]))
    scale = 470 / max(1, max(max(s[2]) for s in series))
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" width="760" height="536" viewBox="0 0 760 536">',
             '<rect width="760" height="536" fill="white"/>',
             '<g font-family="Microsoft YaHei, sans-serif" fill="#172e48" font-size="15">',
             f'<text x="32" y="42" font-weight="bold" font-size="24">分源关系数量 · {purpose}</text>',
             f'<text x="32" y="68" font-size="11">{ref}</text>']
    if report["unavailable"]:
        lines.append('<text x="32" y="95">不可比较 · 仅显示各来源数量</text>')
    for i, label in enumerate(labels.values()):
        y = 125 + i*100
        lines.append(f'<text x="32" y="{y}" font-weight="bold">{label}</text>')
        for j, (name, color, counts) in enumerate(series):
            top, width = y+j*24, counts[i]*scale
            lines.extend([f'<text x="92" y="{top}">{name}</text>',
                          f'<rect x="205" y="{top-13}" width="{width}" height="14" fill="{color}"/>',
                          f'<text x="{215+width}" y="{top}">{counts[i]}</text>'])
    return "\n".join(lines + ["</g></svg>"]).encode()


def render(graphs, report):
    snap = report["snapshot"]
    comparison = report["comparison"] or {}
    cid = comparison.get("comparison_id")
    stats = dict(report["statistics"], metrics=comparison.get("metrics", {}))
    files = {s["records"][-1]["source_kind"] + ".json": s for s in graphs}
    files["analysis.json"] = report
    payload = {name: (json.dumps(v, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False)
                      + "\n").encode() for name, v in files.items()}
    payload["types.svg"] = chart(report)
    payload["metrics.csv"] = table(["comparison_id", "snapshot_id", "metric", "value"],
        ([cid, snap["snapshot_id"], key, val] for key, val in metrics(stats)))
    payload["candidates.csv"] = table(["comparison_id", "id", "head", "type", "tail", "cross_chapter",
        "ppt_exclusions", "evidence_ids", "occurrence_chapters"],
        ([cid, row["id"], *row["key"], json.dumps(row["cross_chapter"]), "|".join(row["ppt_exclusions"]),
          "|".join(row["subtitle"]["evidence_ids"]), "|".join(row["subtitle"]["chapters"])]
         for row in report.get("candidates", [])))
    payload["edges.csv"] = table(["comparison_id", "id", "head", "type", "tail", "state", "source",
        "condition", "evidence_ids", "conflicts"], ([cid, edge["id"], *edge["key"], edge["state"],
        s["source"], g["condition"], "|".join(g["evidence_ids"]), "|".join(edge["conflicts"])]
        for edge in report["edges"] for s in edge["sources"] for g in s["groups"]))
    return payload


def verify(directory):
    graphs = [read(directory / name) for name in ("ppt.json", "sub.json") if (directory / name).is_file()]
    report = analyze(*graphs)
    # Restore a compatible producer label only after matching the full recomputation.
    for producer in ("0.6.0", "0.7.0", "0.7.1", "0.7.2", "0.7.3"):
        previous = dict(report, version=producer)
        if directory.resolve().name == digest(previous)[:24]:
            report = previous
            break
    for name, data in render(graphs, report).items():
        if (directory / name).read_bytes() != data:
            raise ValueError("recalculation mismatch in " + name)
    return report


def export(data, graphs, report):
    root = data / "snapshots" / "research"
    root.mkdir(parents=True, exist_ok=True)
    directory = root / digest(report)[:24]
    if not directory.exists():
        with TemporaryDirectory(dir=root) as temp:
            stage = Path(temp) / "out"
            stage.mkdir()
            for name, content in render(graphs, report).items():
                (stage / name).write_bytes(content)
            verify(stage)
            stage.rename(directory)
    if digest(verify(directory)) != digest(report):
        raise ValueError("existing research result differs")
    return directory


def export_review(data, result):
    root = data / "runs" / ("recounts" if result.get("purpose") == "diagnostic" else "x01-results")
    root.mkdir(parents=True, exist_ok=True)
    path = root / (digest(result)[:32] + ".json")
    if not path.exists():
        with TemporaryDirectory(dir=root) as temp:
            stage = Path(temp) / "review.json"
            stage.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf8")
            stage.rename(path)
    if digest(read(path)) != digest(result):
        raise ValueError("existing review differs")
    return path
