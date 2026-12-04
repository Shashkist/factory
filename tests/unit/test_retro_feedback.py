import pytest

from factory_tools import lessons
from factory_tools import retro_report as rr

CLIENT = "Acme/client-app"


def cand(**more: object) -> dict[str, object]:
    return {"title": "Private title", **more}


def test_target_kind_wins_over_repo() -> None:
    assert rr._target(cand(kind="methodology", repo=CLIENT), CLIENT) == rr.FACTORY_REPO
    assert rr._target(cand(kind="code", repo=rr.FACTORY_REPO), CLIENT) == CLIENT
    assert rr._target(cand(repo="x/y"), CLIENT) == "x/y"
    assert rr._target(cand(), CLIENT) == CLIENT


def test_unknown_kind_is_a_problem_naming_the_candidate() -> None:
    raw = [cand(priority="p1", verify_by="a.b <= 1", kind="process")]
    good, bad = rr.parse_candidates(raw)
    assert good == [] and bad == ["Private title: kind is not methodology or code"]


def test_public_text_is_stripped_and_required() -> None:
    assert rr._public_text(cand(public_title=" T ", public_body="B"), CLIENT) == ("T", "B")
    for more in ({}, {"public_title": "T"}, {"public_title": "T", "public_body": "  "}):
        assert "no public_title" in str(rr._public_text(cand(**more), CLIENT))


def test_public_text_that_names_the_client_is_refused() -> None:
    for text in ("saw Acme/client-app#4", "the ACME team", "in CLIENT-APP"):
        got = rr._public_text(cand(public_title="T", public_body=text), CLIENT)
        assert isinstance(got, str) and "names the client" in got


def entry(cause: str, count: int, status: str = "open") -> lessons.Entry:
    return lessons.Entry(1, ["## L1", f"cause: {cause}", f"status: {status}", f"count: {count}"])


def test_promotions_sum_counts_and_skip_retired() -> None:
    a = [entry("x", 1), entry("y", 1), entry("old", 1, "retired")]
    b = [entry("x", 2), entry("old", 1)]
    assert rr.promotions([a, b]) == [("x", 3, 2)]
    assert rr.promotions([[entry("z", 2)]]) == [("z", 2, 1)]
    assert rr.promotions([[entry("z", 1)]]) == []


def test_public_text_leak_check_ignores_punctuation_and_case() -> None:
    got = rr._public_text(cand(public_title="T", public_body="the ClientApp repo"), CLIENT)
    assert isinstance(got, str) and "names the client" in got


def test_leak_check_covers_verify_by() -> None:
    c = cand(public_title="T", public_body="b", verify_by="client_app.crashes <= 0")
    got = rr._public_text(c, CLIENT)
    assert isinstance(got, str) and "names the client" in got


def test_leak_check_folds_nfkc_lookalikes() -> None:
    fullwidth = "ＣlientＡpp"
    got = rr._public_text(cand(public_title="T", public_body=f"see {fullwidth}"), CLIENT)
    assert isinstance(got, str) and "names the client" in got
    zw = rr._public_text(cand(public_title="T", public_body="Client​App"), CLIENT)
    assert isinstance(zw, str) and "names the client" in zw


@pytest.mark.parametrize(
    "field,text",
    [
        ("public_body", "Seen at Acmé last week"),
        ("public_body", "Seen at Acmé"),
        ("public_title", "Àcme guard"),
        ("public_body", "see client-āpp"),
        ("public_body", "see Ａｃｍｅ́"),
        ("verify_by", "acmé_client.crashes <= 0"),
    ],
)
def test_leak_check_folds_accents_and_combining_marks(field: str, text: str) -> None:
    c = cand(public_title="T", public_body="A guard misses one input.", verify_by="x.y <= 0")
    c[field] = text
    got = rr._public_text(c, CLIENT)
    assert isinstance(got, str) and "names the client" in got


@pytest.mark.parametrize(
    "client,text",
    [
        ("Strasse/shop", "at Straße"),
        ("Strasse/shop", "STRAẞE"),
        ("Caesar/shop", "Cæsar"),
        ("Phoenix/shop", "Phœnix"),
        ("Bjorn/bakery", "Bjørn"),
        ("Lodz/shop", "Łódź"),
        ("Acme/client-app", "clıent-app"),
    ],
)
def test_leak_check_transliterates_latin_letters_without_decomposition(
    client: str, text: str
) -> None:
    c = cand(public_title="T", public_body=f"seen at {text}", verify_by="x.y <= 0")
    got = rr._public_text(c, client)
    assert isinstance(got, str) and "names the client" in got


def test_fold_keeps_an_accent_free_unrelated_text_clean() -> None:
    c = cand(public_title="Café guard", public_body="Naïve résumé check", verify_by="x.y <= 0")
    assert rr._public_text(c, CLIENT) == ("Café guard", "Naïve résumé check")


def test_root_is_an_existing_directory(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    assert rr._root(str(tmp_path / "none.yaml")).is_dir()


def test_promote_counts_a_ledger_given_twice_once(tmp_path, capsys) -> None:
    from types import SimpleNamespace

    f = tmp_path / "L.md"
    f.write_text("# Lessons\n\n## L1 · t\ncause: c\nstatus: open\ncount: 1\n", encoding="utf-8")
    rr.run_promote(SimpleNamespace(ledger=[str(f), str(tmp_path / "." / "L.md")]))
    assert "no promotion candidates" in capsys.readouterr().out
