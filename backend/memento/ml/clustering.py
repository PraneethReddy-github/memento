"""Incremental, constrained grouping of face embeddings. Tuned for precision: doubtful faces stay apart."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator

import numpy as np

_BLOCK = 2048
_NEIGHBOURS = 48
#: Faces below this quality can join a person but never start one or connect two groups.
SEED_QUALITY = 0.4


def unit(x: np.ndarray) -> np.ndarray:
    return x / (np.linalg.norm(x, axis=-1, keepdims=True) + 1e-9)


def _edges(vectors: np.ndarray, threshold: float) -> Iterator[tuple[float, int, int]]:
    """Pairs above ``threshold``, limited to the strongest neighbours of every face to bound memory."""
    n = len(vectors)
    for start in range(0, n, _BLOCK):
        sims = vectors[start : start + _BLOCK] @ vectors.T
        for row, values in enumerate(sims):
            i = start + row
            candidates = np.flatnonzero(values >= threshold)
            candidates = candidates[candidates != i]
            if candidates.size > _NEIGHBOURS:
                best = np.argpartition(values[candidates], -_NEIGHBOURS)[-_NEIGHBOURS:]
                candidates = candidates[best]
            for j in candidates:
                if i < j or values[j] < 0:
                    yield float(values[j]), i, int(j)
                elif i > j:
                    yield float(values[j]), int(j), i


def group(
    vectors: np.ndarray,
    photos: list[str | None],
    quality: np.ndarray,
    threshold: float,
    tracks: list[str | None] | None = None,
) -> np.ndarray:
    """Label faces by person; ``-1`` marks faces that are too poor to start a group.

    Average linkage prevents chains of look-alikes from merging two people. ``photos`` carries the photo of
    each face (None for video frames): two faces in one photo are never the same person. Faces with the same
    ``tracks`` value come from one continuous video sighting and always stay together.
    """
    n = len(vectors)
    if n == 0:
        return np.empty(0, np.int64)
    parent = np.arange(n)
    sums = vectors.astype(np.float64).copy()
    counts = np.ones(n)
    members: dict[int, set[str]] = {i: {p} if (p := photos[i]) else set() for i in range(n)}

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = int(parent[i])
        return i

    def union(a: int, b: int) -> None:
        if len(members[a]) < len(members[b]):
            a, b = b, a
        parent[b] = a
        sums[a] += sums[b]
        counts[a] += counts[b]
        members[a] |= members.pop(b)

    if tracks:
        first: dict[str, int] = {}
        for i, track in enumerate(tracks):
            if track is None:
                continue
            if track in first:
                a, b = find(first[track]), find(i)
                if a != b:
                    union(a, b)
            else:
                first[track] = i

    seeds = quality >= SEED_QUALITY
    pairs = sorted(set(_edges(vectors, threshold)), reverse=True)
    for _, i, j in pairs:
        if not (seeds[i] and seeds[j]):
            continue
        a, b = find(i), find(j)
        if a == b:
            continue
        average = float(sums[a] @ sums[b]) / (counts[a] * counts[b])
        # Groups may be a little looser than pairs because poses differ, but not by much.
        if average >= threshold - 0.06 and members[a].isdisjoint(members[b]):
            union(a, b)

    # Weak faces attach to the group that is clearly closest, or stay unassigned.
    roots = np.array([find(i) for i in range(n)])
    strong = {int(r) for r in roots[seeds]}
    if strong:
        index = sorted(strong)
        centres = unit(np.stack([sums[r] for r in index]))
        # A weak group is one face, or the faces of one video sighting.
        for weak in sorted({int(r) for r in roots} - strong):
            sims = centres @ unit(sums[weak])
            order = np.argsort(sims)[::-1]
            best = float(sims[order[0]])
            second = float(sims[order[1]]) if len(order) > 1 else -1.0
            target = index[int(order[0])]
            fits = best >= threshold + 0.05 and best - second >= 0.08
            if fits and members[target].isdisjoint(members[weak]):
                roots[roots == weak] = target
                members[target] |= members[weak]
            else:
                roots[roots == weak] = -1
    else:
        roots[~seeds] = -1
    labels = np.full(n, -1, np.int64)
    mapping: dict[int, int] = {}
    for i, root in enumerate(roots):
        if root >= 0:
            labels[i] = mapping.setdefault(int(root), len(mapping))
    return labels


def assign(
    vectors: np.ndarray,
    photos: list[str | None],
    known: np.ndarray,
    owner: np.ndarray,
    blocked: list[set[int]],
    threshold: float,
) -> list[tuple[int, float]]:
    """Match new faces to existing people.

    ``known`` holds embeddings sorted by ``owner`` (0..k-1). ``blocked[i]`` lists people face ``i`` must not
    join: the host said so, or that person already appears in the same photo. Returns ``(owner, similarity)``
    per face with ``-1`` when nobody is clearly the best match.
    """
    out: list[tuple[int, float]] = [(-1, 0.0)] * len(vectors)
    if not len(known) or not len(vectors):
        return out
    starts = np.flatnonzero(np.r_[True, owner[1:] != owner[:-1]])
    people = owner[starts]
    sizes = np.diff(np.r_[starts, len(owner)])
    centres = unit(np.add.reduceat(known, starts, 0))
    taken: dict[str, set[int]] = defaultdict(set)
    proposals: list[tuple[float, int, int, float]] = []
    for start in range(0, len(vectors), _BLOCK):
        block = vectors[start : start + _BLOCK]
        sims = block @ known.T
        highest = np.maximum.reduceat(sims, starts, 1)
        mean = np.add.reduceat(sims, starts, 1) / sizes
        score = (highest + mean) / 2
        allowed = (highest >= threshold) & (mean >= threshold - 0.14)
        for row in range(len(block)):
            i = start + row
            values = np.where(allowed[row], score[row], -1.0)
            for person in blocked[i]:
                values[people == person] = -1.0
            order = np.argsort(values)[::-1]
            if values[order[0]] < 0:
                continue
            others = np.where(people == people[order[0]], -1.0, score[row])
            if float(values[order[0]] - others.max()) < 0.05:
                continue  # two people look about equally likely
            centre = float(centres[order[0]] @ block[row])
            proposals.append((float(values[order[0]]), i, int(people[order[0]]), centre))
    for _, i, person, similarity in sorted(proposals, reverse=True):
        photo = photos[i]
        if photo is not None:
            if person in taken[photo]:
                continue
            taken[photo].add(person)
        out[i] = (person, similarity)
    return out


def person_score(references: np.ndarray, members: np.ndarray) -> float:
    """Similarity of a participant's reference photos to one group: mean of the five best members."""
    best = (references @ members.T).max(0)
    return float(np.sort(best)[-5:].mean())
