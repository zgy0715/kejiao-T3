"""Build a local, content-addressed preparation dataset. Never publish a graph."""

from collections import Counter
from datetime import datetime
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from ..contracts import stable_id
from .inventory import digest, inspect
from .mapping import chapters, groups, map_lectures, trial_records
from .plan import Plan
from .segments import make_chunks, trace

REVISION = "prepare-2"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False, mode="w", encoding="utf-8") as temp:
        json.dump(value, temp, ensure_ascii=False, indent=2)
    os.replace(temp.name, path)


def write_lines(path, rows):
    with path.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + "\n")


def verify_positions(rows, pairs):
    """Check raw excerpts against independently parsed pages/entries, including time bounds."""
    originals = {r.get("entry_id", r.get("page_no")): r for r in rows}
    for chunk, mapping in pairs:
        proof = trace(chunk, mapping, 0, len(chunk["text"]))
        pieces = []
        for span in chunk["source_spans"]:
            row = originals.get(span.get("entry_id", span.get("page_no")))
            if not row or any(row[k] != span[k] for k in row if k != "text"):
                raise ValueError("incorrect source position")
            original = row["text"][span["start"]:span["end"]]
            if original != span["original_text"]:
                raise ValueError("excerpt differs from source")
            pieces.append(original)
        if proof["quote"] != "".join(pieces):
            raise ValueError("offset verification failed")


def _build(files, plan, version, manifest_hash):
    lectures, parts, links, trials = map_lectures(files, plan, version)
    chunks, maps, edits = [], [], []
    for (course, name), (asset, info, rows, _) in files.items():
        if info["status"] != "parsed":
            continue
        spec = plan.courses[course]
        rules = [term.model_dump() for term in spec.terms]
        aid, kind = asset["asset_id"], asset["asset_kind"]
        before, edit_start = len(chunks), len(edits)

        def add(source_rows, chapter_ids, **location):
            pairs, changes = make_chunks(source_rows, course, aid, kind, version, chapter_ids, rules)
            verify_positions(source_rows, pairs)
            for chunk, mapping in pairs:
                chunks.append(chunk)
                maps.append(dict(mapping, **location))
            edits.extend(dict(change, **location) for change in changes)

        if kind == "ppt":
            chapter_ids = chapters(course, spec.decks.get(name))
            info.update(chapter_ids=chapter_ids, note=spec.notes.get(name, ""),
                        candidate_pages=sum((aid, page["page_no"]) in links for page in rows))
            for page in rows:
                add([dict(page_no=page["page_no"], text=page["text"])], chapter_ids,
                    lecture_links=links.get((aid, page["page_no"]), []))
        else:
            for segment in info["segments"]:
                sid = segment["segment_id"]
                for batch in groups(parts[sid], bool(segment["chapter_ids"])):
                    add(batch, segment["chapter_ids"], lecture_id=info["lecture_id"], segment_id=sid)
        info.update(chunks=len(chunks)-before, edits=dict(Counter(e["action"] for e in edits[edit_start:])),
                    mapped_characters=sum(len(c["text"]) for c in chunks[before:]))
    assets = [v[0] for v in files.values()]
    pilot = trial_records(trials, lectures, chunks, maps, assets, manifest_hash)
    return assets, lectures, chunks, maps, edits, pilot


