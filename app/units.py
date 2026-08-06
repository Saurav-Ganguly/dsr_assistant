"""Unit conversion, so the model never has to remember a factor.

Left to itself it used 3.048 metres to the foot, which is ten times the truth, and
then quietly shifted the decimal point in the answer to hide it. A conversion factor
is a lookup, not a judgement, and it belongs in a table.

Everything is defined against the metre. Area and volume derive their factors by
squaring and cubing the length factor, so there is one number per unit to get right.
"""

LENGTH = {
    "mm": 0.001,
    "cm": 0.01,
    "m": 1.0, "metre": 1.0, "meter": 1.0, "rm": 1.0, "rmt": 1.0,
    "km": 1000.0,
    "inch": 0.0254, "in": 0.0254,
    "ft": 0.3048, "foot": 0.3048, "feet": 0.3048,
    "yard": 0.9144, "yd": 0.9144,
}

AREA_BASE = {
    "sqmm": "mm", "sqcm": "cm", "sqm": "m", "sqft": "ft", "sqin": "inch", "sqyd": "yard",
}

VOLUME_BASE = {
    "cumm": "mm", "cucm": "cm", "cum": "m", "cuft": "ft", "cuin": "inch", "cuyd": "yard",
}

# What people actually type, mapped onto the names above.
ALIASES = {
    "millimetre": "mm", "millimeter": "mm", "centimetre": "cm", "centimeter": "cm",
    "metres": "m", "meters": "m", "inches": "inch", "yards": "yard",
    "sq m": "sqm", "sq.m": "sqm", "m2": "sqm", "sq metre": "sqm", "square metre": "sqm",
    "sq ft": "sqft", "sft": "sqft", "sq.ft": "sqft", "square feet": "sqft", "sqfeet": "sqft",
    "cu m": "cum", "cu.m": "cum", "m3": "cum", "cubic metre": "cum", "cubic meter": "cum",
    "cu ft": "cuft", "cft": "cuft", "cu.ft": "cuft", "cubic feet": "cuft",
    "litre": "litre", "liter": "litre", "l": "litre",
}

DIMENSION = {"length": 1, "area": 2, "volume": 3}


def _resolve(unit):
    """Return (metres-per-unit raised to its dimension, dimension name)."""
    key = str(unit or "").strip().lower().rstrip(".")
    key = ALIASES.get(key, key)
    if key == "litre":
        return 0.001, "volume"
    if key in LENGTH:
        return LENGTH[key], "length"
    if key in AREA_BASE:
        return LENGTH[AREA_BASE[key]] ** 2, "area"
    if key in VOLUME_BASE:
        return LENGTH[VOLUME_BASE[key]] ** 3, "volume"
    return None, None


def known():
    names = sorted(set(LENGTH) | set(AREA_BASE) | set(VOLUME_BASE) | {"litre"})
    return names


def convert(value, from_unit, to_unit):
    """Convert a quantity between two units of the same dimension."""
    try:
        value = float(value)
    except (TypeError, ValueError):
        return {"error": f"{value!r} is not a number."}

    src, src_dim = _resolve(from_unit)
    dst, dst_dim = _resolve(to_unit)
    if src is None:
        return {"error": f"Unknown unit {from_unit!r}.", "known_units": known()}
    if dst is None:
        return {"error": f"Unknown unit {to_unit!r}.", "known_units": known()}
    if src_dim != dst_dim:
        return {"error": f"Cannot convert {src_dim} ({from_unit}) to {dst_dim} ({to_unit})."}

    factor = src / dst
    return {
        "value": round(value * factor, 6),
        "unit": str(to_unit).strip().lower(),
        "from_value": value,
        "from_unit": str(from_unit).strip().lower(),
        "factor": factor,
        "dimension": src_dim,
    }
