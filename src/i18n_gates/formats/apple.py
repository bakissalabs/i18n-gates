"""What the Apple readers share: how variants and substitutions map to keys.

A String Catalog entry, or a ``.stringsdict`` one, may vary by device, and its value may
substitute plural variables (``%#@items@``). The model knows keys, messages and plural
families, so the readers name them alike:

- the value a device shows when it has no variant of its own is the key itself;
- a device variant is ``key[device=iphone]``, a width variant (``.stringsdict``)
  ``key[width=20]``;
- a substitution is the plural family ``key[items]``, beside the message ``key`` that holds the
  format string and its ``%#@items@`` token. When the format string is nothing but one
  substitution (``%#@value@``, as Xcode compiles a plain plural), the family takes the key
  itself and there is no message.

The variants of the source catalog are optional in the other locales: a translation that does
not vary shows its default value on every device, which is not a missing key.

Within a substitution, a String Catalog writes the substituted argument ``%arg``, which Xcode
compiles to the specifier of the substitution (``%1$lld`` for ``argNum`` 1 and
``formatSpecifier`` ``lld``); the reader does the same, so that the checks read the format
string the app formats.
"""

from __future__ import annotations

import re

#: A substitution token: ``%#@name@``, possibly positional (``%1$#@name@``).
SUBSTITUTION = re.compile(r"%(?:[0-9]+\$)?#@(?P<name>[^\s%@]+)@")


def device_key(key: str, device: str) -> str:
    """The key of a device variant."""
    return f"{key}[device={device}]"


def width_key(key: str, width: str) -> str:
    """The key of a width variant."""
    return f"{key}[width={width}]"


def substitution_key(key: str, variable: str) -> str:
    """The key of the plural family of a substitution."""
    return f"{key}[{variable}]"


def substitutions(value: str) -> list[str]:
    """The variables a format string substitutes, in order, each once."""
    return list(dict.fromkeys(match["name"] for match in SUBSTITUTION.finditer(value)))


def lone_substitution(value: str) -> str | None:
    """The variable of a format string that is nothing but one substitution, else ``None``."""
    match = SUBSTITUTION.fullmatch(value)
    return match["name"] if match else None
