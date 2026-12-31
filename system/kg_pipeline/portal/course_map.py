"""Read chapter publications and source-bound cross-chapter map annotations."""

from pydantic import Field, NonNegativeInt

from ..contracts.base import Model, Text, ref
from ..graph.names import normalize
from ..llm.plan import digest
from ..llm.storage import load, save
from .http import graph_data, metadata
from .lecture import local_lesson
from .query import relation_proofs
from .release import learning_chapters, read


class Chapter(Model):
    id: ref("chapter")
    title: Text
    ppt_pages: NonNegativeInt
    subtitle_entries: NonNegativeInt
    topics: list[Text] = Field(default_factory=list)


class Bridge(Model):
    release_id: ref("release")
    relation_id: ref("relation")
    head_chapter: ref("chapter")
    tail_chapter: ref("chapter")
    label: Text
    evidence_id: ref("evidence")
    highlight: Text
    support_highlights: dict[str, Text] = Field(default_factory=dict)


class Course(Model):
    name: Text
    chapters: list[Chapter]
    diagnostic_release: ref("release") | None = None
    bridges: list[Bridge] = Field(default_factory=list)


class Index(Model):
    version: str
    courses: dict[str, Course]


def _index(data):
    path = data / "indexes/course-map.json"
    if not path.is_file():
        return {}
    return _validated(load(path))


def _validated(raw):
    index = Index.model_validate(raw)
    if index.version != "course-map-1":
        raise ValueError("unknown course map version")
    for course, config in index.courses.items():
        ids = [chapter.id for chapter in config.chapters]
        if len(set(ids)) != len(ids) or any(not cid.startswith(f"chapter:{course}:") for cid in ids):
            raise ValueError("invalid chapter directory")
    return index.courses


def register(data, path):
    raw = load(path)
    for course, config in _validated(raw).items():
        _overview(data, course, "merged", config)
    save(data / "indexes/course-map.json", raw)
    return catalog(data)


def catalog(data):
    active = learning_chapters(data / "releases")
    return {"courses": [dict(id=cid, name=course.name, chapters=len(course.chapters),
                             published=sum(ch.id in active for ch in course.chapters))
                        for cid, course in _index(data).items()]}


def _node(bundle, node, chapter, status, label=None):
    release = bundle["release"]
    return dict(id=node["id"], key=digest([chapter, release["release_id"], node["id"]])[:24],
                chapter=chapter, name=label or node["name"], names=node["names"],
                explained=node["explained"], release_id=release["release_id"], status=status)


def _in_chapter(node, chapter):
    return chapter == node["chapter"] or chapter in node["mentions"]


def _topics(nodes, chapter, lesson):
    chosen = []
    for name in chapter.topics:
        matches = [n for n in nodes if normalize(name) in {normalize(a) for a in n["names"]}]
        if len(matches) == 1 and matches[0]["id"] not in {n["id"] for n, _ in chosen}:
            chosen.append((matches[0], name))
    if not chosen and lesson:
        by_id = {n["id"]: n for n in nodes}
        seen = set()
        for item in lesson.nodes:
            if item.group not in seen and item.concept_id in by_id:
                chosen.append((by_id[item.concept_id], item.display))
                seen.add(item.group)
    if not chosen:
        chosen = [(n, n["name"]) for n in nodes if n["explained"]][:6]
    return chosen[:8]


def _proof(proof, highlights):
    fields = ("source", "quote", "filename", "evidence_id", "condition", "page_refs", "time_refs",
              "preview_ids", "original_id", "original_spans")
    return {k: proof[k] for k in fields if k in proof} | {
        "highlight": highlights.get(proof["evidence_id"], "")}


def _mapping(bundle):
    return bundle["report"]["snapshot"]["mapping_version"]


