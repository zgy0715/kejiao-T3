"""Request selection always resolves one immutable release."""

from functools import lru_cache
from pathlib import Path
from flask import Blueprint, abort, request

from ..llm.storage import load
from .cards import positions
from .query import evidence, filtered, number, page, relation_proofs, search
from .release import current, learning_chapters, read


@lru_cache(maxsize=4)
def _notes_index(path_text, mtime_ns, size, inode):
    return load(Path(path_text))


def metadata(bundle, data=None):
    release = bundle["release"]
    report = bundle["report"]
    snap = report["snapshot"]
    views = dict(merged=snap["snapshot_id"], ppt=None, sub=None)
    for r in bundle["records"]:
        if r["record_type"] == "Snapshot":
            views[r["source_kind"]] = r["snapshot_id"]
    notes = {}
    if data is not None and release["purpose"] in {"trial", "learning"}:
        path = data / "indexes/trial-notes.json"
        if path.exists():
            stat = path.stat()
            index = _notes_index(str(path), stat.st_mtime_ns, stat.st_size, stat.st_ino)
            if not isinstance(index, dict):
                raise ValueError("invalid trial notes")
            if "releases" in index:
                if not isinstance(index["releases"], dict):
                    raise ValueError("invalid trial notes")
                notes = index["releases"].get(release["release_id"], {})
            elif index["release_id"] == release["release_id"]:
                notes = index["notes"]
            if (not isinstance(notes, dict) or not notes.keys() <= {e["id"] for e in report["edges"]}
                    or not all(isinstance(v, str) and v.strip() for v in notes.values())):
                raise ValueError("invalid trial annotations")
    chunks = {r["chunk_id"] for r in bundle["records"] if r["record_type"] == "Chunk"}
    result = dict(release, views=views, chapters=snap["chapter_ids"], redirects=report["redirects"],
                  chunk_count=len(chunks), trial_notes=dict(notes))
    if data is not None:
        from .lecture import local_lesson
        lesson = local_lesson(data, release["release_id"])
        if lesson:
            result["lecture_title"] = lesson.title
    return result


def select(root, args):
    if any(
        k in args and not isinstance(args[k], str)
        for k in ("course", "release_id", "view", "source", "snapshot_id", "purpose", "comparison_id", "chapter")
    ):
        abort(400)
    rid = args.get("release_id")
    if rid:
        bundle = read(root, rid)
    else:
        choices = [
            b
            for b in current(root)
            if args.get("course", b["release"]["course_id"]) == b["release"]["course_id"]
            and args.get("purpose", b["release"]["purpose"]) == b["release"]["purpose"]
            and (not args.get("chapter") or args["chapter"] in b["report"]["snapshot"]["chapter_ids"])
        ]
        if not choices:
            abort(404)
        preferred = learning_chapters(root).get(args.get("chapter")) if args.get("chapter") else None
        bundle = preferred if preferred in choices else min(
            choices, key=lambda b: ["learning", "trial", "experiment"].index(b["release"]["purpose"])
        )
    meta = metadata(bundle)
    source = args.get("source")
    alias = "merged" if source == "mixed" else source
    view = args.get("view", alias or "merged")
    if view not in meta["views"] or (source is not None and alias != view):
        abort(400)
    sid = meta["views"][view]
    if (
        not sid
        or args.get("snapshot_id", sid) != sid
        or args.get("course", meta["course_id"]) != meta["course_id"]
        or args.get("purpose", meta["purpose"]) != meta["purpose"]
        or ("comparison_id" in args and args["comparison_id"] not in meta["comparison_ids"])
    ):
        abort(409)
    return bundle, dict(
        course=meta["course_id"],
        release_id=meta["release_id"],
        view=view,
        snapshot_id=sid,
        coverage=meta["coverage"],
        purpose=meta["purpose"],
    )


