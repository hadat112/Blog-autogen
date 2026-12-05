from studio_worker.retrieval import rank_entries


def test_rank_filters_duplicates_and_uses_cosine():
    entries = [
        {"id": "a", "group": "habit", "vector": [1, 0]},
        {"id": "b", "group": "habit", "vector": [.9, .1]},
        {"id": "c", "group": "clue", "vector": [0, 1]},
    ]
    assert [x["id"] for x in rank_entries([1, 0], entries, 3)] == ["a", "c"]


def test_invalid_dimensions_fail_before_ranking():
    import pytest
    with pytest.raises(ValueError, match="dimensions"):
        rank_entries([1, 0, 0], [{"id": "a", "vector": [1, 0]}])


def test_zero_vector_is_rejected():
    import pytest
    with pytest.raises(ValueError, match="Invalid"):
        rank_entries([0, 0], [{"id": "a", "vector": [1, 0]}])
