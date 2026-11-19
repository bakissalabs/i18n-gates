from __future__ import annotations

import errno
import os
import re
import sys
from typing import TYPE_CHECKING

import pytest

from i18n_gates import files
from i18n_gates.files import (
    FileReadError,
    MatchedFile,
    PatternError,
    decode_utf8,
    expand,
    placeholder_of,
    read_bytes,
    read_text,
    validate_pattern,
)

if TYPE_CHECKING:
    from pathlib import Path


def touch(root: Path, *relatives: str, content: bytes = b"{}") -> None:
    for relative in relatives:
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


def symlink(link: Path, target: Path, *, directory: bool = False) -> None:
    try:
        link.symlink_to(target, target_is_directory=directory)
    except OSError as error:
        pytest.skip(f"symbolic links need a privilege on this system: {error}")


def paths(matched: list[MatchedFile]) -> list[str]:
    return [file.path for file in matched]


# --- validate_pattern -----------------------------------------------------------------------


@pytest.mark.parametrize(
    "pattern",
    [
        "web/messages/{locale}.json",
        "locales/{locale}/common.json",
        "app/src/main/res/values{android}/strings.xml",
        "**/*.arb",
        "lib/**/intl_?.arb",
        "a[1]/b].json",
        "messages.json",
        "i18n/**",
    ],
)
def test_validate_pattern_accepts(pattern: str) -> None:
    assert validate_pattern(pattern) is None


@pytest.mark.parametrize(
    ("pattern", "message"),
    [
        ("", "the pattern is empty"),
        ("/etc/x.json", "the pattern must be relative to the project root"),
        ("C:/x.json", "the pattern must be relative to the project root"),
        ("c:\\x.json", "the pattern must be relative to the project root"),
        ("\\\\server\\share\\x.json", "the pattern must be relative to the project root"),
        ("web\\messages\\{locale}.json", "use '/' separators, not '\\'"),
        ("a//b.json", "the pattern has an empty path segment"),
        ("locales/", "the pattern has an empty path segment"),
        ("../x.json", "the pattern cannot hold a '..' segment"),
        ("a/./x.json", "the pattern cannot hold a '.' segment"),
        ("a/**b/x.json", "'**' must be a whole path segment"),
        ("a/***/x.json", "'**' must be a whole path segment"),
        ("{locale}/{locale}.json", "the pattern holds more than one placeholder"),
        ("res/values{android}/{locale}.xml", "the pattern holds more than one placeholder"),
        ("{lang}.json", "unknown placeholder {lang}: use {locale} or {android}"),
        ("{}.json", "unknown placeholder {}: use {locale} or {android}"),
        ("{locale.json", "the pattern has unbalanced braces"),
        ("locale}.json", "the pattern has unbalanced braces"),
        ("{{locale}}.json", "the pattern has unbalanced braces"),
        ("res/values{android}x/strings.xml", "{android} must end a folder name"),
        ("res/strings{android}", "{android} must end a folder name"),
    ],
)
def test_validate_pattern_rejects(pattern: str, message: str) -> None:
    error = validate_pattern(pattern)
    assert error is not None
    assert error.startswith(message)


@pytest.mark.parametrize(
    ("pattern", "placeholder"),
    [
        ("web/{locale}.json", "locale"),
        ("res/values{android}/strings.xml", "android"),
        ("web/en.json", None),
    ],
)
def test_placeholder_of(pattern: str, placeholder: str | None) -> None:
    assert placeholder_of(pattern) == placeholder


# --- expand ---------------------------------------------------------------------------------


def test_expand_rejects_an_invalid_pattern(tmp_path: Path) -> None:
    with pytest.raises(PatternError, match=re.escape("the pattern is empty")):
        expand(tmp_path, "")


def test_expand_locale_in_a_file_name(tmp_path: Path) -> None:
    touch(
        tmp_path,
        "web/messages/fr-FR.json",
        "web/messages/en.json",
        "web/messages/fr.backup.json",
        "web/messages/sub/de.json",
        "web/messages/de.yaml",
    )
    assert expand(tmp_path, "web/messages/{locale}.json") == [
        MatchedFile("web/messages/en.json", "en"),
        MatchedFile("web/messages/fr-FR.json", "fr-FR"),
    ]