def _bridge(data, course, spec, active, view, groups):
    bundle = read(data / "releases", spec.release_id)
    release = bundle["release"]
    if release["course_id"] != course or spec.head_chapter == spec.tail_chapter:
        raise ValueError("cross-chapter course mismatch")
    edge = next((e for e in bundle["report"]["edges"] if e["id"] == spec.relation_id), None)
    if not edge or edge["id"] in metadata(bundle, data)["trial_notes"]:
        raise ValueError("cross-chapter relationship requires review")
    proofs = relation_proofs(bundle, edge, "merged")
    direction = None
    if edge["conflicts"]:
        from .course_bridge_review import reviewed_direction

        direction = reviewed_direction(data, bundle, edge["id"])
        if direction is None:
            raise ValueError("cross-chapter relationship requires review")
        proofs = [p for p in proofs if (p["source"], p.get("condition", ""), p["evidence_id"]) in direction[0]]
    highlights = spec.support_highlights | {spec.evidence_id: spec.highlight}
    if any(not any(p["evidence_id"] == eid and text in p["quote"] for p in proofs)
           for eid, text in highlights.items()):
        raise ValueError("cross-chapter quotation differs from original")
    nodes, _ = graph_data(bundle, "merged")
    by_id = {n["id"]: n for n in nodes}
    h, kind, t = edge["key"]
    ends = [(by_id[h], spec.head_chapter), (by_id[t], spec.tail_chapter)]
    def match(node, chapter, source, primary=False):
        destination = active.get(chapter)
        if not destination:
            return None
        identity = groups.get((release["release_id"], node["id"]))
        for other in graph_data(destination, source)[0]:
            if (not _in_chapter(other, chapter) or
                    primary and (not other["explained"] or other["chapter"] != chapter)):
                continue
            if (identity and identity == groups.get((destination["release"]["release_id"], other["id"])) or
                    node["id"] == other["id"] and _mapping(destination) == _mapping(bundle)):
                return other
        return None

    if not all(_in_chapter(node, chapter) or match(node, chapter, "merged", primary=True) for node, chapter in ends):
        if release["purpose"] == "learning":
            # A previously verified binding can become stale after a chapter is republished.
            return None
        raise ValueError("cross-chapter endpoint lacks chapter evidence")
    confirmed = release["purpose"] == "learning" and any(
        b["release"]["release_id"] == spec.release_id for b in active.values())
    confirmed = confirmed and all(match(node, chapter, "merged", primary=True) for node, chapter in ends)
    filtered = [p for p in proofs if view in ("merged", p["source"])]
    if not filtered:
        return None
    status = "confirmed" if confirmed else "diagnostic" if release["purpose"] == "trial" else "pending"
    endpoints = []
    for node, chapter in ends:
        destination = active.get(chapter)
        # A diagnostic connection may point visually to an existing formal node with the same ID;
        # the bridge remains explicitly diagnostic until the mapping versions agree.
        matched = match(node, chapter, view, primary=confirmed)
        if not matched and destination and release["purpose"] == "trial":
            matched = next((n for n in graph_data(destination, view)[0] if n["id"] == node["id"] and
                            _in_chapter(n, chapter) and set(n["names"]) & set(node["names"])), None)
        endpoints.append(_node(destination, matched, chapter, "learning") if matched else
                         _node(bundle, node, chapter, "diagnostic"))
    facts = []
    if confirmed:
        from ..teaching.edition import read_edition
        from .lecture import local_teaching_notes

        edition = read_edition(data, spec.release_id)
        withheld = local_teaching_notes(data, edition)
        candidates = direction[1] if direction else edition["facts"] if edition else []
        for fact in candidates:
            if (fact["owner_id"] != edge["id"] or fact["fact_id"] in withheld or
                    fact["section"] == "label" or view not in ("merged", fact["source"])):
                continue
            if all(any(p["evidence_id"] == cite["evidence_id"] and p["source"] == fact["source"] and
                       p.get("condition", "") == fact["condition"] and cite["highlight"] in p["quote"]
                       for p in filtered) for cite in fact["citations"]):
                facts.append({k: fact[k] for k in ("fact_id", "text", "source", "condition", "citations")})
    return dict(id=digest(spec.model_dump())[:24], relation_id=edge["id"], release_id=spec.release_id,
                status=status, type=kind, label=spec.label, head=endpoints[0], tail=endpoints[1],
                proofs=[_proof(pr, highlights) for pr in filtered], facts=facts)


