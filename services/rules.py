"""Rule configuration helpers.

A requirement's `rule_config` is stored as JSON in this shape:

{
  "mandatory_fields": ["plant_id", "month", "generation_mwh"],
  "types":   {"month": "month", "generation_mwh": "number", "contact_email": "email"},
  "ranges":  {"plant_load_factor": {"min": 0, "max": 100}},
  "allowed": {"fuel_type": ["Coal", "Gas", "Hydro", "Solar", "Wind"]}
}

Supported types: text, number, integer, date (YYYY-MM-DD), month (YYYY-MM), email.
The official fills a simple text form; these helpers convert text <-> JSON.
"""
import re

VALID_TYPES = {"text", "number", "integer", "date", "month", "email"}
# "0 - 100", "0..100", "-5 to 5"
RANGE_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*(?:\.\.|-|to)\s*(-?\d+(?:\.\d+)?)\s*$")


def _col(name: str) -> str:
    return re.sub(r"[^0-9a-z]+", "_", name.strip().lower()).strip("_")


def build_rule_config(mandatory: str, types: str, ranges: str, allowed: str) -> dict:
    """Parse the four textarea inputs of the 'Configure rules' form.

    mandatory : comma separated   ->  plant_id, month, generation_mwh
    types     : one per line      ->  generation_mwh: number
    ranges    : one per line      ->  plant_load_factor: 0 - 100
    allowed   : one per line      ->  fuel_type: Coal | Gas | Hydro
    Raises ValueError with a readable message on bad input."""
    cfg = {"mandatory_fields": [], "types": {}, "ranges": {}, "allowed": {}}
    cfg["mandatory_fields"] = [_col(c) for c in mandatory.split(",") if c.strip()]

    for line in filter(None, (l.strip() for l in types.splitlines())):
        col, _, typ = line.partition(":")
        typ = typ.strip().lower()
        if typ not in VALID_TYPES:
            raise ValueError(f"Unknown type '{typ}' in '{line}'. Use one of: {', '.join(sorted(VALID_TYPES))}.")
        cfg["types"][_col(col)] = typ

    for line in filter(None, (l.strip() for l in ranges.splitlines())):
        col, _, rng = line.partition(":")
        m = RANGE_RE.match(rng)
        if not m:
            raise ValueError(f"Bad range '{line}'. Write it like: plant_load_factor: 0 - 100")
        lo, hi = float(m.group(1)), float(m.group(2))
        if lo > hi:
            raise ValueError(f"Range minimum is larger than maximum in '{line}'.")
        cfg["ranges"][_col(col)] = {"min": lo, "max": hi}

    for line in filter(None, (l.strip() for l in allowed.splitlines())):
        col, _, vals = line.partition(":")
        options = [v.strip() for v in vals.split("|") if v.strip()]
        if not options:
            raise ValueError(f"No allowed values given in '{line}'.")
        cfg["allowed"][_col(col)] = options
    return cfg


def config_to_text(cfg: dict) -> dict:
    """Inverse of build_rule_config, used to pre-fill the edit form."""
    return {
        "mandatory": ", ".join(cfg.get("mandatory_fields", [])),
        "types": "\n".join(f"{c}: {t}" for c, t in cfg.get("types", {}).items()),
        "ranges": "\n".join(f"{c}: {v['min']:g} - {v['max']:g}" for c, v in cfg.get("ranges", {}).items()),
        "allowed": "\n".join(f"{c}: {' | '.join(v)}" for c, v in cfg.get("allowed", {}).items()),
    }


def all_fields(cfg: dict) -> list:
    """Ordered list of every column the rules mention (used to build the portal form)."""
    seen = []
    for col in (cfg.get("mandatory_fields", []) + list(cfg.get("types", {}))
                + list(cfg.get("ranges", {})) + list(cfg.get("allowed", {}))):
        if col not in seen:
            seen.append(col)
    return seen
