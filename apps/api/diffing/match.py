from collections import defaultdict, deque

from rapidfuzz import fuzz

from diffing.similarity import normalize

DEFAULT_THRESHOLD = 0.60


def _lis(items):
    """Longest chain of (new_idx, old_idx) pairs where old_idx keeps increasing."""
    n = len(items)
    if n == 0:
        return []
    best, prev = [1] * n, [-1] * n
    for a in range(n):
        for b in range(a):
            if items[b][1] < items[a][1] and best[b] + 1 > best[a]:
                best[a], prev[a] = best[b] + 1, b
    k = max(range(n), key=best.__getitem__)
    chain = []
    while k != -1:
        chain.append(items[k])
        k = prev[k]
    return chain[::-1]


def match_paragraphs(old, new, threshold=DEFAULT_THRESHOLD):
    """Match two lists of paragraph texts.

    Returns dicts: {change_type, old_idx, new_idx, similarity}
    change_type is unchanged / modified / added / removed.
    """
    old_n = [normalize(t) for t in old]
    new_n = [normalize(t) for t in new]

    # Pass 1: exact matches. Duplicates are paired in order of appearance.
    queues = defaultdict(deque)
    for i, t in enumerate(old_n):
        queues[t].append(i)
    exact = {}                                   # new_idx -> old_idx
    for j, t in enumerate(new_n):
        if queues[t]:
            exact[j] = queues[t].popleft()

    results = [{"change_type": "unchanged", "old_idx": i, "new_idx": j, "similarity": 1.0}
               for j, i in exact.items()]
    matched_new, matched_old = set(exact), set(exact.values())

    # Pass 2: anchors = exact matches that keep document order.
    # A paragraph that moved far away is still "unchanged", but is not an anchor.
    anchors = _lis(sorted(exact.items()))
    bounds = [(-1, -1)] + anchors + [(len(new_n), len(old_n))]

    # Pass 3: similarity matching, only between leftovers inside the same gap.
    for (j1, i1), (j2, i2) in zip(bounds, bounds[1:]):
        new_left = [j for j in range(j1 + 1, j2) if j not in matched_new]
        old_left = [i for i in range(i1 + 1, i2) if i not in matched_old]
        cands = []
        for j in new_left:
            for i in old_left:
                s = fuzz.ratio(new_n[j], old_n[i]) / 100
                if s >= threshold:
                    cands.append((s, j, i))
        cands.sort(key=lambda c: (-c[0], abs(c[1] - c[2])))    # best score first
        for s, j, i in cands:
            if j in matched_new or i in matched_old:
                continue                                         # one-to-one
            matched_new.add(j)
            matched_old.add(i)
            results.append({"change_type": "modified", "old_idx": i,
                            "new_idx": j, "similarity": round(s, 4)})

    # Whatever is left has no counterpart.
    for j in range(len(new_n)):
        if j not in matched_new:
            results.append({"change_type": "added", "old_idx": None,
                            "new_idx": j, "similarity": None})
    for i in range(len(old_n)):
        if i not in matched_old:
            results.append({"change_type": "removed", "old_idx": i,
                            "new_idx": None, "similarity": None})

    results.sort(key=lambda r: (r["new_idx"] is None,
                                r["new_idx"] if r["new_idx"] is not None else r["old_idx"]))
    return results


def check_invariants(results, n_old, n_new):
    """Every paragraph must be accounted for exactly once."""
    olds = [r["old_idx"] for r in results if r["old_idx"] is not None]
    news = [r["new_idx"] for r in results if r["new_idx"] is not None]
    assert sorted(olds) == list(range(n_old)), "an old paragraph is missing or duplicated"
    assert sorted(news) == list(range(n_new)), "a new paragraph is missing or duplicated"