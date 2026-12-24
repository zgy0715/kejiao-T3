"""Explicit read-only projection of legacy display files. Never accepts a release ID."""

from collections import Counter
from functools import lru_cache
from math import cos, sin, sqrt
from typing import Annotated, Literal

from flask import abort
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from ..llm.cli import read
from ..llm.plan import digest
from ..llm.storage import save
from .cards import positions

Name = Annotated[str, Field(min_length=1)]
Slug = Annotated[str, Field(pattern=r"^[a-zA-Z0-9_-]+$")]
KINDS = {"包含": "contains", "先修": "prerequisite", "应用": "applied_in", "对比": "contrasts"}


class Course(BaseModel):
    name: Name
    chapters: dict[Slug, Name]


class Node(BaseModel):
    name: Name
    desc: str = ""
    display: str = ""
    chunk_count: int = Field(default=1, ge=0, strict=True)


class Link(BaseModel):
    source: Name
    target: Name
    type: Literal["包含", "先修", "应用", "对比"]
    evidence: str = ""


class Section(BaseModel):
    nodes: list[Node]
    edges: list[Link]


class Display(BaseModel):
    model_config = ConfigDict(extra="ignore")
    course: Slug
    graphs: dict[Literal["ppt", "sub"], dict[Slug, Section]]


def merge(parts, view="merged", chapter=""):
    nodes, edges = {}, {}
    for source in ("ppt", "sub"):
        if view not in ("merged", source):
            continue
        for ch, part in sorted(parts.get(source, {}).items()):
            if chapter and ch != chapter:
                continue
            for n in part["nodes"]:
                name = n["name"]
                row = nodes.setdefault(name, dict(id=name, name=name, roles={}, notes=[],
                                                  support=n["chunk_count"], names=[name]))
                row["roles"][source] = "archive"
                if n["display"] and n["display"] not in row["names"]:
                    row["names"].append(n["display"])
                row["notes"].append(dict(source=source, chapter=ch, text=n["desc"]))
            for e in part["edges"]:
                key = (e["source"], KINDS[e["type"]], e["target"])
                row = edges.setdefault(key, dict(id=digest(key), key=key, sources=[], notes=[], state=None, conflicts=[]))
                if source not in row["sources"]:
                    row["sources"].append(source)
                row["notes"].append(dict(source=source, chapter=ch, text=e["evidence"]))
    return list(nodes.values()), list(edges.values())


def register(data, directory):
    courses = TypeAdapter(dict[Slug, Course]).validate_python(read(directory / "courses.json"))
    items = {}
    for cid, course in courses.items():
        display = Display.model_validate(read(directory / "graphs" / f"{cid}_graphs_display.json"))
        if display.course != cid:
            raise ValueError("archive course mismatch")
        for sections in display.graphs.values():
            for ch, section in sections.items():
                names = {n.name for n in section.nodes}
                if ch not in course.chapters or len(names) != len(section.nodes) or any(
                    e.source not in names or e.target not in names for e in section.edges
                ):
                    raise ValueError("invalid chapter or archive endpoints")
        parts = display.model_dump()["graphs"]
        nodes, edges = merge(parts)
        if not nodes:
            raise ValueError("empty course")
        summary = dict(id=cid, name=course.name, chapters=course.chapters, nodes=len(nodes), edges=len(edges),
                       coverage={s: list(parts.get(s, {})) for s in ("ppt", "sub")})
        items[cid] = dict(summary=summary, parts=parts)
    if not items:
        raise ValueError("empty archive")
    path = data / "indexes/archive.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, dict(version=digest(items), items=items))
    return catalog(data)


def _load(data):
    path = data / "indexes/archive.json"
    if not path.exists():
        return None, {}
    obj = read(path)
    if digest(obj["items"]) != obj["version"]:
        raise ValueError("archive changed")
    return obj["version"], obj["items"]


def catalog(data):
    version, items = _load(data)
    return dict(version=version, courses=[item["summary"] for item in items.values()])


@lru_cache(maxsize=64)
def layout(count, links):
    """Stable starting points, short springs on links and separation between unrelated nodes."""
    if count <= 8:
        return positions(count)
    points = [[sqrt(i) * cos(2.4 * i), sqrt(i) * sin(2.4 * i)] for i in range(count)]
    for step in range(45):
        shifts = [[-x * .025, -y * .025] for x, y in points]
        for i, (x, y) in enumerate(points):
            for j in range(i):
                dx, dy = x - points[j][0], y - points[j][1]
                distance = dx * dx + dy * dy
                if distance > 15:
                    continue
                k = .6 / max(.001, distance) - .04
                shifts[i][0] += dx * k
                shifts[i][1] += dy * k
                shifts[j][0] -= dx * k
                shifts[j][1] -= dy * k
        for i, j in links:
            for axis in (0, 1):
                force = .17 * (points[i][axis] - points[j][axis])
                shifts[i][axis] -= force
                shifts[j][axis] += force
        for p, (dx, dy) in zip(points, shifts):
            scale = (1 - step / 46) / max(1, sqrt(dx * dx + dy * dy))
            p[0] += dx * scale
            p[1] += dy * scale
    return [[round(300 * x / sqrt(count), 2), round(240 * y / sqrt(count), 2)] for x, y in points]