def graph_data(bundle, view):
    nodes = []
    for node in bundle["nodes"]:
        sources = [s for s in node["roles"] if view in ("merged", s)]
        if not sources:
            continue
        names = list(dict.fromkeys(name for s in sources for name in node["names"][s]))
        preferred = bundle["report"].get("canonical_names", {}).get(node["id"])
        if preferred:
            names = list(dict.fromkeys([preferred, *names]))
        nodes.append(
            dict(
                node,
                names=names,
                name=names[0],
                roles={s: node["roles"][s] for s in sources},
                explained=any(node["roles"][s] == "explained" for s in sources),
            )
        )
    edges = []
    for edge in bundle["report"]["edges"]:
        sources = [s["source"] for s in edge["sources"] if view in ("merged", s["source"])]
        if sources:
            edges.append(
                dict(
                    id=edge["id"],
                    key=edge["key"],
                    state=edge["state"],
                    conflicts=edge["conflicts"],
                    sources=sources,
                )
            )
    return nodes, edges


def card(bundle, cid, view):
    result = []
    for bid in bundle["cards"].get(cid, {}).get("blocks", []):
        block = bundle["blocks"][bid]
        source = next(k for k, v in metadata(bundle)["views"].items() if v == block["source_snapshot_id"])
        if view in ("merged", source):
            result.append(dict(source=source, text=block["text"], evidence_id=block["evidence_ids"][0]))
    return dict(blocks=result, missing_fields=["example"] if result else ["explanation"])


