import pytest
from studio_worker.outputs import validate_outline, validate_draft, validate_qa


def test_outline_requires_three_hooks_and_valid_selection():
    with pytest.raises(ValueError):
        validate_outline({"outline": "plot", "hooks": ["one"], "selected_hook": 3})
    result = validate_outline({"outline": "plot", "hooks": ["a", "b", "c"], "selected_hook": 1})
    assert result["selected_hook"] == 1


def test_empty_story_and_excess_qa_issues_rejected():
    with pytest.raises(ValueError):
        validate_draft({"title": "t", "story": "", "caption": ""})
    with pytest.raises(ValueError):
        validate_qa({"status": "issues", "issues": [{}] * 4, "rebuild": False})


def test_technique_rejects_unhashable_group_and_unknown_source():
    from studio_worker.outputs import validate_technique
    good = {"id": "one", "group": "habit", "technique": "Routine changes",
            "question": "Why now?", "payoff": "Reveal motive", "source_ids": ["a"]}
    with pytest.raises(ValueError):
        validate_technique(dict(good, group={}), {"a"})
    with pytest.raises(ValueError):
        validate_technique(dict(good, source_ids=["unknown"]), {"a"})
    assert validate_technique(good, {"a"}) == good


def test_composed_story_starts_with_selected_hook_even_when_writer_omits_it():
    from studio_worker.outputs import compose_draft
    outline = {"hooks": ["First", "A strange chair appeared.", "Third"], "selected_hook": 1}
    draft = compose_draft(outline, {"title": "Chair", "continuation": "The villagers gathered."})
    assert draft["story"] == "A strange chair appeared.\n\nThe villagers gathered."
    assert draft["caption"] == outline["hooks"][1]


def test_opening_qa_rejects_contradictions_and_out_of_scope_issues():
    from studio_worker.outputs import validate_opening_qa
    issue = {"field": "title", "code": "generic", "quote": "Title", "reason": "Vague", "fix": "Be specific"}
    assert validate_opening_qa({"status": "issues", "issues": [issue]})["issues"] == [issue]
    for bad in [None, [], {"status": "issues", "issues": []}, {"status": "pass", "issues": [issue]},
                {"status": "issues", "issues": [{**issue, "field": "body"}]},
                {"status": "issues", "issues": ["bad"]},
                {"status": "issues", "issues": [{**issue, "fix": ""}]}]:
        with pytest.raises(ValueError):
            validate_opening_qa(bad)


def test_opening_repair_preserves_body_and_supports_legacy_caption():
    from studio_worker.outputs import apply_opening_repair, opening_view
    draft = {"title": "Old", "story": "Old hook.\n\nRest is exact.\n ", "caption": "stale"}
    assert opening_view(draft) == {"title": "Old", "hook": "Old hook."}
    result = apply_opening_repair(draft, {"title": "New", "hook": "New hook."})
    assert result["story"] == "New hook.\n\nRest is exact.\n "
    assert result["caption"] == "New hook."
    assert draft["title"] == "Old"
    for bad in [{"title": "T", "hook": ""}, {"title": "", "hook": "H"}, {"title": "T"}, None]:
        with pytest.raises(ValueError):
            apply_opening_repair(draft, bad)
