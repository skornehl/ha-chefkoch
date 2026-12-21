"""The Kochbuch and the search, one page at a time, for a small screen.

A touch screen asks for a page and gets only what it draws: a Tessera screen
takes about 3 KB per answer and cuts every text at 48 bytes, so a title comes
as a list of pieces that the screen joins again.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
import re
import time
from typing import Any
import unicodedata

from .api import ChefkochClient, ChefkochError, Recipe, SavedRecipe, is_header

PIECE_BYTES = 48
TITLE_PIECES = 2
INGREDIENT_PIECES = 2
OTHER = "#"
LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ" + OTHER
# Chefkoch finds thousands of recipes for a common word; nobody pages that far.
MAX_FOUND = 200
SEARCH_BATCH = 50
# Shorter words only search the own Kochbuch.
MIN_ONLINE_QUERY = 3
SEARCH_CACHE_SECONDS = 600
SEARCH_CACHE_SIZE = 16


# "1½" becomes "1 1/2".
_PLAIN = {"½": "1/2", "¼": "1/4", "¾": "3/4", "⅓": "1/3", "⅔": "2/3", "⅛": "1/8"}


def fold(text: str) -> str:
    """Lower case without accents: "Äpfel" and "apfel" sort and match together."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def _sort_text(title: str) -> str:
    """The folded title from its first letter or digit on."""
    folded = fold(title)
    for i, char in enumerate(folded):
        if char.isalnum():
            return folded[i:]
    return ""


def letter_of(title: str) -> str:
    first = _sort_text(title)[:1].upper()
    return first if first and first in LETTERS else OTHER


def sort_key(recipe: SavedRecipe) -> tuple[int, str, str]:
    return LETTERS.index(letter_of(recipe.title)), _sort_text(recipe.title), recipe.id


def screen_text(text: str) -> str:
    """The text with characters the fonts of a small screen lack written another way."""
    for char, plain in _PLAIN.items():
        text = re.sub(rf"(?<=\d){char}", f" {plain}", text).replace(char, plain)
    return re.sub(r"\s+", " ", text).strip()


def pieces(text: str, limit: int = PIECE_BYTES) -> list[str]:
    """Cut a text into pieces of at most ``limit`` bytes; joined they are the text again."""
    out: list[str] = []
    piece = ""
    size = 0
    for char in text:
        width = len(char.encode())
        if size + width > limit:
            out.append(piece)
            piece, size = "", 0
        piece += char
        size += width
    if piece:
        out.append(piece)
    return out


def matches(query: str, recipes: list[SavedRecipe]) -> list[SavedRecipe]:
    """Recipes whose title has every word of the query, those that start with it first."""
    words = fold(query).split()
    if not words:
        return []
    found = [r for r in recipes if all(w in fold(r.title) for w in words)]
    start = " ".join(words)
    return sorted(found, key=lambda r: (not _sort_text(r.title).startswith(start), sort_key(r)))


def _item(recipe: SavedRecipe, own: bool) -> dict[str, Any]:
    return {
        "id": recipe.id,
        "title": pieces(screen_text(recipe.title))[:TITLE_PIECES],
        "letter": letter_of(recipe.title),
        "image": recipe.image_id,
        "minutes": recipe.preparation_time,
        "rating": round(recipe.rating, 1) if recipe.rating else None,
        "own": own,
    }


def ingredient_page(recipe: Recipe, page: int, size: int) -> dict[str, Any]:
    """A page of the ingredients; ``i`` is what ``add_ingredients_to_list`` takes in ``items``."""
    total = len(recipe.ingredients)
    pages = max(1, -(-total // size))
    page = min(page, pages)
    shown = list(enumerate(recipe.ingredients))[(page - 1) * size : page * size]
    return {
        "id": recipe.id,
        "servings": recipe.servings,
        "page": page,
        "pages": pages,
        "items": [
            {
                "i": index,
                "header": is_header(line),
                "text": pieces(screen_text(line).strip("— "))[:INGREDIENT_PIECES],
            }
            for index, line in shown
        ],
    }


def _page(
    recipes: list[SavedRecipe], total: int, page: int, size: int, own: set[str]
) -> dict[str, Any]:
    pages = max(1, -(-total // size))
    page = min(max(1, page), pages)
    shown = recipes[(page - 1) * size : page * size]
    return {
        "page": page,
        "pages": pages,
        "total": total,
        "items": [_item(r, r.id in own) for r in shown],
    }


@dataclass
class _Search:
    """What Chefkoch has answered for one query so far."""

    asked_at: float
    found: list[SavedRecipe] = field(default_factory=list)
    offset: int = 0
    count: int | None = None

    @property
    def done(self) -> bool:
        return self.count is not None and self.offset >= min(self.count, MAX_FOUND)


class Browser:
    """Pages of the Kochbuch and of a search (own recipes first, then Chefkoch)."""

    def __init__(self, client: ChefkochClient) -> None:
        self._client = client
        self._searches: OrderedDict[str, _Search] = OrderedDict()

    def cookbook(
        self, recipes: list[SavedRecipe], page: int, size: int, letter: str | None = None
    ) -> dict[str, Any]:
        """A page of the whole Kochbuch from A to Z; ``letter`` opens the page where it starts."""
        ordered = sorted(recipes, key=sort_key)
        letters = [letter_of(r.title) for r in ordered]
        if letter:
            wanted = LETTERS.index(letter)
            # A letter without a recipe opens where it would stand.
            at = next((i for i, c in enumerate(letters) if LETTERS.index(c) >= wanted), len(ordered) - 1)
            page = max(0, at) // size + 1
        out = _page(ordered, len(ordered), page, size, {r.id for r in recipes})
        out["letters"] = "".join(c for c in LETTERS if c in letters)
        return out

    async def search(
        self, recipes: list[SavedRecipe], query: str, page: int, size: int
    ) -> dict[str, Any]:
        """A page of what a query finds. Without Chefkoch the own recipes still come, marked ``offline``."""
        own = matches(query, recipes)
        own_ids = {r.id for r in recipes}
        shown_own = {r.id for r in own}
        found: list[SavedRecipe] = []
        total = len(own)
        offline = False
        if len(query.strip()) >= MIN_ONLINE_QUERY:
            state = self._state(query)
            try:
                while not state.done:
                    found = [r for r in state.found if r.id not in shown_own]
                    if state.count is not None and len(own) + len(found) >= page * size:
                        break
                    await self._more(query, state)
            except ChefkochError:
                if not own and not state.found:
                    raise
                offline = True
            found = [r for r in state.found if r.id not in shown_own]
            total = len(own) + len(found)
            if not offline:
                total += max(0, min(state.count or 0, MAX_FOUND) - state.offset)
        out = _page(own + found, total, page, size, own_ids)
        out["offline"] = offline
        return out

    def _state(self, query: str) -> _Search:
        key = " ".join(fold(query).split())
        now = time.monotonic()
        state = self._searches.pop(key, None)
        if state is None or now - state.asked_at > SEARCH_CACHE_SECONDS:
            state = _Search(now)
        self._searches[key] = state
        while len(self._searches) > SEARCH_CACHE_SIZE:
            self._searches.popitem(last=False)
        return state

    async def _more(self, query: str, state: _Search) -> None:
        offset = state.offset
        count, got, batch = await self._client.search_page(query, offset, SEARCH_BATCH)
        if state.offset != offset:
            return  # another screen asked for the same part meanwhile
        known = {r.id for r in state.found}
        state.found.extend(r for r in batch if r.id not in known)
        # An empty part ends the search, whatever the count says.
        state.count = count if got else offset
        state.offset = offset + got