def portal(data, answer, validate, similarity, questions=None):
    api = Blueprint("portal", __name__, url_prefix="/api")
    root = data / "releases"

    @api.before_request
    def check_parameters():
        if any(len(request.args.getlist(k)) != 1 for k in request.args):
            abort(400)
        if "limit" in request.args:
            number(request.args["limit"], 500)

    @api.after_request
    def private(response):
        response.headers["Cache-Control"] = "private, no-store"
        return response

    @api.errorhandler(FileNotFoundError)
    def missing(error):
        return dict(code="MISSING_RELEASE", error="版本不存在，请重新加载"), 404

    @api.errorhandler(KeyError)
    @api.errorhandler(ValueError)
    def invalid(error):
        return dict(code="INVALID_RELEASE", error="发布校验失败，请检查本地版本"), 409

    @api.get("/pilots")
    def pilots():
        from ..graph.pilot import inspection

        return inspection(data)

    @api.get("/archive")
    def archive_index():
        from .archive import catalog

        return catalog(data)

    @api.get("/archive/<version>/<course>")
    def archive_graph(version, course):
        from .archive import graph

        return graph(data, version, course, request.args)

    @api.get("/course-map")
    def course_catalog():
        from .course_map import catalog
        return catalog(data)

    @api.get("/course-map/<course>")
    def course_overview(course):
        from .course_map import course_map
        return course_map(data, course, request.args.get("view", "merged"))

    @api.get("/materials")
    def materials():
        from .materials import reader

        return reader(data)[0]

    @api.get("/materials/<version>/pages/<int:page_no>")
    def preview(version, page_no):
        from .materials import reader
        from .media import serve

        public, images = reader(data)
        if public.get("version") != version:
            abort(404)
        return serve(data / "raw", images, str(page_no))

    @api.get("/studies")
    def study_catalog():
        from .retrospective import catalog

        return catalog(data, request.args.get("course"))

    @api.get("/studies/<comparison>")
    @api.get("/studies/<comparison>/relations/<rid>")
    @api.get("/studies/<comparison>/export")
    def retrospective_study(comparison, rid=None):
        from .retrospective import study

        selected = study(data, comparison)
        if rid:
            return selected.detail(rid)
        if request.path.endswith("/export"):
            return selected.download(request.args.get("format", "json"))
        return selected.overview()

    @api.get("/meta")
    def meta():
        if "release_id" in request.args:
            return dict(courses=[metadata(read(root, request.args["release_id"]), data)])
        choices = current(root)
        active = [b["release"]["release_id"] for b in choices]
        if request.args.get("history") == "1":
            ids = {b["release"]["release_id"] for b in choices}
            for file in sorted(root.glob("*.json")):
                if len(file.stem) == 64 and not file.stem.startswith("current-"):
                    rid = load(file)["release"]["release_id"]
                    if rid not in ids:
                        choices.append(read(root, rid))
        return dict(courses=[metadata(b, data) for b in choices], current=active,
                    materials=(data / "indexes/reader.json").is_file())

    @api.get("/search")
    def lookup():
        bundle, info = select(root, request.args)
        nodes, _ = graph_data(bundle, info["view"])
        matches = search(bundle, nodes, request.args, info["view"])
        return dict(info, **page(matches, info, request.args, "search"))

    @api.get("/lecture-map")
    @api.get("/lecture-reading")
    def lecture():
        from .lecture import LectureReader, local_lesson, local_teaching_notes
        from ..teaching.edition import read_edition

        bundle, info = select(root, request.args)
        lesson = local_lesson(data, info["release_id"], request.args.get("lesson_id"))
        if lesson is None:
            if request.path.endswith("reading"):
                abort(404)
            return dict(info, available=False)
        merged_nodes, merged_edges = graph_data(bundle, "merged")
        edition = read_edition(data,info["release_id"])
        reader = LectureReader(bundle, lesson, merged_nodes, merged_edges, metadata(bundle, data)["trial_notes"],
                               edition, local_teaching_notes(data,edition))
        nodes, edges = graph_data(bundle, info["view"])
        if request.path.endswith("reading"):
            return dict(info, **reader.reading(info["view"], nodes, edges, request.args.get("concept_id"),
                                                request.args.get("relation_id")))
        return dict(info, available=True, layout=reader.layout(info["view"], nodes, edges),
                    total_nodes=len(nodes), total_edges=len(edges))

    @api.get("/graph")
    @api.get("/node")
    @api.get("/concepts/<cid>")
    @api.get("/concepts/<cid>/relations")
    def graph(cid=None):
        args = request.args
        bundle, info = select(root, args)
        view = info["view"]
        nodes, edges = graph_data(bundle, view)
        cid = cid or args.get("concept_id")
        if request.path == "/api/node" and not cid:
            matches = [n for n in nodes if args.get("name") in n["names"]]
            if not matches:
                abort(404)
            if len(matches) > 1:
                return dict(info, candidates=matches)
            cid = matches[0]["id"]
        nodes, edges, featured = filtered(bundle, nodes, edges, args, cid)
        info.update(
            featured_relations=featured,
            total=len(edges),
            filters={k: args.get(k) for k in ("chapter", "source_state", "relation_type")},
        )
        if request.path.endswith("/relations"):
            return dict(info, **page(edges, info, args, cid))
        if request.path != "/api/graph":
            node = next(n for n in nodes if n["id"] == cid)
            content = card(bundle, cid, view)
            refs = [b["evidence_id"] for b in content["blocks"]]
            return dict(
                info,
                node=node,
                learning_card=content,
                evidence=evidence(bundle, refs, view),
                relations=edges[:3],
            )
        neighbours = list(dict.fromkeys(k for e in edges for k in e["key"][::2] if k != cid))
        if cid:
            visible = neighbours[: number(args.get("neighbours", 8), 10000)]
            keep = set(visible) | {cid}
            slots = bundle.get("slots", {}).get(str(len(visible)))
            if slots is None:  # Historical layouts and custom expansion sizes.
                slots = positions(len(visible))
            coords = dict(zip(visible, slots, strict=True))
            coords[cid] = (0, 0)
            nodes = [dict(n, x=coords[n["id"]][0], y=coords[n["id"]][1]) for n in nodes if n["id"] in keep]
            edges = [e for e in edges if set(e["key"][::2]) <= keep]
        if "limit" in args or "cursor" in args:
            batch = page(edges, info, args, ["graph", cid])
            edges = batch["items"]
            endpoints = {k for e in edges for k in e["key"][::2]} | {cid}
            nodes = [n for n in nodes if n["id"] in endpoints]
            info.update(batch)
        return dict(
            info,
            nodes=nodes,
            edges=edges,
            neighbour_total=len(neighbours),
            truncated=bool(cid and len(nodes) < len(neighbours) + 1),
        )

    @api.get("/relations/<rid>/evidence")
    def proof(rid):
        bundle, info = select(root, request.args)
        for edge in bundle["report"]["edges"]:
            if edge["id"] == rid:
                items = relation_proofs(bundle, edge, info["view"])
                if items:
                    candidate = next(
                        (
                            c["id"]
                            for c in bundle["report"].get("candidates", [])
                            if c["key"] == edge["key"]
                        ),
                        None,
                    )
                    review = next(
                        (
                            r
                            for r in (bundle["review"] or {}).get("reviews", [])
                            if r["candidate_id"] == candidate
                        ),
                        None,
                    )
                    return dict(
                        info,
                        items=items,
                        key=edge["key"],
                        conflicts=edge["conflicts"],
                        review_verdict=review["verdict"] if review else None,
                        review_status=review["status"] if review else "pending" if candidate else None,
                        review_evidence=evidence(bundle, review["quotes"], "ppt")
                        if review and info["view"] == "merged"
                        else [],
                    )
        abort(404)

    @api.get("/snapshots/<sid>")
    @api.get("/runs")
    @api.get("/runs/<run>")
    def records(sid=None, run=None):
        bundle, info = select(root, request.args)
        if sid:
            for snap in [bundle["report"]["snapshot"], *bundle["records"]]:
                if snap["record_type"] == "Snapshot" and snap["snapshot_id"] == sid:
                    return dict(info, snapshot=snap)
            abort(404)
        rows = [
            r
            for r in bundle["records"]
            if r["record_type"] == "Run"
            and all(
                str(r[k]) == request.args[k]
                for k in ("source_kind", "replicate_no", "scope_id", "experiment_id", "group_no")
                if k in request.args
            )
        ]
        if run:
            for r in rows:
                if r["run_id"] == run:
                    return dict(info, run=r)
            abort(404)
        return dict(info, **page(rows, info, request.args, "runs"))

    @api.get("/metrics")
    @api.get("/insights")
    @api.get("/export")
    @api.get("/comparisons")
    @api.get("/comparisons/<comparison>")
    def research(comparison=None):
        from .insights import download, insights

        bundle, info = select(root, request.args)
        if request.path == "/api/export":
            return download(bundle, info, request.args.get("format", "json"))
        result = insights(bundle)
        comp = result["comparison"]
        if comparison:
            if not comp or comp["comparison_id"] != comparison:
                abort(404)
            rows = result.pop("candidates")
            return dict(info, **result, **page(rows, info, request.args, comparison))
        if request.path == "/api/comparisons":
            return dict(info, items=[comp] if comp else [], unavailable=result["unavailable"])
        return dict(info, **result)

    @api.get("/media/<aid>")
    def media(aid):
        from .media import serve

        bundle, _ = select(root, request.args)
        return serve(data / "raw", bundle["media"], aid)

    @api.post("/question")
    def question():
        from .question import ask

        body = request.get_json(silent=True)
        if not isinstance(body, dict) or ("online" in body and type(body["online"]) is not bool):
            abort(400)
        bundle, info = select(root, body)
        nodes, edges = graph_data(bundle, info["view"])
        blocked = metadata(bundle, data)["trial_notes"]
        if body.get("online") and questions and questions.permits(info, body):
            from .model_question import apply_question_review

            generate, verify, jobs = questions.callbacks(info, bundle["release"]["scope_id"])
            result = ask(bundle, info, nodes, body, generate, verify, similarity, blocked=blocked)
            path = data / "indexes/question-review-notes.json"
            if path.is_file():
                notes = load(path)
                if not isinstance(notes, dict) or any(not isinstance(v, str) or not v.strip() for v in notes.values()):
                    raise ValueError("invalid question review notes")
                result = apply_question_review(result, jobs, notes)
            return dict(result, jobs=jobs)
        teaching = None
        if not body.get("online") and not answer and not validate:
            from ..teaching.edition import read_edition
            from .lecture import local_teaching_notes

            edition = read_edition(data, info["release_id"])
            if edition:
                notes = local_teaching_notes(data, edition)
                teaching = [f for f in edition["facts"] if f["fact_id"] not in notes and f["owner_id"] not in blocked]
        return ask(bundle, info, nodes, body, answer, validate, similarity, teaching=teaching, blocked=blocked)

    @api.get("/question/policy")
    def question_policy():
        _, info = select(root, request.args)
        return questions.policy(info, request.args.get("concept_id")) if questions else dict(available=False)

    return api
