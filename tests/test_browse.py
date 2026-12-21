"""chefkoch.browse: pages of the Kochbuch and of a search."""
from __future__ import annotations

import json

import pytest
import voluptuous as vol

from homeassistant.exceptions import HomeAssistantError

from custom_components.chefkoch.api import ChefkochClient
from custom_components.chefkoch.browse import Browser, letter_of, pieces, screen_text
from custom_components.chefkoch.const import DOMAIN

from .conftest import listed


async def browse(hass, **data):
    return await hass.services.async_call(DOMAIN, "browse", data, blocking=True, return_response=True)


def titles(page) -> list[str]:
    return ["".join(item["title"]) for item in page["items"]]


@pytest.mark.parametrize(
    ("title", "letter"),
    [("Äpfel", "A"), ("öl", "O"), ("„Zupfbrot“", "Z"), ("3-Minuten-Eis", "#"), ("Щи", "#"), ("", "#"), ("ß", "S")],
)
def test_letter(title: str, letter: str) -> None:
    assert letter_of(title) == letter


def test_pieces_join_to_the_text_and_keep_characters_whole() -> None:
    text = "Müsliriegel mit Nüssen, Äpfeln und Möhren für die große Käseküche"
    parts = pieces(text)
    assert "".join(parts) == text
    assert all(len(p.encode()) <= 48 for p in parts)
    assert pieces("") == []


def test_screen_text_writes_fractions_out() -> None:
    assert screen_text("1½ kg  Mehl, ¼\u00a0l Milch") == "1 1/2 kg Mehl, 1/4 l Milch"


async def test_every_recipe_is_on_a_page_from_a_to_z(hass, entry) -> None:
    first = await browse(hass, per_page=4)
    second = await browse(hass, per_page=4, page=2)
    assert titles(first) + titles(second) == [
        "Äpfel im Schlafrock", "Apfelkuchen", "Bratkartoffeln", "Kartoffelsuppe", "Zwiebelkuchen", "3-Minuten-Eis",
    ]
    assert (first["page"], first["pages"], first["total"]) == (1, 2, 6)
    assert first["letters"] == "ABKZ#"
    assert first["items"][0] == {
        "id": "2", "title": ["Äpfel im Schlafrock"], "letter": "A", "image": "20", "minutes": 30, "rating": 4.2, "own": True,
    }


async def test_a_page_behind_the_end_is_the_last_one(hass, entry) -> None:
    assert (await browse(hass, per_page=4, page=99))["page"] == 2


@pytest.mark.parametrize(("letter", "page"), [("a", 1), ("K", 2), ("C", 2), ("Z", 3), ("#", 3)])
async def test_a_letter_opens_its_page(hass, entry, letter: str, page: int) -> None:
    assert (await browse(hass, per_page=2, letter=letter))["page"] == page


async def test_an_unknown_letter_is_refused(hass, entry) -> None:
    with pytest.raises(vol.Invalid):
        await browse(hass, letter="AB")


def test_an_empty_kochbuch() -> None:
    page = Browser(ChefkochClient(None)).cookbook([], 1, 8, "K")
    assert page == {"page": 1, "pages": 1, "total": 0, "items": [], "letters": ""}


async def test_search_shows_own_recipes_first_and_none_twice(hass, entry) -> None:
    page = await browse(hass, query="SUPPE", per_page=8)
    assert titles(page)[:2] == ["Kartoffelsuppe", "Suppe 100"]
    assert [i["own"] for i in page["items"][:2]] == [True, False]
    ids = []
    for number in range(1, page["pages"] + 1):
        shown = await browse(hass, query="suppe", per_page=8, page=number)
        ids += [i["id"] for i in shown["items"]]
    assert len(ids) == len(set(ids)) == 71 == shown["total"]


async def test_search_asks_chefkoch_once_for_the_pages_of_one_part(hass, entry, chefkoch) -> None:
    chefkoch.requests.clear()
    for number in (1, 2, 3):
        await browse(hass, query="suppe", page=number)
    assert len(chefkoch.requests) == 1


async def test_a_short_word_searches_only_the_kochbuch(hass, entry, chefkoch) -> None:
    chefkoch.requests.clear()
    assert titles(await browse(hass, query="ap")) == ["Äpfel im Schlafrock", "Apfelkuchen"]
    assert not chefkoch.requests


async def test_search_ends_at_two_hundred(hass, entry, chefkoch) -> None:
    chefkoch.online = [listed(i, f"Suppe {i}") for i in range(1000, 1500)]
    page = await browse(hass, query="suppe", page=999, per_page=10)
    assert page["total"] == 201
    assert len(page["items"]) == 1


async def test_search_without_chefkoch_keeps_the_own_recipes(hass, entry, chefkoch) -> None:
    chefkoch.fail = True
    page = await browse(hass, query="kuchen")
    assert page["offline"] is True
    assert titles(page) == ["Apfelkuchen", "Zwiebelkuchen"]
    with pytest.raises(HomeAssistantError):
        await browse(hass, query="gibtesnicht")


async def test_a_full_page_fits_a_screen_message(hass, entry, chefkoch) -> None:
    chefkoch.online = [listed(4000000000000000 + i, "Ü" * 120) for i in range(20)]
    page = await browse(hass, query="ueberlang", per_page=8)
    assert len(page["items"]) == 8
    assert len(json.dumps(page, ensure_ascii=False, separators=(",", ":")).encode()) < 3200
