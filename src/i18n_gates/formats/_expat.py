"""What the XML readers (Android resources, property lists) share about expat."""

from __future__ import annotations

import codecs
from xml.parsers import expat

#: The byte order marks expat accepts, and counts as a character of the first line.
BOMS = (codecs.BOM_UTF8, codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)


def at_end_tag(parser: expat.XMLParserType, data: bytes) -> bool:
    """Whether ``parser``, in an end handler, stands at an end tag written after a start tag.

    It does for ``<string></string>``: where the text of the element would start. For an
    empty-element tag ``<string/>`` it stands past the tag, and there is no place for a text.
    A file in an encoding other than UTF-8 is read as the latter.
    """
    index = parser.CurrentByteIndex
    return data.startswith(b"</", index) and not data.endswith(b"/>", 0, index)
