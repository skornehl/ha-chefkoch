"""The recipe on the stove: its steps and what a screen gets of them."""
from __future__ import annotations

import json

import pytest
from pytest_homeassistant_custom_component.common import async_mock_service

from homeassistant.exceptions import ServiceValidationError

from custom_components.chefkoch.api import MAX_STEP, split_step
from custom_components.chefkoch.const import DOMAIN

STEP = "sensor.chefkoch_cooking_step"
SENTENCE = "Die Zwiebeln in feine Würfel schneiden und in etwas Butter glasig dünsten."


async def load(hass) -> None:
    await hass.services.async_call(DOMAIN, "load_recipe", {"recipe_id": "100"}, blocking=True)


async def press(hass, key: str) -> None:
    await hass.services.async_call("button", "press", {"entity_id": f"button.chefkoch_{key}"}, blocking=True)


def test_a_short_step_stays_whole() -> None:
    assert split_step(SENTENCE) == [SENTENCE]


@pytest.mark.parametrize("sentences", [7, 10, 14, 25])
def test_a_long_step_is_split_into_whole_sentences(sentences: int) -> None:
    text = " ".join([SENTENCE] * sentences)
    parts = split_step(text)
    assert " ".join(parts) == text
    assert all(len(p) <= MAX_STEP and p.endswith(".") for p in parts)
    # No leftover of a sentence or two at the end.
    assert min(map(len, parts)) > max(map(len, parts)) / 3


def test_an_abbreviation_ends_no_sentence() -> None:
    text = " ".join([SENTENCE] * 6) + " Dann z. B. Butter und ca. 200 g Mehl zugeben und nach 20 Min. Ruhezeit backen."
    assert split_step(text)[-1].endswith("Dann z. B. Butter und ca. 200 g Mehl zugeben und nach 20 Min. Ruhezeit backen.")


def test_one_endless_sentence_stays_whole() -> None:
    assert split_step("und rühren " * 80) == ["und rühren " * 80]


async def test_the_step_comes_in_pieces(hass, entry, chefkoch) -> None:
    chefkoch.instructions = "Kartoffeln schälen.\n\n" + " ".join([SENTENCE] * 6) + " Mit 1½ l Brühe 20 Minuten kochen."
    await load(hass)
    state = hass.states.get(STEP)
    assert state.attributes["schritt"] == 0
    assert state.attributes["text_stuecke"] == []
    assert state.attributes["portionen"] == 4
    assert "".join(state.attributes["rezept_stuecke"]) == "Testsuppe"

    await press(hass, "next")
    await press(hass, "next")
    attributes = hass.states.get(STEP).attributes
    assert "".join(attributes["text_stuecke"]) == attributes["text"].replace("1½", "1 1/2")
    assert all(len(p.encode()) <= 48 for p in attributes["text_stuecke"])
    assert len(json.dumps(attributes["text_stuecke"], ensure_ascii=False).encode()) < 2000
    assert attributes["timer_minuten"] == 20
    assert attributes["letzter_schritt"] is True


async def test_nothing_on_the_stove(hass, entry) -> None:
    await load(hass)
    await press(hass, "stop_cooking")
    assert "text_stuecke" not in hass.states.get(STEP).attributes


async def ask(hass, service: str, **data):
    return await hass.services.async_call(DOMAIN, service, data, blocking=True, return_response=True)


async def test_ingredients_come_in_pages(hass, entry) -> None:
    await load(hass)
    assert await ask(hass, "ingredients") == {
        "id": "100",
        "servings": 4,
        "page": 1,
        "pages": 1,
        "items": [
            {"i": 0, "header": True, "text": ["Suppe"]},
            {"i": 1, "header": False, "text": ["500 g Kartoffel(n)"]},
            {"i": 2, "header": False, "text": ["1,5 Liter Brühe, heiß"]},
            {"i": 3, "header": False, "text": ["Salz"]},
        ],
    }
    last = await ask(hass, "ingredients", page=9, per_page=3)
    assert (last["page"], last["pages"], [i["i"] for i in last["items"]]) == (2, 2, [3])


async def test_a_full_page_of_ingredients_fits_a_screen_message(hass, entry) -> None:
    await load(hass)
    entry.runtime_data.session.recipe.ingredients = ["1000 g " + "ü" * 80] * 24
    page = await ask(hass, "ingredients", per_page=18)
    assert len(json.dumps(page, ensure_ascii=False, separators=(",", ":")).encode()) < 3200


@pytest.mark.parametrize(
    ("chosen", "expected"),
    [
        ({}, ["500 g Kartoffel(n)", "1,5 Liter Brühe, heiß", "Salz"]),
        ({"items": [3, 1]}, ["500 g Kartoffel(n)", "Salz"]),
        ({"items": []}, []),
        ({"items": [0, 99]}, []),
    ],
)
async def test_ingredients_go_on_the_list(hass, entry, chosen, expected) -> None:
    calls = async_mock_service(hass, "todo", "add_item")
    await load(hass)
    assert await ask(hass, "add_ingredients_to_list", entity_id="todo.test", **chosen) == {"added": len(expected)}
    assert [c.data["item"] for c in calls] == expected


async def test_without_a_recipe_there_are_no_ingredients(hass, entry) -> None:
    for service, data in (("ingredients", {}), ("add_ingredients_to_list", {"entity_id": "todo.test"})):
        with pytest.raises(ServiceValidationError):
            await ask(hass, service, **data)