def _summary(report):
    lines = ["# 课程资料预处理核查", "", f"数据版本 {report['dataset_version']}",
             "", "仅供本地开发。章节与页段为候选，未核实视频、投影可读性和录制完整性。"
             "空档不等于漏录，术语修订数不代表准确率。", "",
             "|课程|文件|状态|页或条目|无文字页或空字幕|长空档|块数|修订 / 歧义|",
             "|---|---|---|---:|---:|---:|---:|---:|"]
    for item in report["files"]:
        checks = item.get("checks", {})
        edits = item.get("edits", {})
        missing = len(item.get("no_text_pages", [])) if item["kind"] == "ppt" else checks.get("empty", 0)
        lines.append(f"|{item['course_id']}|{Path(item['path']).name}|{item['status']}|"
                     f"{item.get('pages', item.get('entries', '-'))}|{missing}|{checks.get('gap', 0)}|"
                     f"{item.get('chunks', 0)}|{edits.get('corrected', 0)} / {edits.get('ambiguous', 0)}|")
    lines += ["", "## 处理汇总", "", f"共 {report['chunk_count']} 个文本块，"
              f"逐块回查失败 {report['mapping_failures']}，开发候选 {report['trial_chunks']} 个。",
              "", "|课程|可解析课件|总页数|含文字页|位图解码引用|矢量待核引用|讲次|字幕条数|空条|长空档|",
              "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for course in sorted({r["course_id"] for r in report["files"]}):
        rows = [r for r in report["files"] if r["course_id"] == course]
        images = sum((Counter(r.get("images", {})) for r in rows), Counter())
        checks = sum((Counter(r.get("checks", {})) for r in rows), Counter())
        counts = [course, sum("pages" in r for r in rows), sum(r.get("pages", 0) for r in rows),
                  sum(r.get("text_pages", 0) for r in rows), images["decoded"], images["vector_unverified"],
                  sum("entries" in r for r in rows), sum(r.get("entries", 0) for r in rows),
                  checks["empty"], checks["gap"]]
        lines.append("|" + "|".join(map(str, counts)) + "|")
    lines += ["", "## 需核对的范围", ""]
    for item in report["files"]:
        details = [item.get("reason"), item.get("note")]
        if item.get("no_text_pages"):
            details.append(f"无可提取文字页 {item['no_text_pages']}")
        if item.get("mapping") == "pending":
            details.append("尚未配对页段")
        if item.get("candidate_pages") == 0:
            details.append("尚无对应字幕候选")
        if any(details):
            lines.append(f"- {Path(item['path']).name}　" + "，".join(filter(None, details)))
    lines += ["", "## 教学段与候选页段", "",
              "以字幕原编号为准。页段按主题匹配，允许重叠。所有视频校准及投影可见性均待核。",
              "", "|课程|日期|原条目|章节|候选页段|依据|试跑|", "|---|---|---|---|---|---|---|"]
    names = {i["asset_id"]: Path(i["path"]).stem for i in report["files"]}
    for item in report["files"]:
        for part in item.get("segments", []):
            ranges = "、".join(f"{names[p['asset_id']]} {p['first']}–{p['last']}" for p in part["pages"])
            lines.append(f"|{item['course_id']}|{item['date'] or '-'}|{part['first']}–{part['last']}|"
                         f"{', '.join(part['chapter_ids']) or '待核'}|{ranges or '待核'}|{part['basis']}|"
                         f"{'选入' if part['trial'] else '-'}|")
    lines += ["", "详见 quality.json 的逐段依据、issues.jsonl 的原始位置、edits.jsonl 的修订规则。"]
    return "\n".join(lines) + "\n"


def prepare(root: Path, plan_path: Path, data: Path) -> int:
    plan = Plan.model_validate_json(plan_path.read_text(encoding="utf-8-sig"))
    root = root.resolve()
    files = {}
    for course, path in plan.discover(root):
        expected = plan.hashes.get(path.relative_to(root).as_posix())
        files[course, path.name] = inspect(course, path, root, expected)
    inventory = [item[1] for item in files.values()]
    hashes = {item["path"]: item["sha256"] for item in inventory}
    if plan.hashes and plan.hashes.keys() != hashes.keys():
        raise ValueError("registered source set changed; review local plan")
    manifest_hash = stable_id("dataset", "local", [REVISION, plan.model_dump(), hashes]).split(":")[-1]
    # Keep paths short on Windows, verify the full digest before reusing a directory.
    version = manifest_hash[:24]
    manifest = data / "manifests"
    report = dict(dataset_version=version, manifest_hash=manifest_hash, revision=REVISION, files=inventory,
                  checked_at=datetime.now().astimezone().isoformat(), status="failed")
    if any(item["status"] == "failed" for item in inventory):
        atomic_json(manifest / "last-check.json", report)
        print(f"Failed inputs. See {manifest / 'last-check.json'}")
        return 1
    try:
        assets, lectures, chunks, maps, edits, pilot = _build(files, plan, version, manifest_hash)
    except ValueError as error:
        report["reason"] = str(error)
        atomic_json(manifest / "last-check.json", report)
        raise
    report.update(status="prepared", chunk_count=len(chunks), mapping_failures=0,
                  trial_chunks=sum(r["record_type"] == "Chunk" for r in pilot),
                  edits=dict(Counter(e["action"] for e in edits)))
    parent = data / "processed"
    parent.mkdir(parents=True, exist_ok=True)
    destination = parent / version
    if not destination.exists():
        with TemporaryDirectory(dir=parent) as work:
            folder = Path(work) / "new"
            folder.mkdir()
            for name, value in [("assets", assets), ("lectures", lectures), ("quality", report),
                                ("plan", plan.model_dump()), ("trial", pilot)]:
                write_json(folder / f"{name}.json", value)
            write_lines(folder / "originals.jsonl", (dict(row, asset_id=a["asset_id"])
                        for a, _, rows, _ in files.values() for row in rows))
            write_lines(folder / "issues.jsonl", (dict(issue, asset_id=a["asset_id"])
                        for a, _, _, issues in files.values() for issue in issues))
            for name, rows in [("chunks", chunks), ("offsets", maps), ("edits", edits)]:
                write_lines(folder / f"{name}.jsonl", rows)
            (folder / "quality.md").write_text(_summary(report), encoding="utf-8")
            write_json(folder / "checksums.json", {f.name: digest(f) for f in sorted(folder.iterdir())})
            folder.rename(destination)
    if json.loads((destination / "quality.json").read_text(encoding="utf-8"))["manifest_hash"] != manifest_hash:
        raise ValueError("data directory collision")
    checksums = json.loads((destination / "checksums.json").read_text(encoding="utf-8"))
    if not checksums or any(Path(name).name != name or digest(destination / name) != checksum
                            for name, checksum in checksums.items()):
        raise ValueError("prepared files changed; check output integrity")
    atomic_json(manifest / "last-check.json", report)
    atomic_json(manifest / "prepared.json", dict(dataset_version=version, revision=REVISION,
                                               checksums_hash=digest(destination / "checksums.json")))
    print(f"Prepared {len(assets)} files, {len(lectures)} lectures, {len(chunks)} chunks")
    print(f"Trial chunks: {report['trial_chunks']}. Output: {destination}")
    return 0