def overview(item, view, chapter, kind):
    groups = []
    memberships = Counter()
    for cid in item["summary"]["chapters"]:
        if chapter and cid != chapter:
            continue
        nodes, edges = merge(item["parts"], view, cid)
        if kind:
            edges = [e for e in edges if e["key"][1] == kind]
        degree = Counter(n for e in edges for n in e["key"][::2])
        if kind:
            nodes = [n for n in nodes if degree[n["id"]]]
        nodes.sort(key=lambda n: (-degree[n["id"]], -n["support"]))
        names = [n["name"] for n in nodes]
        memberships.update(names)
        groups.append(dict(id=cid, count=len(names), relations=len(edges), topics=names[:4],
                           shared=names))
    for group in groups:
        group["shared"] = [n for n in group["shared"] if memberships[n] > 1]
    return groups


def graph(data, version, course, args):
    actual, items = _load(data)
    if version != actual or course not in items:
        raise FileNotFoundError
    item = items[course]
    params = {"view": ("merged", "ppt", "sub"), "scope": ("core", "full", "overview"),
              "chapter": ("", *item["summary"]["chapters"]), "kind": ("", *KINDS.values()),
              "expand": ("0", "1")}
    if set(args) - params.keys() - {"focus"} or any(
        k in args and args[k] not in choices for k, choices in params.items()
    ):
        abort(400)
    nodes, edges = merge(item["parts"], args.get("view", "merged"), args.get("chapter", ""))
    focus, kind = args.get("focus"), args.get("kind")
    if kind:
        edges = [e for e in edges if e["key"][1] == kind]
    degree = Counter(n for e in edges for n in e["key"][::2])
    if kind:
        nodes = [n for n in nodes if degree[n["id"]]]
    nodes.sort(key=lambda n: -(degree[n["id"]] * 2 + min(n["support"], 6)))
    directory = [dict(name=n["name"], names=n["names"], degree=degree[n["id"]]) for n in nodes]
    if not focus and args.get("scope") == "overview":
        groups = overview(item, args.get("view", "merged"), args.get("chapter"), kind)
        selected = []
        if args.get("chapter"):
            # Sample real one-hop branches, preserving endpoints, direction and evidence.
            used = set()
            ordered = sorted(edges, key=lambda e: (
                -len(e["sources"]), -sum(degree[n] for n in e["key"][::2]), e["key"]))
            for node in nodes:
                root = node["id"]
                if root in used:
                    continue
                branch = []
                for edge in ordered:
                    head, _, tail = edge["key"]
                    if root not in (head, tail) or used.intersection((head, tail)):
                        continue
                    neighbour = tail if root == head else head
                    if neighbour == root:
                        continue
                    used.add(neighbour)
                    branch.append(edge)
                    if len(branch) == 3 or len(selected) + len(branch) >= 9:
                        break
                if branch:
                    used.add(root)
                    selected.extend(branch)
                if len(selected) >= 9:
                    break
            preview = [n for n in nodes if n["id"] in used] or nodes[:8]
            for n in preview:
                n.update(x=0, y=0, degree=degree[n["id"]])
        else:
            preview = []
        return dict(purpose="archive", course=item["summary"], version=version, groups=groups,
                    total_edges=len(edges), directory=directory, neighbours=0, nodes=preview, edges=selected)
    neighbours = []
    if focus:
        if not any(n["id"] == focus for n in nodes):
            abort(404)
        edges = [e for e in edges if focus in e["key"][::2]]
        names = {v for e in edges for v in e["key"][::2]} - {focus}
        neighbours = [n for n in nodes if n["id"] in names]
        nodes = [next(n for n in nodes if n["id"] == focus)]
        nodes += neighbours if args.get("expand") == "1" else neighbours[:8]
    elif args.get("scope") != "full":
        nodes = nodes[:80]
    index = {n["id"]: i for i, n in enumerate(nodes)}
    edges = [e for e in edges if all(v in index for v in e["key"][::2])]
    links = tuple((index[e["key"][0]], index[e["key"][2]]) for e in edges)
    coords = ([(0, 0), *positions(len(nodes)-1)] if focus and len(nodes) <= 9 else layout(len(nodes), links))
    for node, (x, y) in zip(nodes, coords, strict=True):
        node.update(x=x, y=y, degree=degree[node["id"]])
    return dict(purpose="archive", course=item["summary"], version=version, nodes=nodes, edges=edges,
                directory=directory, neighbours=len(neighbours))