def test_expand_locale_as_a_directory(tmp_path: Path) -> None:
    touch(tmp_path, "locales/pt_BR/common.json", "locales/en/common.json", "locales/en/x.json")
    assert expand(tmp_path, "locales/{locale}/common.json") == [
        MatchedFile("locales/en/common.json", "en"),
        MatchedFile("locales/pt_BR/common.json", "pt_BR"),
    ]


def test_expand_android_folders(tmp_path: Path) -> None:
    res = "app/src/main/res"
    touch(
        tmp_path,
        f"{res}/values/strings.xml",
        f"{res}/values-es-rMX/strings.xml",
        f"{res}/values-night/strings.xml",
        f"{res}/valuesx/strings.xml",
        f"{res}/values-/strings.xml",
        f"{res}/values-fr/colors.xml",
    )
    assert expand(tmp_path, f"{res}/values{{android}}/strings.xml") == [
        MatchedFile(f"{res}/values-es-rMX/strings.xml", "-es-rMX"),
        MatchedFile(f"{res}/values-night/strings.xml", "-night"),
        MatchedFile(f"{res}/values/strings.xml", ""),
    ]


def test_expand_without_placeholder(tmp_path: Path) -> None:
    touch(tmp_path, "i18n/messages.json", "i18n/other.json")
    assert expand(tmp_path, "i18n/messages.json") == [MatchedFile("i18n/messages.json", None)]


def test_expand_star_and_question_mark_stay_in_one_segment(tmp_path: Path) -> None:
    touch(tmp_path, "l10n/app_en.arb", "l10n/app_fr.arb", "l10n/app_.arb", "l10n/a/app_x.arb")
    assert paths(expand(tmp_path, "l10n/*.arb")) == [
        "l10n/app_.arb",
        "l10n/app_en.arb",
        "l10n/app_fr.arb",
    ]
    assert paths(expand(tmp_path, "l10n/app_??.arb")) == ["l10n/app_en.arb", "l10n/app_fr.arb"]
    assert paths(expand(tmp_path, "*/app_?.arb")) == []


def test_expand_double_star_at_the_start(tmp_path: Path) -> None:
    touch(tmp_path, "strings.xml", "a/strings.xml", "a/b/c/strings.xml", "a/b/other.xml")
    assert paths(expand(tmp_path, "**/strings.xml")) == [
        "a/b/c/strings.xml",
        "a/strings.xml",
        "strings.xml",
    ]


def test_expand_double_star_in_the_middle(tmp_path: Path) -> None:
    touch(tmp_path, "lib/en.arb", "lib/l10n/fr.arb", "lib/a/b/de.arb", "other/es.arb")
    assert paths(expand(tmp_path, "lib/**/*.arb")) == [
        "lib/a/b/de.arb",
        "lib/en.arb",
        "lib/l10n/fr.arb",
    ]


def test_expand_double_star_at_the_end(tmp_path: Path) -> None:
    touch(tmp_path, "i18n/en.json", "i18n/a/b/fr.json", "i18nx/de.json", "root.json")
    assert paths(expand(tmp_path, "i18n/**")) == ["i18n/a/b/fr.json", "i18n/en.json"]


def test_expand_does_not_descend_below_a_fixed_depth(tmp_path: Path) -> None:
    touch(tmp_path, "web/en.json", "web/deep/fr.json", "web/deep/deeper/de.json")
    assert paths(expand(tmp_path, "web/*.json")) == ["web/en.json"]
    assert paths(expand(tmp_path, "*/*.json")) == ["web/en.json"]


def test_expand_treats_brackets_literally(tmp_path: Path) -> None:
    touch(tmp_path, "a[1]/x.json", "a1/x.json")
    assert paths(expand(tmp_path, "a[1]/*.json")) == ["a[1]/x.json"]


def test_expand_sorts_by_path(tmp_path: Path) -> None:
    # Code point order, the same on every OS: uppercase first, then `-` < `.` < `/` < `_`.
    expected = ["C.json", "a-b.json", "a.json", "a/z.json", "a_b.json", "ab.json", "b.json"]
    touch(tmp_path, *(f"m/{name}" for name in reversed(expected)))
    assert paths(expand(tmp_path, "m/**/*.json")) == [f"m/{name}" for name in expected]


def test_expand_never_enters_git(tmp_path: Path) -> None:
    touch(tmp_path, ".git/en.json", "a/.git/fr.json", "a/de.json", "en.json")
    assert paths(expand(tmp_path, "**/*.json")) == ["a/de.json", "en.json"]
    assert paths(expand(tmp_path, ".git/*.json")) == []


