"""Evidence-bound equivalence between nodes of independently frozen learning releases."""

from itertools import combinations
from functools import lru_cache

from ..contracts import stable_id, validate_bundle
from ..graph.judgments import decide, judgment_plan
from ..graph.names import normalize
from ..llm import Config, status, records
from ..llm.plan import digest
from ..llm.storage import folder, load, save
from .http import graph_data
from .release import read


def identity_ref(bundle, concept_id):
    """Choose a literal name and a verified quotation owned by this specific node."""
    node = next((n for n in graph_data(bundle, "merged")[0] if n["id"] == concept_id), None)
    if node is None:
        raise ValueError("identity concept is absent from this release")
    refs = {eid for row in bundle["records"] if row["record_type"] == "SourceConcept" and
            row["concept_id"] == concept_id for eid in row["evidence_ids"]}
    quotes = {r["evidence_id"]: r["quote"] for r in bundle["records"] if r["record_type"] == "Evidence"
              and r["valid"] and r["evidence_id"] in refs}
    matches = [(name, eid) for name in node["names"] for eid, quote in quotes.items()
               if normalize(name) in normalize(quote)]
    if not matches:
        raise ValueError("node has no literal identity evidence")
    name, eid = min(matches, key=lambda p: (p[0] != node["name"], -min(len(quotes[p[1]]), 350), p))
    return dict(release_id=bundle["release"]["release_id"], concept_id=concept_id, name=name, evidence_id=eid)


def node_key(ref):
    return ref["release_id"], ref["concept_id"]


def _quote(data, course, ref):
    bundle = read(data / "releases", ref["release_id"])
    if bundle["release"]["course_id"] != course or bundle["release"]["purpose"] != "learning":
        raise ValueError("identity requires a learning release of this course")
    if identity_ref(bundle, ref["concept_id"]) != ref:
        raise ValueError("identity citation differs from verified node")
    return next(r["quote"] for r in bundle["records"] if r["record_type"] == "Evidence" and
                r["evidence_id"] == ref["evidence_id"])


def identity_plan(data, course, pairs, config):
    objects = {}
    for pair in pairs:
        if len(pair) != 2 or pair[0]["release_id"] == pair[1]["release_id"]:
            raise ValueError("identity pair requires two separate releases")
        left, right = sorted(pair, key=node_key)
        key = digest([node_key(left), node_key(right)])
        if key in objects or left["evidence_id"] == right["evidence_id"]:
            raise ValueError("duplicate or non-independent identity evidence")
        objects[key] = dict(target=dict(pair=[dict(name=r["name"], evidence_id=r["evidence_id"]) for r in (left, right)]),
                            evidence={r["evidence_id"]: _quote(data, course, r) for r in (left, right)})
    if not objects:
        raise ValueError("identity verification requires candidates")
    version = digest(pairs)
    context = dict(course_id=course, scope_id=stable_id("scope", course, ["course-identity-1", version]),
                   dataset_version=version[:24], experiment_id=f"experiment:{course}:{config.experiment}",
                   group_no=config.group, model=config.model,
                   config_hash=digest(config.model_dump(exclude={"account", "budget_cny"})))
    return judgment_plan(config, context, "course", "synonym", objects, version)


def _resolved(data, course, pairs, config, job_id):
    plan = identity_plan(data, course, pairs, config)
    root = data / "runs"
    state = load(folder(root, job_id) / "state.json")
    if plan.job_id != job_id or state["metadata"] != plan.metadata or status(root, job_id)["status"] != "complete":
        raise ValueError("identity verification is incomplete or changed")
    decisions = decide(plan, root)
    credentials = records(root, job_id)
    validate_bundle(credentials + decisions)
    kept = {r["request_id"]: r for r in credentials if r["record_type"] == "Request"}
    if set(kept) != {t.request_id for t in plan.tasks} or any(
            kept[t.request_id]["decision_id"] != t.decision_id or kept[t.request_id]["input_hash"] != t.input_hash or
            kept[t.request_id]["vote_no"] != t.number or kept[t.request_id]["object_key"] != t.chunk_id or
            kept[t.request_id]["config_hash"] != plan.metadata["config_hash"] for t in plan.tasks):
        raise ValueError("identity request differs from the frozen verification plan")
    verdicts = {d["target_id"]: d["verdict"] for d in decisions}
    groups = {}
    accepted = set()
    for pair in pairs:
        a, b = sorted(map(node_key, pair))
        groups.setdefault(a, {a}); groups.setdefault(b, {b})
        if verdicts[digest([a, b])] == "same":
            accepted.add((a, b))
    # Require direct agreement for every pair in a group, including closure pairs.
    # Never merge two distinct concepts of the same immutable chapter release.
    for a, b in sorted(accepted):
        group = groups[a] | groups[b]
        if len({r for r, _ in group}) != len(group) or any(p not in accepted for p in combinations(sorted(group), 2)):
            continue
        for member in group:
            groups[member] = group
    return {member: stable_id("concept", course, ["course-identity-1", sorted(group)])
            for member, group in groups.items() if len(group) > 1}


def _path(data, course):
    if not course.isalnum():
        raise ValueError("invalid identity course")
    return data / "indexes" / f"course-identity-{course}.json"


def register_identities(data, course, pairs, config):
    plan = identity_plan(data, course, pairs, config)
    resolved = _resolved(data, course, pairs, config, plan.job_id)
    path = _path(data, course)
    path.parent.mkdir(parents=True, exist_ok=True)
    save(path, dict(version="course-identity-1", pairs=pairs, config=config.model_dump(), job_id=plan.job_id))
    return resolved


@lru_cache(maxsize=8)
def _cached(data, course, stamp, state_stamp):
    receipt = load(_path(data, course))
    if receipt["version"] != "course-identity-1":
        raise ValueError("unknown course identity version")
    return _resolved(data, course, receipt["pairs"], Config.model_validate(receipt["config"]), receipt["job_id"])


def identities(data, course):
    path = _path(data, course)
    if not path.is_file():
        return {}
    receipt = load(path)
    state = folder(data / "runs", receipt["job_id"]) / "state.json"
    return _cached(data, course, path.stat().st_mtime_ns, state.stat().st_mtime_ns)
