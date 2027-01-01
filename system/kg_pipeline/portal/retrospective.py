"""Read-only publication of an approved retrospective study and its source evidence."""

from collections import Counter
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path, PureWindowsPath
import re

from flask import Response, abort

from ..contracts import relation_key, stable_id
from ..llm.plan import digest
from ..llm.storage import load, save
from ..research.export import table
from ..research.retrospective_review import validate_study
from ..research.review import FOUND, NOT_FOUND, UNSURE
from .query import evidence
from .release import read


VERSION = "retrospective-studies-1"
EXPORTS = ("analysis.json", "metrics.csv", "edges.csv", "candidates.csv", "types.svg")
INDEX = "indexes/retrospective-studies.json"


def _path(data, name):
    windows = PureWindowsPath(name)
    path = (data / name).resolve()
    if windows.anchor or ".." in windows.parts or not path.is_relative_to(data.resolve()):
        raise ValueError("study file must be beneath the local data directory")
    return path


def _sha(path):
    return sha256(path.read_bytes()).hexdigest()


def _add_fingerprints(data, entry):
    exports = entry["exports"]
    directory = _path(data, exports)
    checks = load(directory / "checksums.local.json")
    if set(checks) != set(EXPORTS) or any(_sha(directory / name) != checksum for name, checksum in checks.items()):
        raise ValueError("retrospective export checksum mismatch")
    paths = [str(Path(exports) / name) for name in (*EXPORTS, "checksums.local.json")]
    paths += [chapter["projection"] for chapter in entry["chapters"].values()]
    if entry.get("review"):
        paths.append(entry["review"])
    return dict(entry, fingerprints={name: _sha(_path(data, name)) for name in paths})


def register(data, path):
    """Check the complete local registration before replacing its public pointer."""
    raw = load(path)
    if raw["version"] != VERSION:
        raise ValueError("unknown retrospective study index")
    entries = [_add_fingerprints(data, entry) for entry in raw["studies"]]
    if len({entry["comparison_id"] for entry in entries}) != len(entries):
        raise ValueError("duplicate retrospective comparison")
    for entry in entries:
        _open(data, entry)
    pointer = data / INDEX
    pointer.parent.mkdir(parents=True, exist_ok=True)
    save(pointer, dict(version=VERSION, studies=entries))
    return catalog(data)


def _index(data):
    path = data / INDEX
    if not path.exists():
        return []
    index = load(path)
    if index["version"] != VERSION:
        raise ValueError("unknown retrospective study index")
    return index["studies"]


def _stamp(path):
    stat = path.stat()
    return stat.st_mtime_ns, stat.st_size, stat.st_ino


def _open(data, entry):
    files = [_path(data, name) for name in sorted(entry["fingerprints"])]
    for chapter in entry["chapters"].values():
        rid = chapter["release_id"]
        if not re.fullmatch(r"release:[a-z0-9_-]+:[a-f0-9]{64}", rid):
            raise ValueError("invalid study release identity")
        files.append(data / "releases" / (rid.split(":")[-1] + ".json"))
    return _checked(data.resolve(), json.dumps(entry, sort_keys=True, ensure_ascii=False), tuple(map(_stamp, files)))


@lru_cache(maxsize=4)
def _checked(data, encoded, stamps):
    entry = json.loads(encoded)
    for name, expected in entry["fingerprints"].items():
        if _sha(_path(data, name)) != expected:
            raise ValueError("registered study file changed")
    return Study(data, entry)


def catalog(data, course=None):
    return {"items": [_open(data, entry).identity for entry in _index(data)
                      if not course or entry["course_id"] == course]}


def study(data, comparison):
    entry = next((row for row in _index(data) if row["comparison_id"] == comparison), None)
    if not entry:
        raise FileNotFoundError("retrospective comparison does not exist")
    return _open(data, entry)


def _label(names):
    return min(names, key=lambda name: (not bool(re.search(r"[\u3400-\u9fff]", name)), len(name), name))