def test_expand_missing_prefix_yields_nothing(tmp_path: Path) -> None:
    assert expand(tmp_path, "missing/dir/{locale}.json") == []
    assert expand(tmp_path / "no-root", "**/*.json") == []
    touch(tmp_path, "web")
    assert expand(tmp_path, "web/{locale}.json") == []


def test_expand_prefix_is_case_sensitive(tmp_path: Path) -> None:
    touch(tmp_path, "web/messages/en.json")
    assert expand(tmp_path, "Web/messages/{locale}.json") == []
    assert expand(tmp_path, "web/Messages/{locale}.json") == []
    assert expand(tmp_path, "web/messages/{locale}.JSON") == []


def test_expand_does_not_follow_directory_symlinks(tmp_path: Path) -> None:
    touch(tmp_path, "real/en.json")
    symlink(tmp_path / "linked", tmp_path / "real", directory=True)
    # A cycle that a walk following links would loop on.
    symlink(tmp_path / "real" / "loop", tmp_path / "real", directory=True)
    assert paths(expand(tmp_path, "**/*.json")) == ["real/en.json"]
    assert expand(tmp_path, "linked/{locale}.json") == []


def test_expand_lists_file_symlinks(tmp_path: Path) -> None:
    touch(tmp_path, "real/en.json")
    symlink(tmp_path / "real" / "fr.json", tmp_path / "real" / "en.json")
    assert paths(expand(tmp_path, "real/*.json")) == ["real/en.json", "real/fr.json"]


# --- read_bytes -----------------------------------------------------------------------------


def test_read_bytes(tmp_path: Path) -> None:
    touch(tmp_path, "a/en.json", content=b'{"k": "v"}')
    assert read_bytes(tmp_path, "a/en.json") == b'{"k": "v"}'


def test_read_bytes_follows_a_symlink_inside_the_root(tmp_path: Path) -> None:
    touch(tmp_path, "a/en.json", content=b"x")
    symlink(tmp_path / "b", tmp_path / "a", directory=True)
    assert read_bytes(tmp_path, "b/en.json") == b"x"


def expect_error(root: Path, relative: str, message: str) -> FileReadError:
    with pytest.raises(FileReadError) as caught:
        read_bytes(root, relative)
    assert str(caught.value) == message
    assert caught.value.message == message
    assert caught.value.line is None
    assert caught.value.column is None
    return caught.value


def test_read_bytes_missing_file(tmp_path: Path) -> None:
    expect_error(tmp_path, "missing.json", "file not found")


def test_read_bytes_directory(tmp_path: Path) -> None:
    (tmp_path / "dir").mkdir()
    expect_error(tmp_path, "dir", "is a directory, not a file")


def test_read_bytes_refuses_a_path_outside_the_root(tmp_path: Path) -> None:
    root = tmp_path / "project"
    touch(tmp_path, "outside.json", "project/placeholder")
    expect_error(root, "../outside.json", "resolves outside the project root")
    expect_error(root, str(tmp_path / "outside.json"), "resolves outside the project root")


def test_read_bytes_refuses_a_file_symlink_escaping_the_root(tmp_path: Path) -> None:
    root = tmp_path / "project"
    touch(tmp_path, "secret.txt", "project/placeholder")
    symlink(root / "en.json", tmp_path / "secret.txt")
    expect_error(root, "en.json", "resolves outside the project root")


def test_read_bytes_refuses_a_directory_symlink_escaping_the_root(tmp_path: Path) -> None:
    root = tmp_path / "project"
    touch(tmp_path, "elsewhere/en.json", "project/placeholder")
    symlink(root / "locales", tmp_path / "elsewhere", directory=True)
    expect_error(root, "locales/en.json", "resolves outside the project root")


def test_read_bytes_reports_a_symlink_loop(tmp_path: Path) -> None:
    symlink(tmp_path / "a.json", tmp_path / "b.json")
    symlink(tmp_path / "b.json", tmp_path / "a.json")
    with pytest.raises(FileReadError, match=r"^cannot read the file: ") as caught:
        read_bytes(tmp_path, "a.json")
    assert str(tmp_path) not in str(caught.value)


