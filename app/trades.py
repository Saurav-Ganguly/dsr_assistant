"""Frozen registry of the rate schedules the app can answer from.

A key identifies one *published schedule*, not a trade: the authority that issued it,
the trade it covers, and the edition. Today all three keys happen to be the current
CPWD books, so the keys are short. A revised civil schedule would be added as a new
entry `civil-2026` beside `civil`, with its own tables and its own vector documents;
the old edition stays queryable, because an estimate written in 2024 has to be audited
against the schedule that was in force then. Nothing here is overwritten by a revision.

Two other things keep that cheap, and both live outside this file: vector ids are
namespaced `key:code`, and `scripts/build_vectors.py` rebuilds one key at a time. So a
new edition costs one registry entry and one build, not a re-embed of everything.

A schedule in a *separate* source database would additionally need `store.db()` to take
a key. All three current books share one file, so that argument does not exist yet.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Trade:
    """One published schedule and the tables that hold it."""

    key: str            # "civil"
    label: str          # "Civil"
    edition: str        # "2023"
    items: str          # "dsr_items"
    fts: str            # "dsr_items_fts"
    recipes: str        # "dar_recipes"
    ingredients: str    # "dar_ingredients"
    sub_heads: str      # "sub_heads"
    authority: str = "CPWD"
    current: bool = True   # False once a later edition supersedes this one

    @property
    def citation(self):
        """How this book is named in an answer: 'CPWD DSR 2023 Civil'."""
        return f"{self.authority} DSR {self.edition} {self.label}"


# Table names come from this frozen registry and are safe to interpolate into SQL.
# A caller-supplied string must never be interpolated.
TRADES = {
    "civil": Trade(
        key="civil",
        label="Civil",
        edition="2023",
        items="dsr_items",
        fts="dsr_items_fts",
        recipes="dar_recipes",
        ingredients="dar_ingredients",
        sub_heads="sub_heads",
    ),
    "enm": Trade(
        key="enm",
        label="Electrical and Mechanical",
        edition="2025",
        items="dsr_enm_items",
        fts="dsr_enm_items_fts",
        recipes="dar_recipes_em",
        ingredients="dar_ingredients_em",
        sub_heads="sub_heads_enm",
    ),
    "hort": Trade(
        key="hort",
        label="Horticulture and Landscaping",
        edition="2025",
        items="dsr_hort_items",
        fts="dsr_hort_items_fts",
        recipes="dar_recipes_hort",
        ingredients="dar_ingredients_hort",
        sub_heads="sub_heads_hort",
    ),
}

DEFAULT = "civil"


def get(key):
    """Return the Trade for key, raising KeyError if unknown."""
    return TRADES[key]