class Study:
    def __init__(self, data, entry):
        self.data, self.entry = data, entry
        self.directory = _path(data, entry["exports"])
        self.report = load(self.directory / "analysis.json")
        projections = {key: load(_path(data, row["projection"])) for key, row in entry["chapters"].items()}
        scope = validate_study(self.report, projections)
        self.comparison, self.course = self.report["comparison_id"], scope["course"]
        if self.comparison != entry["comparison_id"] or self.course != entry["course_id"]:
            raise ValueError("registered study identity differs")
        self.bundles, self.chunks, self.proofs, self.locations = {}, {}, {}, {}
        chapters = []
        for chapter in scope["chapters"]:
            config, projection = entry["chapters"][chapter], projections[chapter]
            bundle = read(data / "releases", config["release_id"])
            self.bundles[chapter] = bundle
            if bundle["release"]["course_id"] != self.course or f"chapter:{self.course}:{chapter}" not in bundle["report"]["snapshot"]["chapter_ids"]:
                raise ValueError("study chapter release does not match the source course")
            snapshots = {r["source_kind"]: r["snapshot_id"] for r in bundle["records"] if r["record_type"] == "Snapshot"}
            counts = {}
            for kind, chosen in projection["sources"].items():
                if chosen["snapshot_id"] != snapshots[kind]:
                    raise ValueError("study source snapshot does not match its release")
                wanted = set(chosen["chunks"])
                chunks = {r["chunk_id"]: r for r in bundle["records"] if r["record_type"] == "Chunk"
                          and r["source_kind"] == kind and r["chunk_id"] in wanted}
                if set(chunks) != wanted or len(wanted) != len(chosen["chunks"]) or set(chunks) & self.chunks.keys():
                    raise ValueError("study selected chunks differ")
                self.chunks.update(chunks)
                self.locations.update({cid: chapter for cid in chunks})
                self.proofs[chapter, kind] = {r["evidence_id"]: r for r in bundle["records"]
                    if r["record_type"] == "Evidence" and r["chunk_id"] in wanted and r["valid"]}
                field = "page_no" if kind == "ppt" else "entry_id"
                counts[kind] = len({(r["asset_id"], span[field]) for r in chunks.values() for span in r["source_spans"]})
                if kind == "sub":
                    counts["lectures"] = len({r["asset_id"] for r in chunks.values()})
            chapters.append(dict(id=chapter, title=config["title"], ppt_pages=counts["ppt"],
                subtitle_entries=counts["sub"], lectures=counts["lectures"], statistics=self.report["chapter_statistics"][chapter]))
        self.scope = dict(id=scope["study_scope_id"], coverage=scope["full_chapter_coverage"],
            material_scope=scope["material_scope"], chapter_order=scope.get("author_chapter_order"),
            author_confirmed_date=scope.get("author_confirmed_date"), development_overlap=scope.get("development_overlap"),
            protocol=scope["protocol"], controls=scope["controls"],
            ppt_pages=sum(c["ppt_pages"] for c in chapters), subtitle_entries=sum(c["subtitle_entries"] for c in chapters),
            lectures=sum(c["lectures"] for c in chapters), chunks=len(self.chunks))
        self.chapters = chapters
        self.preferred_names = {chapter: set(bundle["report"].get("canonical_names", {}).values())
                                for chapter, bundle in self.bundles.items()}
        self.edges, self.candidates = self._validate_relations()
        self.review = load(_path(data, entry["review"])) if entry.get("review") else None
        self.reviews = self._validate_review()
        self.identity = dict(course_id=self.course, comparison_id=self.comparison, study_scope_id=self.scope["id"],
            protocol=scope["protocol"], chapters=[dict(id=c["id"], title=c["title"]) for c in chapters])

    def _validate_relations(self):
        nodes = self.report["nodes"]
        candidates = {tuple(row["key"]): row for row in self.report["candidates"]}
        edges, states, sources = {}, Counter(), Counter()
        for edge in self.report["edges"]:
            key = tuple(edge["key"])
            if key != relation_key(*key) or edge["id"] != stable_id("relation", self.course, [self.comparison, key]):
                raise ValueError("invalid study relation identity")
            if key[0] not in nodes or key[2] not in nodes or edge["id"] in edges:
                raise ValueError("invalid study relation endpoint")
            kinds = {g["source"] for g in edge["groups"]}
            expected = "shared" if kinds == {"ppt", "sub"} else "ppt_only" if kinds == {"ppt"} else "subtitle_only_candidate"
            if not kinds or not kinds <= {"ppt", "sub"} or edge["state"] != expected:
                raise ValueError("study source groups differ from the fixed relation state")
            for group in edge["groups"]:
                chapter, source = group["chapter"], group["source"]
                snapshots = {r["source_kind"]: r["snapshot_id"] for r in self.bundles[chapter]["records"] if r["record_type"] == "Snapshot"}
                if (group["source_snapshot_id"] != snapshots[source] or not group["evidence_ids"] or
                        not set(group["evidence_ids"]) <= self.proofs[chapter, source].keys()):
                    raise ValueError("study relation evidence is outside its selected source")
            if edge["state"] == "subtitle_only_candidate":
                candidate = candidates.get(key)
                if (not candidate or candidate["id"] != stable_id("relation", self.course, [self.comparison, "subtitle_candidate", key]) or
                        set(candidate["evidence_ids"]) != {eid for g in edge["groups"] for eid in g["evidence_ids"]}):
                    raise ValueError("study candidate differs from its original difference")
            states[expected] += 1
            sources.update(kinds)
            edges[edge["id"]] = edge
        if len(candidates) != len(self.report["candidates"]) or states["subtitle_only_candidate"] != len(candidates):
            raise ValueError("study difference changed")
        stats = self.report["course_statistics"]
        if any(sources[k] != stats["sources"][k]["E"] for k in ("ppt", "sub")) or (
                states["shared"], states["ppt_only"], states["subtitle_only_candidate"]) != (
                stats["shared_edges"], stats["ppt_only_in_projection"], stats["sub_only_in_projection"]):
            raise ValueError("study relation counts differ from the fixed metrics")
        return edges, candidates

    def _validate_review(self):
        if not self.review:
            return {}
        report = self.review
        if (report["comparison_id"] != self.comparison or report["comparison_hash"] != digest(self.report) or
                report["study_scope_id"] != self.scope["id"]):
            raise ValueError("study review belongs to another comparison")
        rows = {r["candidate_id"]: r for r in report["reviews"]}
        if set(rows) != {c["id"] for c in self.candidates.values()} or len(rows) != len(report["reviews"]):
            raise ValueError("study review does not cover the fixed candidate set")
        for candidate in self.candidates.values():
            cid = candidate["id"]
            row, search = rows[cid], report["searches"][cid]
            if row["key"] != candidate["key"] or row["status"] not in {"complete", "pending", "failed"}:
                raise ValueError("invalid study review identity or status")
            if (row["status"] == "complete") != (row["verdict"] in {FOUND, NOT_FOUND, UNSURE}):
                raise ValueError("invalid study review verdict")
            if search["reason"] and (row["verdict"] != UNSURE or row["request_ids"]):
                raise ValueError("retrieval-only review must be insufficient evidence")
            for page in search["pages"]:
                for part in page["parts"]:
                    chunk = self.chunks[part["chunk_id"]]
                    if (chunk["source_kind"] != "ppt" or chunk["asset_id"] != page["asset_id"] or
                            {s["page_no"] for s in chunk["source_spans"]} != {page["page_no"]} or
                            part["text"] != "".join(s["original_text"] for s in chunk["source_spans"])):
                        raise ValueError("review page lies outside the study's selected PPT text")
        return rows

    def _review_row(self, cid):
        row = self.reviews.get(cid)
        if not row:
            return dict(status="pending", verdict=None, reason=None, retrieval_reason=None, page_count=0, model_completed=False)
        search = self.review["searches"][cid]
        return dict(status=row["status"], verdict=row["verdict"], reason=row["reason"], retrieval_reason=search["reason"],
                    page_count=len(search["pages"]), model_completed=row["status"] == "complete" and bool(row["request_ids"]))

    def relation(self, edge):
        h, kind, t = key = tuple(edge["key"])
        candidate = self.candidates.get(key)
        nodes = self.report["nodes"]
        primary = [nodes[n]["primary_chapter"] for n in (h, t)]
        endpoints = []
        for n in (h, t):
            aliases = nodes[n]["names"]
            chapter = (nodes[n]["primary_chapter"] or "").split(":")[-1]
            canonical = set(aliases) & self.preferred_names.get(chapter, set())
            if not canonical:
                canonical = set(aliases) & set().union(*self.preferred_names.values())
            endpoints.append(dict(id=n, name=_label(canonical or aliases), aliases=aliases))
        cid = candidate["id"] if candidate else None
        return dict(id=edge["id"], key=list(key), head=endpoints[0], tail=endpoints[1], type=kind, state=edge["state"],
            occurrence_chapters=sorted({g["chapter"] for g in edge["groups"]}), primary_chapters=primary,
            cross_chapter=primary[0] != primary[1] if all(primary) else None,
            evidence_count=len({eid for g in edge["groups"] for eid in g["evidence_ids"]}),
            conditions=sorted({g["condition"] for g in edge["groups"]}), candidate_id=cid,
            review=self._review_row(cid) if cid else None)

    def overview(self):
        rows = [self.relation(edge) for edge in self.edges.values()]
        reviews = [row["review"] for row in rows if row["review"]]
        return dict(self.identity, scope=self.scope, chapters=self.chapters, statistics=self.report["course_statistics"],
            review_summary=dict(total=len(reviews), pending=sum(r["status"] == "pending" for r in reviews),
                failed=sum(r["status"] == "failed" for r in reviews), retrieval_insufficient=sum(bool(r["retrieval_reason"]) for r in reviews),
                model_completed=sum(r["model_completed"] for r in reviews),
                found=sum(r["verdict"] == FOUND for r in reviews), not_found=sum(r["verdict"] == NOT_FOUND for r in reviews),
                insufficient=sum(r["verdict"] == UNSURE for r in reviews)), relations=rows,
            method=dict(name_scope=self.report.get("name_scope"), receipt_totals=self.report.get("receipt_totals"),
                        identity_scope_sensitivity=self.report.get("identity_scope_sensitivity")))

    def _pin(self, chapter, source):
        bundle = self.bundles[chapter]
        return dict(course_id=self.course, release_id=bundle["release"]["release_id"],
                    snapshot_id=next(r["snapshot_id"] for r in bundle["records"] if r["record_type"] == "Snapshot" and r["source_kind"] == source))

    def _review_pages(self, cid):
        if not self.review or not cid:
            return None
        search = self.review["searches"][cid]
        pages = []
        for page in search["pages"]:
            chapter = self.locations[page["parts"][0]["chunk_id"]]
            bundle = self.bundles[chapter]
            aid, number = page["asset_id"], page["page_no"]
            preview = next((key for key, media in bundle["media"].items() if media["kind"] == "preview" and
                            media["asset_id"] == aid and media["page"] == number), None)
            filename = next(PureWindowsPath(r["local_path"]).name for r in bundle["records"]
                            if r["record_type"] == "Asset" and r["asset_id"] == aid)
            pages.append(dict(page, chapter=chapter, filename=filename, preview_id=preview, **self._pin(chapter, "ppt")))
        return dict(terms=search["terms"], reason=search["reason"], truncated=search["truncated"], pages=pages)

    def detail(self, rid):
        edge = self.edges.get(rid)
        if not edge:
            raise FileNotFoundError("study relation does not exist")
        relation = self.relation(edge)
        groups = []
        for group in edge["groups"]:
            chapter, source = group["chapter"], group["source"]
            proofs = [dict(row, **self._pin(chapter, source), condition=group["condition"])
                      for row in evidence(self.bundles[chapter], group["evidence_ids"], source)]
            groups.append(dict(chapter=chapter, source=source, condition=group["condition"], evidence=proofs))
        return dict(relation=relation, groups=groups, review_search=self._review_pages(relation["candidate_id"]))

    def download(self, fmt):
        if fmt == "candidates":
            rows = [self.relation(edge) for edge in self.edges.values() if edge["state"] == "subtitle_only_candidate"]
            content = table(["comparison_id", "candidate_id", "head", "type", "tail", "cross_chapter", "status", "verdict", "reason"],
                ((self.comparison, r["candidate_id"], r["head"]["name"], r["type"], r["tail"]["name"], r["cross_chapter"],
                  r["review"]["status"], r["review"]["verdict"], r["review"]["reason"]) for r in rows))
            suffix, mime = "candidates.csv", "text/csv"
        elif fmt == "json":
            content, suffix, mime = json.dumps(dict(analysis=self.report, x01=self.review), ensure_ascii=False), "analysis.json", "application/json"
        elif fmt in {"csv", "edges", "svg"}:
            suffix = {"csv": "metrics.csv", "edges": "edges.csv", "svg": "types.svg"}[fmt]
            content = (self.directory / suffix).read_bytes()
            mime = "image/svg+xml" if fmt == "svg" else "text/csv"
        else:
            abort(400)
        return Response(content, mimetype=mime, headers={"Content-Disposition": f'attachment; filename="study-{self.comparison[-12:]}-{suffix}"'})
