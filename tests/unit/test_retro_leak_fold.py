import unicodedata

import pytest

from factory_tools import retro_report as rr

LEAK = "names the client"
UNCHECKED = (
    "Private title: the public text has letters that cannot be checked against the client name"
)


def check(client: str, **fields: str) -> object:
    c = {"title": "Private title", "public_title": "Guard", "public_body": "Body", **fields}
    return rr._public_text(c, client)


@pytest.mark.parametrize(
    ("client", "fields"),
    [
        ("Bjorn/shop", {"public_title": "Bjǿrn guard"}),
        ("Bjorn/shop", {"verify_by": "bjǿrn.x <= 0"}),
        ("Caesar/shop", {"public_body": "the Cǽsar export"}),
        ("Caesar/shop", {"public_body": "the CǼSAR export"}),
        ("Acme/client-app", {"public_body": "cl𝚤ent-app"}),
        ("Acme/client-app", {"public_body": "Aȼme guard"}),
        ("Acme/client-app", {"public_body": "Acmɇ guard"}),
        ("Kasa/shop", {"public_body": "Ƙasa guard"}),
        ("Dabo/shop", {"public_body": "Ɗaɓo export"}),
        ("Ati/shop", {"public_body": "Áŧi guard"}),
        ("Tromso/shop", {"public_body": "Ŧromsø guard"}),
        ("Zorro/shop", {"public_body": "Ƶorro guard"}),
        ("Saga/shop", {"public_body": "Saǥa guard"}),
        ("Kiwi/shop", {"public_body": "Kɨwi guard"}),
        ("Acme/client-app", {"public_body": "ᴀᴄᴍᴇ guard"}),
    ],
)
def test_round_four_leaks_are_refused(client: str, fields: dict[str, str]) -> None:
    got = check(client, **fields)
    assert isinstance(got, str) and LEAK in got


def test_canonically_equal_forms_fold_the_same() -> None:
    word = "Bjǿrn Cǽsar Ƙasa ǣ"
    folds = {rr._fold(unicodedata.normalize(f, word)) for f in ("NFC", "NFD", "NFKC", "NFKD")}
    assert folds == {"bjorncaesarkasaae"}


@pytest.mark.parametrize("text", ["Аcme guard", "the Ελληνικά word", "שלום", "日本語"])
def test_letters_that_cannot_be_checked_are_refused(text: str) -> None:
    assert check("Acme/client-app", public_body=text) == UNCHECKED


@pytest.mark.parametrize("text", ["Café guard", "Naïve résumé check", "plain ascii text"])
def test_ordinary_text_passes(text: str) -> None:
    assert check("Acme/client-app", public_body=text) == ("Guard", text)


def test_no_latin_letter_folds_to_nothing_silently() -> None:
    silent = [
        hex(cp)
        for cp in range(0x80, 0x30000)
        if unicodedata.category(chr(cp))[0] == "L"
        and unicodedata.name(chr(cp), "").startswith("LATIN")
        and not rr._fold(chr(cp))
        and not rr._unfoldable(chr(cp))
    ]
    assert silent == []
