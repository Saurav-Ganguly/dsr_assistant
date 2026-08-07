"""Frozen registry of DSR/DAR books."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Trade:
    """One book/trade and the tables that hold it."""

    key: str            # "civil"
    label: str          # "Civil"
    edition: str        # "2023"
    items: str          # "dsr_items"
    fts: str            # "dsr_items_fts"
    recipes: str        # "dar_recipes"
    ingredients: str    # "dar_ingredients"
    sub_heads: str      # "sub_heads"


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
