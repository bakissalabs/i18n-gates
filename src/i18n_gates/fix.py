r"""``check --fix``: rewrite the values that a safe fix corrects, and nothing else.

Only I301 is fixed: a cedilla letter becomes its comma-below letter, a one-to-one change that
cannot alter the meaning of a value. The fix works on the text of the file, not on a rewritten
catalog, so every other byte stays as it was: byte order mark, line breaks, indentation, key
order, escapes.

A value is found from the position the reader gave it, with the readers' conventions (a line
ends at LF, CRLF or a lone CR; a column counts code points; the byte order mark is not text).
From there the first cedilla occurrences, as many as the value holds, are replaced in the form
they are written: literally, as a ``\uXXXX`` escape or as an XML character reference. The
reader then reads the changed file again, and the file is written only if every value reads
as before, but for the cedillas of the fixed values: a position that does not lead to its
value leaves the file untouched instead of corrupting it.
"""

from __future__ import annotations

import codecs
import contextlib
import os
import re
import shutil
import stat
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from pathlib import Path

from i18n_gates import config, files
from i18n_gates.formats import FORMATS, Format, ParseError, SourceFile
from i18n_gates.gates import Project
from i18n_gates.gates.i18n.language import CEDILLA_FIXES, fix_cedillas
from i18n_gates.model import Catalog, Finding, Location, Message

#: The rules ``--fix`` corrects.
FIXABLE = ("I301",)

_LINE_BREAK = re.compile(r"\r\n?|\n")
# A backslash escape: \uXXXX, or a backslash and the character it escapes, skipped whole so
# that the "u" of an escaped backslash ("\\u015f") is not read as an escape.
_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|.)", re.DOTALL)
_CHARACTER_REFERENCE = re.compile(r"&#(?:x([0-9a-fA-F]+)|([0-9]+));")
_HEX_DIGITS = re.compile(r"(?:\\u|&#x)([0-9a-fA-F]+)")


@dataclass(slots=True)
class Outcome:
    """What a fix did: findings fixed, files written, and the files left for a hand fix."""

    fixed: int = 0
    files: int = 0
    skipped: list[str] = field(default_factory=list)

    def summary(self) -> str:
        """The line printed after a fix."""
        findings = "finding" if self.fixed == 1 else "findings"
        written = "file" if self.files == 1 else "files"
        return f"i18n-gates: fixed {self.fixed} {findings} in {self.files} {written}"


@dataclass(slots=True)
class _Target:
    """A file to fix: its format, the locale its path names, and the values to fix in it."""

    format: Format
    locale: str | None
    values: set[tuple[str | None, Location]] = field(default_factory=set)


def apply(settings: config.Config, project: Project, findings: Iterable[Finding]) -> Outcome:
    """Fix the fixable findings among ``findings``, which severities and ignores have filtered."""
    targets = _targets(settings, project, findings)
    outcome = Outcome()
    for path, target in sorted(targets.items()):
        try:
            fixed = _fix_file(project.root, path, target)
        except (files.FileReadError, ParseError, OSError) as error:
            outcome.skipped.append(f"{project.shown(path)}: {_describe(error)}")
            continue
        if fixed is None:
            outcome.skipped.append(
                f"{project.shown(path)}: the values could not be located exactly"
            )
            continue
        outcome.fixed += fixed
        outcome.files += 1 if fixed else 0
    return outcome


def _describe(error: Exception) -> str:
    if isinstance(error, (files.FileReadError, ParseError)):
        return error.message
    return f"cannot write the file: {getattr(error, 'strerror', None) or type(error).__name__}"


def _targets(
    settings: config.Config, project: Project, findings: Iterable[Finding]
) -> dict[str, _Target]:
    """The files to fix, by path relative to the project root, as their reader locates them."""
    surfaces = (
        {surface.name: surface for surface in settings.i18n.surfaces} if settings.i18n else {}
    )
    targets: dict[str, _Target] = {}
    for finding in findings:
        surface = surfaces.get(finding.surface or "")
        if finding.rule not in FIXABLE or surface is None:
            continue
        format_ = FORMATS[surface.format]
        locale = None if format_.multi_locale else finding.locale
        location = finding.location._replace(path=project.local(finding.location.path))
        target = targets.setdefault(location.path, _Target(format_, locale))
        target.values.add((finding.locale, location))
    return targets


def _fix_file(root: Path, path: str, target: _Target) -> int | None:
    """Fix one file; return how many values were fixed, or ``None`` if none could be safely."""
    data = files.read_bytes(root, path)
    read = target.format.load_reader()
    before = read(SourceFile(path, data, target.locale))
    bom = codecs.BOM_UTF8 if data.startswith(codecs.BOM_UTF8) else b""
    text = files.decode_utf8(data)
    line_starts = [0, *(match.end() for match in _LINE_BREAK.finditer(text))]
    upper = _prefers_uppercase(text)
    fixed: set[tuple[str, Location]] = set()
    for catalog in before:
        for message in _messages(catalog):
            place = (catalog.locale, message.value_location)
            # A String Catalog's source may copy a value under a variant key: fix it once.
            if place not in target.values or place in fixed:
                continue
            count = sum(message.value.count(letter) for letter in CEDILLA_FIXES)
            start = _offset(line_starts, message.value_location)
            if count == 0 or start is None:
                continue
            changed = _replace_cedillas(text, start, count, upper=upper)
            if changed is None:
                return None
            text = changed
            fixed.add(place)
    if not fixed:
        return 0
    new_data = bom + text.encode("utf-8")
    after = read(SourceFile(path, new_data, target.locale))
    if list(map(_reading, after)) != [_reading(_expected(catalog, fixed)) for catalog in before]:
        return None
    _write(root, path, new_data)
    return len(fixed)


