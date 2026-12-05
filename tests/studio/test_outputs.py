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
