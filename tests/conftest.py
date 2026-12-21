"""Fixtures: a Kochbuch and a Chefkoch of invented recipes, no network."""
from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.chefkoch.api import ChefkochAuthError, ChefkochClient, ChefkochError
from custom_components.chefkoch.const import CONF_TOKEN, DOMAIN

TITLES = ["Zwiebelkuchen", "Äpfel im Schlafrock", "Apfelkuchen", "3-Minuten-Eis", "Kartoffelsuppe", "Bratkartoffeln"]


def listed(number: int, title: str) -> dict[str, Any]:
    """A recipe as the lists of the API have it."""
    return {
        "id": str(number),
        "title": title,
        "preparationTime": 30,
        "rating": {"rating": 4.25, "numVotes": 3},
        "hasImage": True,
        "previewImageId": str(number * 10),
        "previewImageUrlTemplate": f"https://img.example/rezepte/{number}/bilder/{number * 10}/<format>/x.jpg",
        "siteUrl": f"https://www.example/rezepte/{number}/x.html",
    }


def details(number: int, instructions: str) -> dict[str, Any]:
    return {
        **listed(number, "Testsuppe"),
        "servings": 4,
        "ingredientGroups": [
            {
                "header": "Suppe",
                "ingredients": [
                    {"amount": 500, "unit": "g", "name": "Kartoffel(n)"},
                    {"amount": 1.5, "unit": "Liter", "name": "Brühe", "usageInfo": ", heiß"},
                    {"amount": 0, "unit": "", "name": "Salz"},
                ],
            }
        ],
        "instructions": instructions,
    }


class FakeChefkoch:
    """Answers the client's requests from invented recipes."""

    def __init__(self) -> None:
        self.saved = [listed(i, title) for i, title in enumerate(TITLES, 1)]
        self.online = [listed(5, "Kartoffelsuppe")] + [listed(i, f"Suppe {i}") for i in range(100, 170)]
        self.instructions = "Kartoffeln schälen.\r\n\r\nAlles 20 bis 25 Minuten kochen."
        self.fail = False
        self.signed_out = False
        self.keeps = True
        self.requests: list[tuple[str, dict[str, Any] | None]] = []

    async def get(self, path: str, params: dict[str, Any] | None = None, auth: bool = False) -> Any:
        self.requests.append((path, params))
        if path.endswith("/check"):
            wanted = params["recipeIds"]
            return {"results": [{"id": wanted, "containing": any(r["id"] == wanted for r in self.saved)}]}
        if path.startswith("/cookbooks/"):
            return self._part([{"recipe": r, "note": None} for r in self.saved], params)
        if self.fail:
            raise ChefkochError("Chefkoch nicht erreichbar")
        if path == "/recipes":
            return self._part([{"recipe": r} for r in self.online], params)
        return details(int(path.rsplit("/", 1)[1]), self.instructions)

    async def post(self, path: str, body: dict[str, Any]) -> Any:
        self.requests.append((path, body))
        if self.signed_out:
            raise ChefkochAuthError("HTTP 401")
        if self.fail:
            raise ChefkochError("Chefkoch nicht erreichbar")
        if self.keeps:
            self.saved += [listed(int(i), f"Suppe {i}") for i in body["recipeIds"]]
        return {}

    @staticmethod
    def _part(results: list[dict[str, Any]], params: dict[str, Any]) -> dict[str, Any]:
        part = results[params["offset"] : params["offset"] + params["limit"]]
        # Behind the end the real API answers without a count.
        return {"count": len(results), "results": part} if part else {"results": []}


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/ in every test."""


@pytest.fixture
def chefkoch():
    fake = FakeChefkoch()
    with (
        patch.object(ChefkochClient, "_get", lambda self, *a, **k: fake.get(*a, **k)),
        patch.object(ChefkochClient, "_post", lambda self, *a, **k: fake.post(*a, **k)),
    ):
        yield fake


@pytest.fixture
async def entry(hass, chefkoch) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title="Chefkoch", unique_id="user", data={CONF_TOKEN: "user-token"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
