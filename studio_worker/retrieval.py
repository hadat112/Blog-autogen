"""Exact cosine search for immutable small-corpus index versions."""
import numpy as np


def rank_entries(query, entries, limit=3):
    if not entries:
        return []
    matrix = np.asarray([entry["vector"] for entry in entries], dtype=np.float32)
    query = np.asarray(query, dtype=np.float32)
    if matrix.ndim != 2 or query.shape != (matrix.shape[1],):
        raise ValueError("Embedding model dimensions differ from index")
    norms = np.linalg.norm(matrix, axis=1) * np.linalg.norm(query)
    if not np.isfinite(matrix).all() or not np.isfinite(query).all() or np.any(norms == 0):
        raise ValueError("Invalid embedding")
    scores = matrix @ query / norms
    selected, seen = [], set()
    for position in np.argsort(-scores, kind="stable"):
        entry = entries[position]
        group = entry.get("group", entry["id"])
        if group in seen:
            continue
        seen.add(group)
        selected.append({**entry, "score": float(scores[position])})
        if len(selected) == limit:
            break
    return selected
