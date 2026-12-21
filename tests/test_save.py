"""Saving a recipe in the Kochbuch, with invented recipes."""
from __future__ import annotations

import pytest

from homeassistant.exceptions import HomeAssistantError, ServiceValidationError

from custom_components.chefkoch.api import ChefkochClient
from custom_components.chefkoch.const import DOMAIN


async def save(hass, **data):
    return await hass.services.async_call(DOMAIN, "save_recipe", data, blocking=True, return_response=True)


def posts(chefkoch) -> list:
    return [r for r in chefkoch.requests if r[0].endswith("/quick-save")]


@pytest.mark.parametrize("data", [{"recipe_id": "123"}, {"url": "https://www.chefkoch.de/rezepte/123/Suppe.html"}])
async def test_a_recipe_goes_in_the_kochbuch(hass, entry, chefkoch, data) -> None:
    assert await save(hass, **data) == {"id": "123", "new": True}
    assert posts(chefkoch) == [("/cookbooks/user-user/recipes/quick-save", {"recipeIds": ["123"]})]
    await hass.async_block_till_done()
    assert "123" in {r.id for r in entry.runtime_data.coordinator.data}


async def test_a_saved_recipe_is_not_saved_again(hass, entry, chefkoch) -> None:
    assert await save(hass, recipe_id="1") == {"id": "1", "new": False}
    assert posts(chefkoch) == []


async def test_a_recipe_chefkoch_did_not_keep_is_an_error(hass, entry, chefkoch) -> None:
    chefkoch.keeps = False
    with pytest.raises(HomeAssistantError, match="nicht gespeichert"):
        await save(hass, recipe_id="123")


async def test_an_expired_token_asks_for_a_new_one(hass, entry, chefkoch) -> None:
    chefkoch.signed_out = True
    with pytest.raises(HomeAssistantError, match="Token abgelaufen"):
        await save(hass, recipe_id="123")
    await hass.async_block_till_done()
    assert [f["context"]["source"] for f in hass.config_entries.flow.async_progress()] == ["reauth"]


async def test_without_chefkoch_nothing_is_saved(hass, entry, chefkoch) -> None:
    chefkoch.fail = True
    with pytest.raises(HomeAssistantError, match="nicht erreichbar"):
        await save(hass, recipe_id="123")


async def test_a_recipe_must_be_named(hass, entry) -> None:
    with pytest.raises(ServiceValidationError):
        await save(hass)


async def test_the_request_as_the_website_sends_it(aioclient_mock, hass) -> None:
    """One request through the real client: method, body and token."""
    from homeassistant.helpers.aiohttp_client import async_get_clientsession

    base = "https://api.chefkoch.de/v2/cookbooks/user-abc/recipes"
    aioclient_mock.post(f"{base}/quick-save", json={"notification": {"messages": [{"type": "success"}]}})
    aioclient_mock.get(f"{base}/check", json={"results": [{"id": "123", "containing": True}]})
    await ChefkochClient(async_get_clientsession(hass), "abc-secret").save("123")
    method, _, body, headers = aioclient_mock.mock_calls[0]
    assert (method.upper(), body) == ("POST", {"recipeIds": ["123"]})
    assert headers["x-chefkoch-api-token"] == "abc-secret"