def course_map(data, course, view):
    if view not in {"merged", "ppt", "sub"}:
        raise ValueError("unknown source view")
    config = _index(data).get(course)
    if config is None:
        raise FileNotFoundError("course directory is unavailable")
    return _overview(data, course, view, config)


def _overview(data, course, view, config):
    from .course_identity import identities

    active = learning_chapters(data / "releases")
    groups = identities(data, course)
    preview = read(data / "releases", config.diagnostic_release) if config.diagnostic_release else None
    if preview and (preview["release"]["course_id"] != course or preview["release"]["purpose"] != "trial"):
        raise ValueError("invalid diagnostic release")
    chapter_ids = {ch.id for ch in config.chapters}
    bridges = []
    for spec in config.bridges:
        if {spec.head_chapter, spec.tail_chapter} - chapter_ids:
            raise ValueError("cross-chapter endpoint outside directory")
        item = _bridge(data, course, spec, active, view, groups)
        if item:
            bridges.append(item)
    chapters, directory = [], []
    for chapter in config.chapters:
        formal = active.get(chapter.id)
        diagnostic = preview if preview and chapter.id in preview["report"]["snapshot"]["chapter_ids"] else None
        bundle = formal or diagnostic
        status = "learning" if formal else "diagnostic" if diagnostic else "pending"
        nodes, edges = graph_data(bundle, view) if bundle else ([], [])
        nodes = [node for node in nodes if _in_chapter(node, chapter.id)]
        by_id = {n["id"]: n for n in nodes}
        edges = [e for e in edges if e["key"][0] in by_id and e["key"][2] in by_id]
        meta = metadata(bundle, data) if bundle else None
        lesson = local_lesson(data, formal["release"]["release_id"]) if formal else None
        topics = [_node(bundle, node, chapter.id, status, label) for node, label in _topics(nodes, chapter, lesson)]
        directory.extend(_node(bundle, node, chapter.id, status) for node in nodes)
        for bridge in bridges:
            for end in (bridge["head"], bridge["tail"]):
                if end["chapter"] == chapter.id and end["key"] not in {n["key"] for n in topics}:
                    topics.append(end)
        # Reuse actual chapter relation labels from the reviewed chapter layout when present.
        keys = {n["id"]: n for n in topics if meta and n["release_id"] == meta["release_id"]}
        labels = {e.relation_id: e.label for e in lesson.edges} if lesson else {}
        links = [dict(id=e["id"], head=keys[e["key"][0]]["key"], tail=keys[e["key"][2]]["key"],
                      type=e["key"][1], label=labels.get(e["id"], "")) for e in edges
                 if formal and not e["conflicts"] and e["id"] not in meta["trial_notes"] and
                 e["key"][0] in keys and e["key"][2] in keys][:4]
        chapters.append(dict(chapter.model_dump(exclude={"topics"}), status=status, topics=topics, links=links,
                             publication=meta, node_count=len(nodes), relation_count=len(edges),
                             pending_relations=len(meta["trial_notes"]) if formal else 0))
    names = {}
    for node in directory:
        key = groups.get((node["release_id"], node["id"]))
        if key:
            node["course_identity"] = key
            names.setdefault(key, set()).update(node["names"])
    for node in directory:
        if "course_identity" in node:
            node["names"] = sorted(names[node["course_identity"]])
    version = digest([config.model_dump(), [ch["publication"]["release_id"] for ch in chapters if ch["publication"]],
                      sorted((list(key), value) for key, value in groups.items())])
    return dict(course=course, name=config.name, view=view, version=version, chapters=chapters, directory=directory, bridges=bridges,
                published_chapters=sum(ch["status"] == "learning" for ch in chapters),
                confirmed_bridges=sum(b["status"] == "confirmed" for b in bridges))