def _messages(catalog: Catalog) -> list[Message]:
    messages = list(catalog.messages.values())
    for family in catalog.families.values():
        messages.extend(family.forms.values())
    return messages


def _reading(catalog: Catalog) -> tuple[object, ...]:
    """What a catalog reads as, positions included; two reads of a file compare by it.

    Anchors are left out: they belong to one read of the file.
    """

    def message(message: Message) -> tuple[object, ...]:
        return (
            message.key,
            message.value,
            message.location,
            message.value_location,
            message.formatted,
            message.syntax,
        )

    return (
        catalog.path,
        catalog.locale,
        {key: message(value) for key, value in catalog.messages.items()},
        {
            key: (
                family.location,
                family.ordinal,
                family.exact_zero,
                {name: message(form) for name, form in family.forms.items()},
            )
            for key, family in catalog.families.items()
        },
        catalog.findings,
        catalog.optional,
        catalog.aliases,
    )


def _offset(line_starts: list[int], location: Location) -> int | None:
    """The offset in the text of a reader position, ``None`` if it names no character."""
    if location.line is None or location.column is None or location.line > len(line_starts):
        return None
    return line_starts[location.line - 1] + location.column - 1


def _replace_cedillas(text: str, start: int, count: int, *, upper: bool) -> str | None:
    """Replace the first ``count`` cedilla occurrences from ``start``, in their written form.

    Every replacement has the length of what it replaces, so the positions of the values
    after it stay valid. ``upper`` writes the hex letters of a fixed escape in uppercase.
    """
    pieces: list[str] = []
    copied = position = start
    while count:
        if position >= len(text):
            return None
        char = text[position]
        end, replacement = position + 1, None
        if char in CEDILLA_FIXES:
            replacement = CEDILLA_FIXES[char]
        elif char == "\\":
            escape = _ESCAPE.match(text, position)
            end = escape.end() if escape else end
            if escape and escape[1]:
                replacement = _reference(escape[0], escape[1], 16, upper=upper)
        elif char == "&" and (reference := _CHARACTER_REFERENCE.match(text, position)):
            end = reference.end()
            digits = reference[1] or reference[2]
            base = 16 if reference[1] else 10
            replacement = _reference(reference[0], digits, base, upper=upper)
        if replacement is not None:
            pieces.extend((text[copied:position], replacement))
            copied = end
            count -= 1
        position = end
    return text[:start] + "".join(pieces) + text[copied:]


def _prefers_uppercase(text: str) -> bool:
    """Whether the hexadecimal escapes of the text write their letters in uppercase.

    The letters of a cedilla code (``015f``) say nothing of those of its fix (``021b``),
    so the fix follows the file: uppercase only when every hex letter of it is.
    """
    letters = "".join(char for char in "".join(_HEX_DIGITS.findall(text)) if char.isalpha())
    return letters.isupper()


def _reference(written: str, digits: str, base: int, *, upper: bool) -> str | None:
    """The same escape or reference naming the comma-below letter, ``None`` if no cedilla.

    The digits keep their width: ``&#0351;`` gives ``&#0537;``.
    """
    fixed = CEDILLA_FIXES.get(chr(int(digits, base)))
    if fixed is None:
        return None
    code = ord(fixed)
    width = len(digits)
    if base == 10:
        new_digits = f"{code:0{width}d}"
    else:
        new_digits = f"{code:0{width}X}" if upper else f"{code:0{width}x}"
    return written.replace(digits, new_digits, 1)


def _expected(catalog: Catalog, fixed: set[tuple[str, Location]]) -> Catalog:
    """The catalog the fixed file must read as: the fixed values, every other one unchanged."""

    def fixed_message(message: Message) -> Message:
        if (catalog.locale, message.value_location) in fixed:
            return message._replace(value=fix_cedillas(message.value))
        return message

    return replace(
        catalog,
        messages={key: fixed_message(message) for key, message in catalog.messages.items()},
        families={
            key: replace(
                family,
                forms={name: fixed_message(form) for name, form in family.forms.items()},
            )
            for key, family in catalog.families.items()
        },
    )


def _write(root: Path, path: str, data: bytes) -> None:
    """Replace the file atomically, keeping its mode; never outside the root."""
    real_root = Path(os.path.realpath(root))
    real_path = Path(os.path.realpath(root / path, strict=True))
    if not real_path.is_relative_to(real_root):
        raise files.FileReadError("resolves outside the project root")
    descriptor, temporary = tempfile.mkstemp(dir=real_path.parent, prefix=f".{real_path.name}.")
    try:
        with os.fdopen(descriptor, "wb") as file:
            file.write(data)
        shutil.copymode(real_path, temporary)
        Path(temporary).replace(real_path)
    except BaseException:
        with contextlib.suppress(OSError):
            # Windows does not delete a read-only file, and copymode may have made it one.
            Path(temporary).chmod(stat.S_IWRITE)
            Path(temporary).unlink()
        raise
