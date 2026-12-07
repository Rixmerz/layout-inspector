"""Issue identity and baseline files, without a browser."""

import json

import pytest

from layout_inspector.baseline import (
    BaselineError,
    issue_key,
    load_baseline,
    new_issues,
    save_baseline,
)


def issue(kind="clipped_right", element="div.a", viewport="375x667", other=None, **details):
    if other is not None:
        details["other"] = other
    return {
        "viewport": viewport,
        "type": kind,
        "severity": "warning",
        "element": element,
        "description": "d",
        "details": details,
    }


def test_identity_ignores_pixel_magnitudes():
    a = issue(overflow_px=40.0, causes_page_scroll=True)
    b = issue(overflow_px=43.5, causes_page_scroll=False)
    assert issue_key(a) == issue_key(b)
    assert issue_key(issue("overlap", other="p", overlap_area_px=900)) == issue_key(
        issue("overlap", other="p", overlap_area_px=12000)
    )


def test_identity_ignores_severity_and_description():
    a, b = issue(), issue()
    b["severity"], b["description"] = "error", "reworded"
    assert issue_key(a) == issue_key(b)


@pytest.mark.parametrize(
    "different",
    [
        issue(viewport="1280x720"),
        issue(kind="clipped_left"),
        issue(element="div.b"),
        issue("occluded_content", other="p"),
    ],
)
def test_identity_changes_with_viewport_type_or_element(different):
    assert issue_key(different) != issue_key(issue())


def test_other_element_is_part_of_the_identity_for_pairs():
    assert issue_key(issue("occluded_content", other="p.a")) != issue_key(
        issue("occluded_content", other="p.b")
    )


def test_overlap_is_the_same_issue_whichever_element_comes_first():
    ab = issue("overlap", element="div.a", other="div.b")
    ba = issue("overlap", element="div.b", other="div.a")
    assert issue_key(ab) == issue_key(ba)


def test_occlusion_is_directional():
    ab = issue("occluded_content", element="div.a", other="div.b")
    ba = issue("occluded_content", element="div.b", other="div.a")
    assert issue_key(ab) != issue_key(ba)


def test_horizontal_scroll_is_identified_by_the_page_not_its_widest_culprit():
    first = issue("horizontal_scroll", element="div.wide", overflow_px=300)
    second = issue("horizontal_scroll", element="div.other-wide", overflow_px=310)
    assert issue_key(first) == issue_key(second)
    assert issue_key(first) != issue_key(issue("horizontal_scroll", viewport="1280x720"))


def test_only_issues_missing_from_the_baseline_are_new():
    known = [issue_key(issue(element="div.a")), issue_key(issue(element="div.b"))]
    current = [issue(element="div.a", overflow_px=99), issue(element="div.c")]
    assert [i["element"] for i in new_issues(current, known)] == ["div.c"]


def test_a_second_occurrence_of_a_known_issue_is_new():
    known = [issue_key(issue())]
    assert len(new_issues([issue(), issue()], known)) == 1


def test_an_empty_baseline_makes_everything_new():
    assert len(new_issues([issue(), issue(element="div.b")], [])) == 2


def test_baseline_round_trips(tmp_path):
    path = str(tmp_path / "b.json")
    conditions = {"viewports": ["375x667"], "zoom": 1.0}
    save_baseline(path, [issue(), issue("overlap", element="a", other="b")], conditions)
    keys, saved = load_baseline(path)
    assert keys == [issue_key(issue()), issue_key(issue("overlap", element="a", other="b"))]
    assert saved == conditions
    assert json.loads((tmp_path / "b.json").read_text())["version"] == 1


@pytest.mark.parametrize(
    ("content", "message"),
    [
        ("not json", "not valid JSON"),
        ("[]", "not a version 1"),
        ('{"version": 2, "issues": []}', "not a version 1"),
        ('{"version": 1, "issues": "x"}', "malformed"),
        ('{"version": 1, "issues": [{"nokey": 1}]}', "malformed"),
    ],
)
def test_unusable_baselines_are_rejected(tmp_path, content, message):
    path = tmp_path / "b.json"
    path.write_text(content)
    with pytest.raises(BaselineError, match=message):
        load_baseline(str(path))


def test_missing_baseline_file_is_an_error(tmp_path):
    with pytest.raises(BaselineError, match="Cannot read"):
        load_baseline(str(tmp_path / "nope.json"))


def test_unwritable_baseline_path_is_an_error(tmp_path):
    with pytest.raises(BaselineError, match="Cannot write"):
        save_baseline(str(tmp_path / "no" / "dir" / "b.json"), [], {})
