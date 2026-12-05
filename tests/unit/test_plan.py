from factory_tools import plan


def test_check_design_flags_untagged_items_outside_fences() -> None:
    text = "# D\n- R1: a [source: user]\n- bare\n```\n- code\n```\n"
    gaps, reqs = plan.check_design(text, "d.md")
    assert gaps == ["d.md:3: untagged claim: bare"]
    assert reqs == ["R1"]


def test_file_tag_needs_a_path() -> None:
    gaps, _ = plan.check_design("- x [source: file ]\n- y [source: file a/b.py]\n", "d")
    assert len(gaps) == 1 and ":1:" in gaps[0]


def test_check_issues_reports_all_three_gaps() -> None:
    issues = [
        {"number": 1, "body": "Design: R1, R9"},
        {"number": 2, "body": "mentions R2 only"},
        {"number": 3, "body": None},
    ]
    assert plan.check_issues(["R1", "R2"], issues) == [
        "issue #1 cites unknown requirement R9",
        "issue #2 cites no design section",
        "issue #3 cites no design section",
        "uncovered requirement R2",
    ]
