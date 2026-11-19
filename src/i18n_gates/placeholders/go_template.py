"""Go text/template actions: ``{{.Name}}``, ``{{if .Grace}}`` … ``{{end}}``.

Translations compare action by action, not field by field: ``{{if .Grace}}`` and its
``{{end}}`` count as much as ``{{.Month}}``, since a lost ``{{end}}`` stops the whole message
from rendering. Actions are read the way Go lexes them: trim markers ``{{- `` and `` -}}``,
quoted, raw and character literals (a ``}}`` inside one does not close the action), and
comments, which are not placeholders. The token of an action is its body without trim markers,
with whitespace runs outside literals collapsed to one space: ``{{ .Name }}``,
``{{- .Name -}}`` and ``{{.Name}}`` share the token ``{{.Name}}``.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from i18n_gates.placeholders import Parsed, Placeholder, SyntaxIssue

RULE = "I104"

# Go's isSpace: the only characters a trim marker accepts and an action skips.
_SPACES = frozenset(" \t\r\n")
_QUOTES = frozenset("\"'`")
_QUOTE = re.compile("[\"'`]")
# A run of whitespace in an action body, which its token writes as one space.
_SPACE_RUN = re.compile(r"[ \t\r\n]+")
_WORD = re.compile(r"\w+")
# Each stretch of a value that the lexer reads as one action, or as actions that end at the
# same ``}}``: from a ``{{`` to the next ``}}``, or to the end when none follows.
_ACTION_SPAN = re.compile(r"\{\{.*?(?:\}\}|\Z)", re.DOTALL)
_OPENERS = frozenset({"if", "range", "with", "block", "define"})
# {{block}} and {{define}} start a template of their own: an enclosing {{range}} does not
# reach into them, and they take no {{else}}.
_DEFINITIONS = frozenset({"block", "define"})
_ELSE_HOSTS = frozenset({"if", "range", "with"})
# {{else if}} continues an {{if}} and {{else with}} a {{with}}, under the same {{end}}.
_CHAINED = frozenset({"if", "with"})
# What a value without any action reads as: most values of a catalog.
_TEXT = Parsed(())


def specifiers(text: str) -> list[str]:
    """What :func:`parse` reads in a value: its actions as written, in order.

    Two values with the same actions have the same placeholders, offsets aside, and the same
    issues, wording and offsets aside. A literal or a comment may hide a ``}}`` from the lexer,
    so a value with a quote or a ``/*`` is its own key: the whole text, after an empty item
    that no action list starts with.
    """
    if _QUOTE.search(text) or "/*" in text:
        return ["", text]
    return _ACTION_SPAN.findall(text)


def parse(text: str) -> Parsed:
    """Read the actions of a Go template value and the defects of its structure."""
    if "{{" not in text:
        return _TEXT
    reader = _Reader(text)
    reader.read()
    issues = reader.issues + _structure(reader.actions)
    issues.sort(key=lambda issue: issue.offset)
    return Parsed(tuple(placeholder for placeholder, _ in reader.actions), tuple(issues))


def _issue(message: str, offset: int) -> SyntaxIssue:
    return SyntaxIssue(RULE, f"Go template: {message}", offset)


def _where(text: str, offset: int) -> str:
    """The column of ``offset``, and its line once the value spans several."""
    line = text.count("\n", 0, offset)
    column = offset - text.rfind("\n", 0, offset)
    return f"column {column}" if line == 0 else f"line {line + 1}, column {column}"


def _keyword(token: str) -> str:
    """The leading word of an action body, which names its keyword if it has one."""
    word = _WORD.match(token)
    return word.group() if word else ""


class _Reader:
    """Lexes the actions of a value, keeping each with its normalised body."""

    def __init__(self, text: str) -> None:
        self.text = text
        self.actions: list[tuple[Placeholder, str]] = []
        self.issues: list[SyntaxIssue] = []

    def read(self) -> None:
        position = 0
        while (start := self.text.find("{{", position)) >= 0:
            position = self._action(start)

    def _action(self, start: int) -> int:
        """Read the action opened at ``start``; return where reading resumes."""
        text = self.text
        body = start + 2
        if text[body : body + 1] == "-" and text[body + 1 : body + 2] in _SPACES:
            body += 2
        if text.startswith("/*", body):
            return self._comment(start, body)
        plain = self._plain(start, body)
        if plain is not None:
            return plain
        parts: list[str] = []
        position = body
        while not text.startswith("}}", position):
            # A { is never valid inside an action: a second {{ means the first one lost its }}.
            if position == len(text) or text.startswith("{{", position):
                self.issues.append(
                    _issue(f"{{{{ opened at {_where(text, start)} is never closed", start)
                )
                return position
            char = text[position]
            if char in _QUOTES:
                end = self._literal(position)
                if end is None:
                    return position + 1
                parts.append(text[position:end])
                position = end
            elif char in _SPACES:
                parts.append(" ")
                while position < len(text) and text[position] in _SPACES:
                    position += 1
            else:
                parts.append(char)
                position += 1
        # The space before a right trim marker may be the one that ended the left marker.
        if position > body and text[position - 1] == "-" and text[position - 2] in _SPACES:
            parts.pop()
        return self._add(start, position, "".join(parts).strip(" "))

    def _plain(self, start: int, body: int) -> int | None:
        """Read an action without a literal, as most are; ``None`` for any other one.

        Without a quote and without another ``{{`` before its first ``}}``, an action is as
        plain as ``{{.Name}}``: its body needs no character-by-character reading.
        """
        text = self.text
        close = text.find("}}", body)
        if close < 0:
            return None
        inner = text[body:close]
        if _QUOTE.search(inner) or "{{" in inner:
            return None
        if close > body and inner[-1] == "-" and text[close - 2] in _SPACES:
            inner = inner[:-1]
        return self._add(start, close, _SPACE_RUN.sub(" ", inner).strip(" "))

    def _add(self, start: int, end: int, token: str) -> int:
        """Keep the action from ``start`` to the ``}}`` at ``end``; return the index past it."""
        text = self.text
        written = text[start : end + 2]
        if token:
            self.actions.append((Placeholder(f"{{{{{token}}}}}", written, start), token))
        else:
            self.issues.append(_issue(f"empty action {written} at {_where(text, start)}", start))
        return end + 2

    def _literal(self, start: int) -> int | None:
        """Read the literal opened at ``start``; return the index past it, None if unclosed."""
        text = self.text
        quote = text[start]
        if quote == "`":
            end = text.find("`", start + 1)
            if end >= 0:
                return end + 1
            kind = "raw string"
        else:
            # Quoted strings and character constants end at the line, like in Go.
            position = start + 1
            while position < len(text) and text[position] != "\n":
                char = text[position]
                if char == quote:
                    return position + 1
                position += 2 if char == "\\" and text[position + 1 : position + 2] != "\n" else 1
            kind = "quoted string" if quote == '"' else "character constant"
        self.issues.append(_issue(f"{kind} opened at {_where(text, start)} is never closed", start))
        return None

    def _comment(self, start: int, body: int) -> int:
        """Read the comment opened at ``start``; return where reading resumes."""
        text = self.text
        end = text.find("*/", body + 2)
        if end < 0:
            self.issues.append(
                _issue(f"comment opened at {_where(text, start)} is never closed", start)
            )
            return len(text)
        after = end + 2
        if text.startswith("}}", after):
            return after + 2
        if text[after : after + 1] in _SPACES and text.startswith("-}}", after + 1):
            return after + 4
        self.issues.append(
            _issue(f"comment opened at {_where(text, start)} does not end right before }}}}", start)
        )
        return after


