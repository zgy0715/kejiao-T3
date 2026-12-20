"""Source-local candidate retrieval and conservative cluster resolution."""

from collections import defaultdict
from difflib import SequenceMatcher
from itertools import combinations
from math import hypot, sumprod
import unicodedata

from pydantic import Field, PositiveInt

from ..contracts import stable_id
from ..contracts.base import Model, Text


class FeatureRule(Model):
    required: list[Text] = Field(min_length=2)
    distinction: Text


class Lexicon(Model):
    model: Text
    revision: Text
    tokenizer: Text
    vectors: dict[Text, list[float]]
    aliases: dict[Text, list[Text]] = {}
    features: dict[Text, FeatureRule] = {}
    character_threshold: float = Field(default=0.7, ge=0, le=1)
    cosine_threshold: float = Field(default=0.8, ge=-1, le=1)
    neighbors: PositiveInt = 5


def normalize(name):
    return "".join(unicodedata.normalize("NFKC", name).casefold().split())


def candidates(mentions, lexicon):
    representatives = {}
    for mid, name, _ in sorted(mentions):
        representatives.setdefault(normalize(name), mid)
    vectors = {}
    for name in representatives:
        vector = lexicon.vectors.get(name)
        if not vector or not (length := hypot(*vector)):
            raise ValueError("missing or zero local semantic vector")
        vectors[name] = [v / length for v in vector]
    if len({len(v) for v in vectors.values()}) > 1:
        raise ValueError("inconsistent vector dimensions")
    aliases = set()
    for name, variants in lexicon.aliases.items():
        aliases.update(combinations(sorted({normalize(n) for n in [name, *variants]}), 2))
    hits, nearest = defaultdict(dict), defaultdict(list)
    for a, b in combinations(sorted(representatives), 2):
        if (a, b) in aliases:
            hits[a, b]["dictionary"] = 1.0
        similarity = SequenceMatcher(None, a, b, autojunk=False).ratio()
        if similarity >= lexicon.character_threshold:
            hits[a, b]["character"] = similarity
        cosine = max(-1.0, min(1.0, sumprod(vectors[a], vectors[b])))
        if cosine >= lexicon.cosine_threshold:
            nearest[a].append((-cosine, b))
            nearest[b].append((-cosine, a))
    for a, neighbors in nearest.items():
        for negative, b in sorted(neighbors)[:lexicon.neighbors]:
            hits[tuple(sorted((a, b)))]["embedding"] = -negative
    pairs, scores = {}, []
    for (a, b), methods in sorted(hits.items()):
        left, right = sorted((representatives[a], representatives[b]))
        pairs[left + "|" + right] = (a, b)
        for method, score in methods.items():
            scores.append(dict(left=left, right=right, method=method, score=score))
    return pairs, scores


def freeze(course, mentions, pairs, verdicts, preferred=()):
    if pairs.keys() != verdicts.keys() or any(v not in {"same", "different", "uncertain"}
                                               for v in verdicts.values()):
        raise ValueError("missing synonym decisions")
    names = {normalize(name) for _, name, _ in mentions}
    ids = {n: stable_id("concept", course, ["term-v1", n]) for n in names}
    adjacent = defaultdict(set)
    for key, (a, b) in pairs.items():
        if verdicts[key] == "same":
            adjacent[a].add(b)
            adjacent[b].add(a)
    conflicts = []
    while names:
        stack, cluster = [min(names)], set()
        while stack:
            node = stack.pop()
            if node not in cluster:
                cluster.add(node)
                stack.extend(adjacent[node])
        names -= cluster
        if any(set(pair) <= cluster and verdicts[key] != "same" for key, pair in pairs.items()):
            conflicts.append(sorted(cluster))
        else:
            # A registered headword takes priority only within a confirmed cluster.
            anchors = cluster.intersection(normalize(n) for n in preferred)
            root = ids[min(anchors or cluster)]
            ids.update(dict.fromkeys(cluster, root))
    return ids, conflicts
