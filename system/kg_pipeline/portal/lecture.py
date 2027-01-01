"""Resolve a local lesson reading layout against one immutable, verified publication."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from flask import abort
from pydantic import Field

from ..contracts.base import Model, Text, ref
from ..llm.storage import load
from ..teaching.reading import recommend_reading
from .query import evidence, relation_proofs


Percent = Annotated[float, Field(ge=0, le=100)]
Point = Annotated[list[Percent], Field(min_length=2, max_length=2)]
Rectangle = Annotated[list[Percent], Field(min_length=4, max_length=4)]


class Preference(Model):
    owner_id: Text
    evidence_id: ref("evidence")
    highlight: Text


class Theme(Model):
    id: Text
    title: Text
    tone: Literal["green", "blue", "ochre", "violet", "rose"]
    desktop: Rectangle
    compact: Rectangle


class FocusNode(Model):
    concept_id: ref("concept")
    group: Text
    display: Text
    style: Literal["major", "feature", "normal", "long"]
    desktop: Point
    compact: Point
    reading: list[Preference]


class FocusRelation(Model):
    relation_id: ref("relation")
    label: Text
    desktop: Point
    compact: Point
    compact_route: Literal["left", "right", "curve"] = "curve"
    reading: Annotated[list[Preference], Field(min_length=1)]


class Lesson(Model):
    id: Text
    title: Text
    scope_level: Literal["lecture", "chapter"] = "lecture"
    chapter_id: ref("chapter")
    start_id: ref("concept")
    question: Text
    compact_height: Annotated[int, Field(ge=400, le=4000)]
    groups: Annotated[list[Theme], Field(min_length=1)]
    nodes: Annotated[list[FocusNode], Field(min_length=1)]
    edges: list[FocusRelation]


@lru_cache(maxsize=4)
def _lesson_index(path_text, mtime_ns, size, inode):
    return load(Path(path_text))


def local_lesson(data, release_id, lesson_id=None):
    path = data / "indexes/lecture-maps.json"
    if not path.is_file():
        return None
    stat = path.stat()
    content = _lesson_index(str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino)
    if content["version"] != "lecture-map-1" or not isinstance(content["releases"], dict):
        raise ValueError("invalid lecture map index")
    lessons = [Lesson.model_validate(raw) for raw in content["releases"].get(release_id, [])]
    if len({lesson.id for lesson in lessons}) != len(lessons):
        raise ValueError("duplicate lesson layout")
    if lesson_id:
        selected = next((lesson for lesson in lessons if lesson.id == lesson_id), None)
        if not selected:
            abort(404)
        return selected
    return lessons[0] if lessons else None


def local_teaching_notes(data, edition):
    """Withhold reviewed facts locally without changing their immutable model receipts."""
    path = data / "indexes/teaching-notes.json"
    if not edition or not path.is_file():
        return {}
    content = load(path)
    if not isinstance(content, dict) or not isinstance(content.get("editions"), dict):
        raise ValueError("invalid teaching review index")
    notes = content["editions"].get(edition["teaching_id"], {})
    facts = {fact["fact_id"] for fact in edition["facts"]}
    if not isinstance(notes, dict) or not notes.keys() <= facts or not all(isinstance(reason, str) and reason.strip() for reason in notes.values()):
        raise ValueError("invalid teaching review annotations")
    return notes


def highlight_spans(proof, highlight):
    """Map an exact quotation substring back through the verified original offsets."""
    if not highlight:
        return proof["original_spans"]
    quote = proof["quote"]
    spans = proof["original_spans"]
    if sum(span["end"] - span["start"] for span in spans) != len(quote):
        raise ValueError("original proof and quote lengths differ")
    result = []
    start = quote.find(highlight)
    while start >= 0:
        end, cursor = start + len(highlight), 0
        for span in spans:
            right = cursor + span["end"] - span["start"]
            lo, hi = max(start, cursor), min(end, right)
            if lo < hi:
                selected = dict(span, start=span["start"] + lo - cursor, end=span["start"] + hi - cursor)
                if selected not in result:
                    result.append(selected)
            cursor = right
        start = quote.find(highlight, start + 1)
    if not result:
        raise ValueError("highlight absent from original quotation")
    return result


class LectureReader:
    def __init__(self, bundle, lesson, nodes, edges, notes, teaching=None, teaching_notes=None):
        self.bundle, self.lesson, self.notes = bundle, lesson, notes
        self.teaching = teaching
        self.teaching_notes = teaching_notes or {}
        self.nodes = {row["id"]: row for row in nodes}
        self.edges = {row["id"]: row for row in edges}
        self.relations = {row["id"]: row for row in bundle["report"]["edges"]}
        self.focus_nodes = {row.concept_id: row for row in lesson.nodes}
        self.focus_edges = {row.relation_id: row for row in lesson.edges}
        self.proofs = {}
        self._validate()

    def _safe(self, rid):
        return rid not in self.notes and not self.edges[rid]["conflicts"]

    def _facts(self, owner, view):
        if not self.teaching or owner in self.edges and not self._safe(owner):
            return []
        order = ("summary", "definition", "relation", "condition", "method", "step", "property", "example", "label")
        return sorted([fact for fact in self.teaching["facts"] if fact["owner_id"] == owner
                       and view in ("merged", fact["source"]) and fact["fact_id"] not in self.teaching_notes],
                      key=lambda f:(f["source"],order.index(f["section"])))

    def _proofs(self, owner):
        if owner in self.proofs:
            return self.proofs[owner]
        if owner in self.edges:
            rows = relation_proofs(self.bundle, self.relations[owner], "merged")
        elif owner in self.nodes:
            card = self.bundle["cards"].get(owner)
            blocks = self.bundle["blocks"]
            if card:
                refs = list(dict.fromkeys(eid for item in recommend_reading(card, blocks)
                                          for eid in blocks[item["block_id"]]["evidence_ids"]))
                found = {row["evidence_id"]: row for row in evidence(self.bundle, refs, "merged")}
                rows = [found[eid] for eid in refs if eid in found]
            else:
                rows = []
        else:
            raise ValueError("unknown reading evidence owner")
        self.proofs[owner] = rows
        return rows

    def _preferred(self, pref):
        row = next((row for row in self._proofs(pref.owner_id) if row["evidence_id"] == pref.evidence_id), None)
        if not row or pref.highlight not in row["quote"]:
            raise ValueError("lecture reading preference differs from original evidence")
        return row

    def _incident(self, cid):
        return {rid for rid, row in self.edges.items() if cid in row["key"][::2]}

    def _validate(self):
        lesson = self.lesson
        groups = {theme.id for theme in lesson.groups}
        if (len(groups) != len(lesson.groups) or len(self.focus_nodes) != len(lesson.nodes)
                or len(self.focus_edges) != len(lesson.edges) or lesson.start_id not in self.focus_nodes
                or lesson.chapter_id not in self.bundle["report"]["snapshot"]["chapter_ids"]):
            raise ValueError("invalid lecture layout identities")
        for theme in lesson.groups:
            for x, y, width, height in (theme.desktop, theme.compact):
                if width <= 0 or height <= 0 or x + width > 100.00001 or y + height > 100.00001:
                    raise ValueError("lecture theme outside the graph")
        for node in lesson.nodes:
            actual = self.nodes[node.concept_id]
            if (node.group not in groups or node.display not in actual["names"]
                    or lesson.chapter_id not in {actual["chapter"], *actual["mentions"]}):
                raise ValueError("lecture node is outside its published identity or chapter")
            allowed = self._incident(node.concept_id) | {node.concept_id}
            self._validate_reading(node.reading, allowed)
        for edge in lesson.edges:
            ends = set(self.edges[edge.relation_id]["key"][::2])
            if not ends <= self.focus_nodes.keys() or not any(p.owner_id == edge.relation_id for p in edge.reading):
                raise ValueError("lecture relation lacks its published endpoints or original support")
            self._validate_reading(edge.reading, ends | {edge.relation_id})

    def _validate_reading(self, preferences, allowed):
        used = set()
        for pref in preferences:
            key = pref.owner_id, pref.evidence_id
            if pref.owner_id not in allowed or key in used:
                raise ValueError("unrelated or duplicate lecture reading preference")
            used.add(key)
            self._preferred(pref)

    def layout(self, view, nodes, edges):
        visible_nodes = {row["id"]: row for row in nodes}
        visible_edges = {row["id"] for row in edges}
        result = self.lesson.model_dump(exclude={"nodes", "edges"})
        result["nodes"] = [dict(row.model_dump(exclude={"reading"}),
                                display=row.display if row.display in visible_nodes[row.concept_id]["names"]
                                else visible_nodes[row.concept_id]["name"])
                           for row in self.lesson.nodes if row.concept_id in visible_nodes]
        result["edges"] = []
        for row in self.lesson.edges:
            if row.relation_id not in visible_edges or not self._safe(row.relation_id):
                continue
            value = row.model_dump(exclude={"reading"})
            first = self._preferred(row.reading[0])
            if view not in ("merged", first["source"]):
                value["label"] = None
            labels = {fact["text"] for fact in self._facts(row.relation_id,view) if fact["section"] == "label"}
            if len(labels) == 1:
                value["label"] = next(iter(labels))
            result["edges"].append(value)
        return result

    def reading(self, view, nodes, edges, cid=None, rid=None):
        if bool(cid) == bool(rid):
            abort(400)
        visible_nodes = {row["id"] for row in nodes}
        visible_edges = {row["id"] for row in edges}
        selected = cid or rid
        if cid and cid not in visible_nodes or rid and rid not in visible_edges:
            abort(404)
        unsafe = bool(rid and not self._safe(rid))
        warning = self.notes.get(rid) or ("当前关系存在来源分歧，请核对原文。" if unsafe else None)
        focused = self.focus_nodes.get(cid) if cid else self.focus_edges.get(rid)
        own = self._proofs(selected)
        items, seen = [], {}

        def add(owner, row, highlight="", exact=False):
            if view not in ("merged", row["source"]):
                return
            if owner in self.edges and (owner not in visible_edges or owner != rid and not self._safe(owner)):
                return
            if owner in self.nodes and owner not in visible_nodes:
                return
            key = owner, row["evidence_id"], row.get("condition", ""), highlight if exact else None
            if key in seen:
                return seen[key]
            if not exact:
                first = next((index for prior,index in seen.items() if prior[:3] == key[:3]),None)
                if first is not None:
                    return first
            seen[key] = len(items)
            role = ("explanation" if owner == cid else "pending" if unsafe and owner == rid else
                    "relation" if owner == rid else "reference" if owner in self.edges else "endpoint")
            pages = {str(value["page"]): aid for aid, value in self.bundle["media"].items()
                     if value["kind"] == "preview" and value["asset_id"] == row["asset_id"]}
            selected_spans = highlight_spans(row, highlight)
            items.append(dict(row, owner_id=owner, reading_role=role, highlight=highlight, asset_pages=pages,
                              highlight_spans=selected_spans))
            return seen[key]

        facts = []
        for fact in self._facts(selected,view):
            if fact["section"] == "label":
                continue
            citations = []
            for citation in fact["citations"]:
                proof = next((row for row in own if row["evidence_id"] == citation["evidence_id"]
                    and row["source"] == fact["source"] and row.get("condition", "") == fact["condition"]), None)
                if not proof:
                    raise ValueError("teaching fact lacks its original owner evidence")
                index = add(selected,proof,citation["highlight"],exact=True)
                citations.append(dict(evidence_id=citation["evidence_id"],proof_index=index))
            facts.append(dict(fact_id=fact["fact_id"],section=fact["section"],text=fact["text"],
                              source=fact["source"],conditions=fact["conditions"],citations=citations))

        if focused and not unsafe:
            for pref in focused.reading:
                add(pref.owner_id, self._preferred(pref), pref.highlight)
        for row in own:
            add(selected, row)
        if cid and not any(row["reading_role"] == "explanation" for row in items):
            incident = self._incident(cid) & visible_edges
            order = sorted(incident, key=lambda item: (item not in self.focus_edges, item))
            for edge in order:
                if not self._safe(edge):
                    continue
                for proof in self._proofs(edge):
                    add(edge, proof)
        review_count = sum(fact["owner_id"] == selected and view in ("merged", fact["source"])
                           and fact["fact_id"] in self.teaching_notes for fact in (self.teaching or {}).get("facts", []))
        return dict(kind="concept" if cid else "relation", id=selected, items=items, warning=warning,
                    teaching=dict(teaching_id=self.teaching["teaching_id"] if self.teaching else None,facts=facts,review_count=review_count),
                    explained=bool(cid and any(row["reading_role"] == "explanation" for row in items)))
