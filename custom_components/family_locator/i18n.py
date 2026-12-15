"""Translations for text Family Locator makes on the server: the phone setup page, crash
alerts and the status sensor. They share the card's dictionaries in frontend/i18n/<code>.json,
where the English text is the key. Missing phrases fall back to English."""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

I18N_DIR = Path(__file__).parent / "frontend" / "i18n"
LANGS = ("de", "es", "fr", "it", "nl", "pt", "pl", "sv", "da", "nb", "fi", "cs", "tr")
_DICTS: dict[str, dict[str, str]] = {}
_DEFAULT = {"lang": "en"}
_VAR = re.compile(r"\{(\w+)\}")


def load_all() -> None:
    """Read every language file. Blocking: run it in the executor."""
    for code in LANGS:
        try:
            _DICTS[code] = json.loads((I18N_DIR / f"{code}.json").read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            _LOGGER.debug("No %s translation: %s", code, err)


def set_default(lang: str | None) -> None:
    """The household's language (Home Assistant's own), used when nothing else says."""
    _DEFAULT["lang"] = pick(lang)


def pick(want: str | None) -> str:
    w = str(want or "en").lower().replace("_", "-")
    if w in ("no", "nn"):
        return "nb"
    base = w.split("-")[0]
    return base if base in LANGS else "en"


def from_accept_language(header: str | None) -> str:
    """The first language a browser asks for that we have, else the household's."""
    for part in (header or "").split(","):
        code = pick(part.split(";")[0].strip())
        if code != "en" or part.strip().lower().startswith("en"):
            return code
    return _DEFAULT["lang"]


def tr(text: str, lang: str | None = None, **values: Any) -> str:
    code = pick(lang) if lang else _DEFAULT["lang"]
    out = _DICTS.get(code, {}).get(text) or text
    if values:
        out = _VAR.sub(lambda m: str(values[m.group(1)]) if m.group(1) in values else m.group(0), out)
    return out
