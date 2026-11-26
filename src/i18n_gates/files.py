"""Finding catalog files from configuration patterns, and reading them within the project root.

A pattern is a relative POSIX path. ``*`` matches any run of characters but ``/``, ``?`` one
character but ``/``, and ``**``, as a whole segment, zero or more directories (any file below,
as the last segment). A pattern holds at most one placeholder: ``{locale}``, part of one
segment, or ``{android}``, the qualifiers that end an Android resource folder name, as in
``res/values{android}/strings.xml``. Any other character is literal, ``[`` and ``]`` included.
"""

from __future__ import annotations

import codecs
import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

#: Files above this size are refused rather than read: no catalog comes close.
MAX_FILE_SIZE: int = 16 * 1024 * 1024

_PLACEHOLDER = re.compile(r"\{([^{}]*)\}")
_PLACEHOLDER_NAMES = ("locale", "android")
# A drive (`C:`) makes a path absolute, or drive-relative, which is no better.
_DRIVE = re.compile(r"[A-Za-z]:")
_SEGMENT_PIECE = re.compile(r"\*|\?|\{locale\}|\{android\}|[^*?{]+")
_PIECE_REGEX = {
    "*": r"[^/]*",
    "?": r"[^/]",
    # A locale stops at the first character no tag uses, so that `{locale}.json` reads `fr`
    # in `fr.backup.json`, which then fails to match, instead of capturing `fr.backup`.
    "{locale}": r"(?P<token>[A-Za-z0-9_-]+)",
    # The qualifiers of an Android folder: nothing for `values`, else `-` and the rest.
    "{android}": r"(?P<token>(?:-[^/]+)?)",
}
_GIT_DIRECTORY = ".git"


class PatternError(ValueError):
    """A file pattern of the configuration is invalid."""


class FileReadError(Exception):
    """A file cannot be read or decoded.

    ``message`` never holds the path: it is shown next to the relative path already. ``line``
    and ``column`` (1-based, in code points) locate a decoding error, and are ``None``
    otherwise.
    """

    def __init__(self, message: str, *, line: int | None = None, column: int | None = None):
        super().__init__(message)
        self.message = message
        self.line = line
        self.column = column

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True, slots=True)
class MatchedFile:
    """A file that matches a pattern.

    ``path`` is relative to the root, with ``/`` separators. ``token`` is the text the
    placeholder matched (``fr-FR`` for ``{locale}``, ``-es-rMX`` or ``""`` for ``{android}``),
    ``None`` when the pattern has no placeholder.
    """

    path: str
    token: str | None


def validate_pattern(pattern: str) -> str | None:
    """Return what is wrong with ``pattern``, or ``None`` when it is valid."""
    if not pattern:
        return "the pattern is empty"
    if pattern.startswith(("/", "\\")) or _DRIVE.match(pattern):
        return "the pattern must be relative to the project root"
    if "\\" in pattern:
        return "use '/' separators, not '\\'"
    segments = pattern.split("/")
    segment_errors = (_segment_error(segment) for segment in segments)
    return next(filter(None, segment_errors), None) or _placeholder_error(pattern, segments)


def _segment_error(segment: str) -> str | None:
    """Return what is wrong with one segment of a pattern, or ``None``."""
    if not segment:
        return "the pattern has an empty path segment"
    if segment in {".", ".."}:
        return f"the pattern cannot hold a {segment!r} segment"
    if "**" in segment and segment != "**":
        return "'**' must be a whole path segment"
    return None


def _placeholder_error(pattern: str, segments: list[str]) -> str | None:
    """Return what is wrong with the placeholders of a pattern, or ``None``."""
    names = _PLACEHOLDER.findall(pattern)
    outside_placeholders = _PLACEHOLDER.sub("", pattern)
    if "{" in outside_placeholders or "}" in outside_placeholders:
        return "the pattern has unbalanced braces"
    unknown = [name for name in names if name not in _PLACEHOLDER_NAMES]
    if unknown:
        return f"unknown placeholder {{{unknown[0]}}}: use {{locale}} or {{android}}"
    if len(names) > 1:
        return "the pattern holds more than one placeholder"
    android = "{android}"
    if android in pattern and not any(segment.endswith(android) for segment in segments[:-1]):
        return "{android} must end a folder name, as in 'res/values{android}/strings.xml'"
    return None


def placeholder_of(pattern: str) -> Literal["locale", "android"] | None:
    """Return the placeholder of a valid pattern, or ``None`` when it has none."""
    if "{locale}" in pattern:
        return "locale"
    if "{android}" in pattern:
        return "android"
    return None


def _compile(segments: list[str]) -> re.Pattern[str]:
    """Return the regular expression that fully matches the paths of a valid pattern."""
    parts: list[str] = []
    last = len(segments) - 1
    for index, segment in enumerate(segments):
        if segment == "**":
            # The trailing slash is part of each directory, so none follows this segment.
            parts.append(r"(?:[^/]+/)*[^/]+" if index == last else r"(?:[^/]+/)*")
            continue
        parts.extend(
            _PIECE_REGEX.get(piece) or re.escape(piece) for piece in _SEGMENT_PIECE.findall(segment)
        )
        if index != last:
            parts.append("/")
    return re.compile("".join(parts))


