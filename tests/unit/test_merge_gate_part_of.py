import pytest

from factory_tools.pipeline.merge_gate import claimed_numbers


@pytest.mark.parametrize(
    "body, expected",
    [
        ("Part of #5", {5}),
        ("  PART   OF #5  ", {5}),
        ("what\n\nPart of #5\nmore", {5}),
        ("Closes #5\nPart of #7", {5, 7}),
        ("Closes #5", {5}),
        ("", set()),
        ("This is Part of #5 here", set()),
        ("Part of #5 and #6", set()),
        ("`Part of #5`", set()),
        ("```\nPart of #5\n```", set()),
        ("```md\nPart of #5\n```", set()),
        ("~~~\nPart of #5\n~~~\nPart of #6", {6}),
        ("```\nPart of #5\n", set()),
        ("Part of owner/other#5", set()),
        ("Part of Shashkist/factory#5", set()),
    ],
)
def test_claimed_numbers(body, expected):
    assert claimed_numbers(body) == expected