def test_read_bytes_size_limit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(files, "MAX_FILE_SIZE", 4)
    touch(tmp_path, "small.json", content=b"1234")
    touch(tmp_path, "big.json", content=b"12345")
    assert read_bytes(tmp_path, "small.json") == b"1234"
    expect_error(tmp_path, "big.json", "file is 5 bytes, over the 4-byte limit")


# The POSIX-only bodies sit in an `else` branch: after a bare `pytest.skip` under a platform
# check, mypy would flag the rest of the test as unreachable when it checks for Windows.
def test_read_bytes_refuses_a_fifo(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("Windows has no FIFO in the filesystem")
    else:
        os.mkfifo(tmp_path / "pipe")
        expect_error(tmp_path, "pipe", "is not a regular file")


def test_read_bytes_permission_denied(tmp_path: Path) -> None:
    if sys.platform == "win32":
        pytest.skip("POSIX permission bits do not deny reading on Windows")
    elif os.geteuid() == 0:
        pytest.skip("root reads any file")
    else:
        touch(tmp_path, "locked.json")
        (tmp_path / "locked.json").chmod(0)
        try:
            expect_error(tmp_path, "locked.json", "permission denied")
        finally:
            (tmp_path / "locked.json").chmod(0o600)


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (OSError(errno.EIO, "Input/output error"), "cannot read the file: Input/output error"),
        (OSError("no errno"), "cannot read the file: OSError"),
    ],
)
def test_read_bytes_other_os_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, error: OSError, message: str
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    touch(tmp_path, "en.json")
    monkeypatch.setattr("pathlib.Path.open", fail)
    caught = expect_error(tmp_path, "en.json", message)
    assert caught.__cause__ is error


# --- decode_utf8 ----------------------------------------------------------------------------


def test_decode_utf8() -> None:
    assert decode_utf8("héllo €😀".encode()) == "héllo €😀"
    assert decode_utf8(b"") == ""


def test_decode_utf8_strips_one_bom() -> None:
    bom = b"\xef\xbb\xbf"
    assert decode_utf8(bom + b"{}") == "{}"
    assert decode_utf8(bom + bom + b"{}") == "\ufeff{}"


@pytest.mark.parametrize("bom", [b"\xff\xfe", b"\xfe\xff"])
def test_decode_utf8_refuses_utf16(bom: bytes) -> None:
    with pytest.raises(FileReadError, match=r"^file is UTF-16; save it as UTF-8$") as caught:
        decode_utf8(bom + "{}".encode("utf-16-le"))
    assert caught.value.line is None


@pytest.mark.parametrize(
    ("data", "byte", "line", "column"),
    [
        (b"\xff", 0xFF, 1, 1),
        (b'{"k": "v\xfe"}', 0xFE, 1, 9),
        ("é€😀".encode() + b"\x80", 0x80, 1, 4),
        (b"a\nb\nc\xc3(", 0xC3, 3, 2),
        (b"a\r\nb\r\n  \xff", 0xFF, 3, 3),
        (b"a\rb\r\xff", 0xFF, 3, 1),
        (b"a\r\n\r\nx\xff", 0xFF, 3, 2),
        (b"\xef\xbb\xbfab\xff", 0xFF, 1, 3),
        (b"line\n  \xab", 0xAB, 2, 3),
        (b"ok \xe2\x82", 0xE2, 1, 4),
    ],
)
def test_decode_utf8_locates_the_first_invalid_byte(
    data: bytes, byte: int, line: int, column: int
) -> None:
    with pytest.raises(FileReadError) as caught:
        decode_utf8(data)
    assert str(caught.value) == f"invalid UTF-8 byte 0x{byte:02x}"
    assert (caught.value.line, caught.value.column) == (line, column)


def test_decode_utf8_error_in_the_middle_of_a_multibyte_line() -> None:
    data = "title: 日本語 ".encode() + b"\xe6\x97" + b" suite"
    with pytest.raises(FileReadError) as caught:
        decode_utf8(data)
    assert str(caught.value) == "invalid UTF-8 byte 0xe6"
    assert (caught.value.line, caught.value.column) == (1, 12)


def test_read_text(tmp_path: Path) -> None:
    touch(tmp_path, "en.json", content=b"\xef\xbb\xbf{}\r\n")
    assert read_text(tmp_path, "en.json") == "{}\r\n"
    touch(tmp_path, "bad.json", content=b"\xff")
    with pytest.raises(FileReadError, match="invalid UTF-8 byte 0xff"):
        read_text(tmp_path, "bad.json")
