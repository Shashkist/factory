import pytest

from factory_tools.pipeline.merge_gate import claimed_numbers, closes_numbers, part_of_numbers

REPO = "Shashkist/factory"


@pytest.mark.parametrize(
    "body, expected",
    [
        ("Part of #5", {5}),
        ("  PART   OF #5  ", {5}),
        ("   Part of #5", {5}),
        ("    Part of #5", set()),
        ("\tPart of #5", set()),
        ("what\n\nPart of #5\nmore", {5}),
        ("Part of #5\r\nmore", {5}),
        ("", set()),
        ("This is Part of #5 here", set()),
        ("Part of #5 and #6", set()),
        ("Part of #5 `x`", set()),
        ("`Part of #5`", set()),
        ("``Part of #5``", set()),
        ("Part `x` of #5", set()),
        ("> Part of #5", set()),
        ("- Part of #5", set()),
        ("1. Part of #5", set()),
        ("Part\nof #5", set()),
        ("Part of\n#5", set()),
        ("Part of #5", set()),
        ("```\nPart of #5\n```", set()),
        ("```md\nPart of #5\n```", set()),
        ("```\nPart of #5\n```md\nPart of #6\n```\nPart of #7", {7}),
        ("````\n```\nPart of #5\n```\n````\nPart of #6", {6}),
        ("```\ncode\n````\nPart of #5", {5}),
        ("```\ncode\n```  \nPart of #5", {5}),
        ("~~~\nPart of #5\n~~~\nPart of #6", {6}),
        ("~~~\n```\nPart of #5\n```\n~~~\nPart of #6", {6}),
        ("```\n~~~\nPart of #5\n~~~\n```\nPart of #6", {6}),
        ("```\nPart of #5\n", set()),
        ("~~~\ncode\n\nPart of #5\n", set()),
        ("<!-- Part of #5 -->", set()),
        ("<!--\nPart of #5\n-->\nPart of #6", {6}),
        ("<!-- a -->\nPart of #5", {5}),
        ("Part of owner/other#5", set()),
        ("Part of Shashkist/factory#5", set()),
    ],
)
def test_part_of_numbers(body, expected):
    assert part_of_numbers(body) == expected


@pytest.mark.parametrize(
    "body, expected",
    [
        ("Part of Shashkist/factory#5", {5}),
        ("part of shashkist/Factory#5", {5}),
        ("Part of #5", {5}),
        ("Part of Shashkist/other#5", set()),
        ("Part of Shashkist/factory#5 x", set()),
    ],
)
def test_same_repository_form(body, expected):
    assert part_of_numbers(body, REPO) == expected


def test_closes_is_read_anywhere_and_part_of_is_not_a_close():
    body = "```\nCloses #5\n```\nPart of #7"
    assert closes_numbers(body) == {5}
    assert claimed_numbers(body) == {5, 7}