@dataclass(slots=True)
class _Frame:
    """An action awaiting its ``{{end}}``."""

    keyword: str
    text: str
    offset: int
    final_else: bool = False


def _structure(actions: list[tuple[Placeholder, str]]) -> list[SyntaxIssue]:
    """The actions that open, continue or close a block out of place."""
    issues: list[SyntaxIssue] = []
    stack: list[_Frame] = []
    for placeholder, token in actions:
        keyword = _keyword(token)
        message: str | None = None
        if keyword in _OPENERS:
            if keyword == "define" and stack:
                message = (
                    f"{placeholder.text} must be at the top level, not inside {stack[-1].text}"
                )
            stack.append(_Frame(keyword, placeholder.text, placeholder.offset))
        elif keyword == "end":
            if stack:
                stack.pop()
            else:
                message = (
                    f"{placeholder.text} closes no {{{{if}}}}, {{{{range}}}}, {{{{with}}}}, "
                    "{{block}} or {{define}}"
                )
        elif keyword == "else":
            message = _continue(stack, placeholder.text, token)
        elif keyword in {"break", "continue"} and not _in_range(stack):
            message = f"{placeholder.text} is outside any {{{{range}}}}"
        if message is not None:
            issues.append(_issue(message, placeholder.offset))
    issues.extend(_issue(f"{frame.text} has no {{{{end}}}}", frame.offset) for frame in stack)
    return issues


def _continue(stack: list[_Frame], text: str, token: str) -> str | None:
    """Continue the innermost block with an ``{{else}}``; the defect if it cannot."""
    if not stack:
        return f"{text} is outside any {{{{if}}}}, {{{{range}}}} or {{{{with}}}}"
    frame = stack[-1]
    chained = _keyword(token.removeprefix("else").lstrip(" "))
    hosts = {chained} if chained in _CHAINED else _ELSE_HOSTS
    if frame.keyword not in hosts:
        return f"{text} cannot continue {frame.text}"
    if frame.final_else:
        return f"{text} cannot follow the final {{{{else}}}} of {frame.text}"
    frame.final_else = chained not in _CHAINED
    return None


def _in_range(stack: list[_Frame]) -> bool:
    """Whether ``{{break}}`` and ``{{continue}}`` have a loop to act on."""
    for frame in reversed(stack):
        if frame.keyword == "range":
            return True
        if frame.keyword in _DEFINITIONS:
            return False
    return False
