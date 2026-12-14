"""Compare embedding retrieval, a BM25 keyword baseline and the two combined, on hand-judged questions.

    python evaluate.py pool    # writes eval/pool.txt: every method's top 10, mixed, unlabeled
    python evaluate.py         # scores them against eval/judgments.json

Pooled judging: every report either method put in its top 10 is read and marked
relevant or not, without knowing which method returned it.
"""
import json
import math
import re
import sys
from collections import Counter

import numpy as np

from build import DATA, HERE, QUERY_PREFIX, embedder

EVAL, K = HERE / "eval", 10
METHODS = ("embedding", "keyword", "combined")
STOP = set("a an and are as at be been by did do for from had has have how in into is it its of on or "
           "that the their them there they this to was were what when where which while who why with".split())


def tokens(text):
    # light plural/-ing/-ed stripping so the baseline is not a straw man
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [stem(w) for w in words if w not in STOP]


def stem(w):
    return re.sub(r"(?<=[a-z]{3})e$", "", re.sub(r"(?<=[a-z]{3})(ing|ed|es|s)$", "", w))


def bm25_index(texts, k1=1.2, b=0.75):
    docs = [Counter(tokens(t)) for t in texts]
    lengths = np.array([sum(d.values()) for d in docs])
    norm = k1 * (1 - b + b * lengths / lengths.mean())
    post = {}
    for i, d in enumerate(docs):
        for w, f in d.items():
            post.setdefault(w, []).append((i, f))

    def search(query, n=K):
        score = np.zeros(len(docs))
        for w in set(tokens(query)):
            hits = post.get(w, [])
            idf = math.log(1 + (len(docs) - len(hits) + 0.5) / (len(hits) + 0.5))
            for i, f in hits:
                score[i] += idf * f * (k1 + 1) / (f + norm[i])
        return [int(i) for i in np.argsort(-score, kind="stable")[:n] if score[i] > 0]

    return search


def fuse(*rankings, k=60, n=K):
    """Reciprocal rank fusion, with the usual k=60. Ties go to the earlier report."""
    total = {}
    for ranking in rankings:
        for rank, i in enumerate(ranking, 1):
            total[i] = total.get(i, 0) + 1 / (k + rank)
    return sorted(total, key=lambda i: (-total[i], i))[:n]


def run():
    reports = json.loads((DATA / "reports.json").read_text(encoding="utf-8"))
    vecs = np.fromfile(DATA / "vectors.bin", np.int8).reshape(len(reports), -1).astype(np.float32)
    embed = embedder()
    keyword = bm25_index([r["text"] for r in reports])
    questions = json.loads((EVAL / "questions.json").read_text(encoding="utf-8"))
    for q in questions:
        scores = vecs @ embed(QUERY_PREFIX + q["q"])
        meaning = [int(i) for i in np.argsort(-scores, kind="stable")[:100]]
        words = keyword(q["q"], 100)
        for m, ranked in zip(METHODS, (meaning[:K], words[:K], fuse(meaning, words))):
            q[m] = [reports[i]["id"] for i in ranked]
    return reports, questions


def score(ranked, relevant, pool_relevant):
    hits = [i in relevant for i in ranked]
    dcg = sum(h / math.log2(n + 2) for n, h in enumerate(hits))
    ideal = sum(1 / math.log2(n + 2) for n in range(min(K, pool_relevant)))
    return {"p10": sum(hits) / K, "ndcg10": dcg / ideal if ideal else 0.0}


def main():
    reports, questions = run()
    if sys.argv[1:] == ["pool"]:
        text = {r["id"]: r["text"] for r in reports}
        out = []
        for q in questions:
            out.append(f'\n## {q["id"]} {q["q"]}\nrelevant if: {q["rule"]}')
            out += [f"{i} | {text[i]}" for i in sorted({i for m in METHODS for i in q[m]})]
        (EVAL / "pool.txt").write_text("\n".join(out), encoding="utf-8")
        return

    judged = json.loads((EVAL / "judgments.json").read_text(encoding="utf-8"))
    rows = []
    for q in questions:
        j = judged[q["id"]]
        unjudged = {i for m in METHODS for i in q[m]} - set(j["judged"])
        assert not unjudged, f'{q["id"]}: unjudged {unjudged}; rerun pool and judge'
        rel = set(j["relevant"])
        rows.append({"id": q["id"], "q": q["q"], "kind": q["kind"], "relevant_in_pool": len(rel),
                     **{m: score(q[m], rel, len(rel)) for m in METHODS}})

    def mean(subset, m, k):
        return round(float(np.mean([r[m][k] for r in subset])), 3)

    summary = {}
    for kind in ("all", "plain wording", "report wording"):
        sub = [r for r in rows if kind in ("all", r["kind"])]
        summary[kind] = {"questions": len(sub),
                         **{m: {k: mean(sub, m, k) for k in ("p10", "ndcg10")} for m in METHODS}}
    for r in rows:
        print(r["id"], "  ".join(f'{m[:3]} {r[m]["p10"]:.1f}' for m in METHODS), r["q"])
    print(json.dumps(summary, indent=2))
    (DATA / "eval.json").write_text(json.dumps({"summary": summary, "questions": rows}), encoding="utf-8")


if __name__ == "__main__":
    # score() self-check: one hit at rank 1 out of one relevant report
    assert score(["a", "b"], {"a"}, 1) == {"p10": 0.1, "ndcg10": 1.0}
    assert stem("fires") == stem("fire") and stem("locomotives") == stem("locomotive")
    assert fuse([1, 2], [2, 3]) == [2, 1, 3]
    main()
