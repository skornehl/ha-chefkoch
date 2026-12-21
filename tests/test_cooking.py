"""The recipe on the stove: its steps and what a screen gets of them."""
from __future__ import annotations

import json

import pytest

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