def _literal_prefix(segments: list[str]) -> list[str]:
    """Return the leading directories of a pattern that hold no wildcard nor placeholder."""
    prefix: list[str] = []
    for segment in segments[:-1]:
        if any(character in segment for character in "*?{"):
            break
        prefix.append(segment)
    return prefix


def expand(root: Path, pattern: str) -> list[MatchedFile]:
    """Return the files below ``root`` that ``pattern`` matches, sorted by path.

    Raise :class:`PatternError` when the pattern is invalid. Symbolic links to directories are
    not followed, so there is no cycle, and ``.git`` is never entered. Only the directories
    along the literal prefix of the pattern (``web/messages`` in ``web/messages/*.json``) are
    listed above it. The match compares the pattern text with the names on disk, so it is
    case-sensitive on every filesystem. A missing directory yields no file.
    """
    error = validate_pattern(pattern)
    if error is not None:
        raise PatternError(error)
    segments = pattern.split("/")
    regex = _compile(segments)
    prefix = _literal_prefix(segments)
    # Without `**`, a matching file lies at a fixed depth: no need to list deeper.
    deepest = None if "**" in segments else len(segments) - 1

    matched: list[MatchedFile] = []
    for directory, subdirectories, filenames in os.walk(root):
        parts = Path(directory).relative_to(root).parts
        depth = len(parts)
        kept = [name for name in subdirectories if name != _GIT_DIRECTORY]
        if depth < len(prefix):
            # Pruning by name, rather than walking from `root/prefix`, keeps the prefix
            # case-sensitive on a case-insensitive filesystem and, like the rest of the walk,
            # never enters a prefix directory that is a symbolic link.
            subdirectories[:] = [name for name in kept if name == prefix[depth]]
            continue
        subdirectories[:] = [] if depth == deepest else kept
        for filename in filenames:
            path = "/".join((*parts, filename))
            match = regex.fullmatch(path)
            if match is not None:
                matched.append(MatchedFile(path, match.groupdict().get("token")))
    matched.sort(key=lambda file: file.path)
    return matched


def repository_root(start: Path) -> Path | None:
    """The first of ``start`` and its parents that holds a ``.git`` entry, if any.

    ``.git`` is a folder in a clone and a file in a worktree or a submodule; either marks the
    root. Nothing is run: the lookup only asks the filesystem.
    """
    for directory in (start, *start.parents):
        if (directory / _GIT_DIRECTORY).exists():
            return directory
    return None


def _describe(error: OSError) -> str:
    """Return a short message for ``error``, without the path it carries."""
    if isinstance(error, FileNotFoundError):
        return "file not found"
    if isinstance(error, PermissionError):
        return "permission denied"
    return f"cannot read the file: {error.strerror or type(error).__name__}"


def _check_size(size: int) -> None:
    """Refuse a file larger than :data:`MAX_FILE_SIZE`."""
    if size > MAX_FILE_SIZE:
        raise FileReadError(f"file is {size} bytes, over the {MAX_FILE_SIZE}-byte limit")


def _read_confined(root: Path, relative: str) -> bytes:
    """Read ``root/relative``; let an :class:`OSError` through for the caller to describe."""
    # os.path.realpath rather than Path.resolve: before Python 3.13 the latter raised
    # RuntimeError, not OSError, on a symbolic link loop.
    real_root = Path(os.path.realpath(root))
    real_path = Path(os.path.realpath(root / relative, strict=True))
    if not real_path.is_relative_to(real_root):
        raise FileReadError("resolves outside the project root")
    info = real_path.stat()
    if stat.S_ISDIR(info.st_mode):
        raise FileReadError("is a directory, not a file")
    if not stat.S_ISREG(info.st_mode):
        # Reading a FIFO or a device could block forever or never end.
        raise FileReadError("is not a regular file")
    _check_size(info.st_size)
    with real_path.open("rb") as file:
        # A bounded read: a file that grows after the size check cannot exhaust memory.
        return file.read(MAX_FILE_SIZE)


def read_bytes(root: Path, relative: str) -> bytes:
    """Return the content of ``root/relative``, a path with ``/`` separators.

    Raise :class:`FileReadError` when the path, symbolic links followed, lands outside the
    root, when it is not a regular file, when the file is larger than :data:`MAX_FILE_SIZE`,
    or when it cannot be read.
    """
    try:
        return _read_confined(root, relative)
    except OSError as error:
        raise FileReadError(_describe(error)) from error


def decode_utf8(data: bytes) -> str:
    """Decode ``data`` as strict UTF-8, without the byte order mark it may start with.

    Raise :class:`FileReadError` at the line and column of the first invalid byte.
    """
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        raise FileReadError("file is UTF-16; save it as UTF-8")
    body = data.removeprefix(codecs.BOM_UTF8)
    try:
        return body.decode("utf-8")
    except UnicodeDecodeError as error:
        # Locating the error costs a second decode, paid only by a broken file.
        valid = body[: error.start].decode("utf-8")
        line = 1 + valid.count("\n") + valid.count("\r") - valid.count("\r\n")
        column = len(valid) - max(valid.rfind("\n"), valid.rfind("\r"))
        message = f"invalid UTF-8 byte 0x{body[error.start]:02x}"
        raise FileReadError(message, line=line, column=column) from error


def read_text(root: Path, relative: str) -> str:
    """Return the content of ``root/relative`` decoded by :func:`decode_utf8`."""
    return decode_utf8(read_bytes(root, relative))
