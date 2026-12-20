"""Read frozen statistics and join independent reviews by candidate, not by position."""

import json

from flask import Response, abort

from ..research.export import chart, metrics, table
from .query import evidence


def insights(bundle):
    report = bundle["report"]
    result = {
        k: report.get(k)
        for k in ("version", "policy", "statistics", "comparison", "stable_diff", "unavailable", "snapshot")
    }
    review = bundle["review"] or {}
    result["review_summary"] = review.get("summary")
    reviews = {r["candidate_id"]: r for r in review.get("reviews", [])}
    relations = {tuple(e["key"]): e["id"] for e in report["edges"]}
    rows = []
    for c in report.get("candidates", []):
        item = reviews.get(c["id"])
        rows.append(
            dict(
                c,
                relation_id=relations[tuple(c["key"])],
                review=item,
                review_evidence=evidence(bundle, item["quotes"], "ppt") if item else [],
            )
        )
    result.update(
        candidates=rows, snapshots=[s for s in bundle["records"] if s["record_type"] == "Snapshot"]
    )
    return result


def download(bundle, info, fmt):
    report = bundle["report"]
    comp = report["comparison"] or {}
    cid = comp.get("comparison_id")
    rid = info["release_id"]
    if fmt == "json":
        content = json.dumps(
            dict(info, **insights(bundle), edges=report["edges"]), ensure_ascii=False, indent=2
        )
        mime = "application/json"
    elif fmt == "svg":
        content, mime = chart(report), "image/svg+xml"
    elif fmt in ("csv", "candidates"):
        mime = "text/csv"
        columns = ["release_id", "comparison_id", "snapshot_id", "purpose", "version", "config_hash"]
        prefix = [
            rid,
            cid,
            report["snapshot"]["snapshot_id"],
            info["purpose"],
            report["version"],
            report["snapshot"]["config_hash"],
        ]
        if fmt == "csv":
            stats = dict(report["statistics"], metrics=comp.get("metrics", {}))
            content = table(columns + ["metric", "value"], (prefix + [k, v] for k, v in metrics(stats)))
        else:
            content = table(
                columns + ["candidate_id", "head", "type", "tail", "review_id", "status", "verdict"],
                (
                    prefix
                    + [
                        row["id"],
                        *row["key"],
                        *[(row["review"] or {}).get(k) for k in ("review_id", "status", "verdict")],
                    ]
                    for row in insights(bundle)["candidates"]
                ),
            )
            fmt += ".csv"
    else:
        abort(400)
    name = f"{info['purpose']}-{rid[-12:]}." + fmt
    return Response(
        content, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )
