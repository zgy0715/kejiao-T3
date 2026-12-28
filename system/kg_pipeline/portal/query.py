"""Stable, source-aware neighbourhood and evidence projections."""

from pathlib import PureWindowsPath

from flask import abort

from ..llm.plan import digest
from .media import locate


def number(value, maximum):
    if not str(value).isdecimal() or len(str(value)) > 5 or not 1 <= int(value) <= maximum:
        abort(400)
    return int(value)


def page(items, info, args, scope):
    size = number(args.get("limit", 30), 500)
    signature = digest([info, scope, {k: v for k, v in args.items() if k != "cursor"}])[:24]
    token = args.get("cursor")
    start = 0
    if token:
        prefix, _, offset = token.partition(".")
        if prefix != signature:
            abort(400)
        start = number(offset, len(items))
    end = start + size
    return dict(
        total=len(items),
        items=items[start:end],
        next_cursor=f"{signature}.{end}" if end < len(items) else None,
    )


def filtered(bundle, nodes, edges, args, cid):
    chapter = args.get("chapter")
    kind = args.get("relation_type")
    state = args.get("source_state")
    if kind and kind not in {"prerequisite", "applied_in", "contains", "contrasts"}:
        abort(400)
    if state and state not in {"shared", "ppt_only", "subtitle_only_candidate"}:
        abort(400)
    chapters = {n["id"] for n in nodes if not chapter or chapter == n["chapter"]}
    selected = [
        e
        for e in edges
        if (not kind or e["key"][1] == kind)
        and (not state or e["state"] == state)
        and (not cid or cid in e["key"][::2])
        and (not chapter or chapters.intersection(e["key"][::2]))
    ]
    if not cid:
        keep = {k for e in selected for k in e["key"][::2]}
        if not kind and not state:
            keep |= chapters
        return [n for n in nodes if n["id"] in keep], selected, []
    if all(n["id"] != cid for n in nodes):
        abort(404)
    scores = bundle["cards"].get(cid, {}).get("ranking_inputs", {})
    selected.sort(key=lambda e: (-scores.get(e["id"], 0), e["key"]))
    safe = [e for e in selected if not e["conflicts"]]
    featured = []
    for rel in ("prerequisite", "applied_in", "contrasts"):
        match = next(
            (e for e in safe if e["key"][1] == rel and (rel != "prerequisite" or e["key"][2] == cid)), None
        )
        if match:
            featured.append(match)
    featured = (featured + [e for e in safe if e not in featured])[:3]
    ordered = featured + [e for e in selected if e not in featured]
    return nodes, ordered, [e["id"] for e in featured]


def search(bundle, nodes, args, view):
    query = args.get("q", "").strip().casefold()
    chapter = args.get("chapter")
    results = {}
    for node in nodes:
        if chapter and node["chapter"] != chapter and chapter not in node["mentions"]:
            continue
        if any(query in name.casefold() for name in node["names"]):
            match = "name" if query in node["name"].casefold() else "alias"
            results[node["id"]] = dict(node, match=match, locations=[])
    chunks = {r["chunk_id"]: r for r in bundle["records"] if r["record_type"] == "Chunk"}
    index = {n["id"]: n for n in nodes}
    for m in bundle["records"]:
        if m["record_type"] != "Mention" or query not in m["raw_name"].casefold():
            continue
        chunk = chunks[m["chunk_id"]]
        if view not in ("merged", chunk["source_kind"]) or (
            chapter and chapter not in chunk["chapter_ids"]
        ):
            continue
        cid = bundle["report"]["redirects"].get(m["concept_id"], m["concept_id"])
        key = cid or (m["raw_name"], m["chunk_id"])
        node = index.get(cid, dict(id=None, name=m["raw_name"], explained=False))
        result = results.setdefault(key, dict(node, match="mention", locations=[]))
        location = dict(
            source=chunk["source_kind"], asset_id=chunk["asset_id"], spans=m["spans"], text=m["context"]
        )
        if location not in result["locations"]:
            result["locations"].append(location)
    return sorted(
        results.values(), key=lambda n: (["name", "alias", "mention"].index(n["match"]), n["name"])
    )


def evidence(bundle, ids, view):
    records = bundle["records"] + (bundle["review"] or {}).get("records", [])
    assets = {r["asset_id"]: r for r in records if r["record_type"] == "Asset"}
    chunks = {r["chunk_id"]: r for r in records if r["record_type"] == "Chunk"}
    items = []
    for r in records:
        if r["record_type"] != "Evidence" or r["evidence_id"] not in ids or not r["valid"]:
            continue
        chunk = chunks[r["chunk_id"]]
        source = chunk["source_kind"]
        if view not in ("merged", source):
            continue
        asset = assets[r["asset_id"]]
        item = dict(
            r,
            source=source,
            filename=PureWindowsPath(asset["local_path"]).name,
            context=chunk["source_spans"],
            **locate(bundle["media"], r),
        )
        if item not in items:
            items.append(item)
    return items


def relation_proofs(bundle, edge, view):
    """Resolve the original support and conditions of a relation for the selected source."""
    return [
        dict(item, condition=group["condition"])
        for source in edge["sources"]
        if view in ("merged", source["source"])
        for group in source["groups"]
        for item in evidence(bundle, group["evidence_ids"], source["source"])
    ]
