"""Short aliases for LoRA inventory cards."""

import re
from pathlib import PureWindowsPath


class UnknownAlias(LookupError):
    """No registered LoRA has this alias."""


class AmbiguousAlias(LookupError):
    """Multiple registered LoRAs have this alias."""


def make_alias(card: dict, taken: set[str]) -> str:
    """Use the inventory name (the filename key in model_settings) and optional numeric id."""
    name = PureWindowsPath(card["name"]).name.casefold()
    name = name.removesuffix(".safetensors")
    stem = re.sub(r"[\W_]+", "-", name).strip("-")[:24].rstrip("-") or "lora"
    if card.get("id") is not None:
        stem = f"{stem}-{card['id']:02d}"

    used = {alias.casefold() for alias in taken}
    alias = stem
    suffix = 2
    while alias in used:
        alias = f"{stem}-{suffix}"
        suffix += 1
    return alias


def resolve(token: str, registry: dict) -> int:
    """Look up an exact, case-insensitive alias in a {numeric_id: alias} registry."""
    key = token.casefold()
    matches = [asset_id for asset_id, alias in registry.items() if alias.casefold() == key]
    if not matches:
        raise UnknownAlias(token)
    if len(matches) > 1:
        raise AmbiguousAlias(token)
    return matches[0]
