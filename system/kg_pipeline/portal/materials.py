"""Opt-in local reading copy. Never creates graph, claim or release records."""

from collections import defaultdict

from pydantic import TypeAdapter

from ..llm.plan import digest
from ..llm.storage import load, save
from ..preparation.audit import _lines, _verified
from .media import Page, checked


def prepare_reader(data, root, plan, course, chapter, media):
    folder, report = _verified(data, root, plan)
    cid = f"chapter:{course}:{chapter}"
    files = [r for r in report["files"] if r["course_id"] == course]
    deck, = [r for r in files if r.get("chapter_ids") == [cid] and r["kind"] == "ppt"]
    aid = deck["asset_id"]
    images = {}
    for item in TypeAdapter(list[Page]).validate_python(load(media) if media else []):
        key = str(item.page)
        if (item.asset_id != aid or item.source_hash != deck["sha256"]
                or item.page > deck["pages"] or key in images
                or checked(data / "raw", item.path, item.sha256).suffix.lower() != ".png"):
            raise ValueError("invalid chapter preview")
        images[key] = dict(path=item.path, sha256=item.sha256, kind="preview")

    selected = [(r, s) for r in files for s in r.get("segments", [])
                if s["chapter_ids"] == [cid] and s["pages"]
                and all(p["asset_id"] == aid for p in s["pages"])]
    subtitles = {r["asset_id"] for r, _ in selected}
    rows = defaultdict(list)
    pages = []
    for row in _lines(folder, "originals.jsonl"):
        source = row.pop("asset_id")
        if source == aid:
            n = row["page_no"]
            pages.append(dict(number=n, text=row["text"], preview=str(n) in images))
        elif source in subtitles:
            rows[source].append(row)
    if not pages or [p["number"] for p in pages] != list(range(1, deck["pages"] + 1)):
        raise ValueError("incomplete page index")
    segments = []
    for lecture, part in selected:
        entries = [r for r in rows[lecture["asset_id"]]
                   if int(part["first"]) <= int(r["entry_id"]) <= int(part["last"])]
        spans = [[p["first"], p["last"]] for p in part["pages"]]
        segments.append(dict(date=lecture["date"], ranges=spans, entries=entries))
    public = dict(course_id=course, chapter_id=cid, dataset_version=folder.name,
                  pages=pages, segments=segments, lectures=len(subtitles))
    content = dict(public=public, images=images)
    version = digest(content)
    path = data / "indexes/reader.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, dict(version=version, content=content))
    return dict(version=version, pages=len(pages), images=len(images), lectures=len(subtitles),
                segments=len(segments), entries=sum(len(s["entries"]) for s in segments))


def reader(data):
    path = data / "indexes/reader.json"
    if not path.exists():
        return dict(available=False), {}
    index = load(path)
    content = index["content"]
    if digest(content) != index["version"]:
        raise ValueError("changed material index")
    return dict(available=True, version=index["version"], **content["public"]), content["images"]
