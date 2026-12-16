"""Preserved XML cannot end its own opaque frame early.

An opaque block is framed by a fence and an end sentinel, and a payload entry
by an HTML comment. XML text that contains those terminators (inside CDATA or
an XML comment) must round-trip as data, never as Markdown structure.
"""

from __future__ import annotations

import dataclasses

import pytest

import cfxmark
from cfxmark.opaque import (
    find_opaque_blocks,
    opaque_id_for,
    parse_payloads,
    serialize_opaque,
    serialize_payloads,
)

LEGACY = cfxmark.ConversionOptions(profile="legacy")

TAIL = "\n\n# Heading from data\n\n[x](https://example.invalid/)\n\n"
PAYLOAD_BREAK = "-->\n<!-- /cfxmark:payloads -->" + TAIL + "<!-- cfxmark:payloads -->\n<!-- zz\n"
BLOCK_BREAK = "line\n```\n<!-- /cfxmark:opaque -->" + TAIL
BLOCK_TILDE_BREAK = "line\n~~~\n" + TAIL

INLINE_STORAGE = f"<p>t <ac:foo-unknown><![CDATA[{PAYLOAD_BREAK}]]></ac:foo-unknown> end</p>"
BLOCK_STORAGE = (
    '<ac:structured-macro ac:name="custom-thing"><ac:plain-text-body>'
    f"<![CDATA[{BLOCK_BREAK}]]></ac:plain-text-body></ac:structured-macro>"
)
COMMENT_STORAGE = (
    '<ac:structured-macro ac:name="custom-thing"><ac:rich-text-body><p>a</p>'
    "<!-- note --><p>b</p></ac:rich-text-body></ac:structured-macro>"
)


@pytest.mark.parametrize("storage", [INLINE_STORAGE, BLOCK_STORAGE])
def test_string_round_trip_keeps_preserved_xml_as_data(storage: str) -> None:
    markdown = cfxmark.to_md(storage, options=LEGACY).markdown or ""

    result = cfxmark.to_cfx(markdown, options=LEGACY, trust_opaque=True)

    assert "<h1>" not in (result.xhtml or "")
    assert cfxmark.canonicalize_cfx(result.xhtml or "") == cfxmark.canonicalize_cfx(storage)


@pytest.mark.parametrize("storage", [INLINE_STORAGE, BLOCK_STORAGE, COMMENT_STORAGE])
def test_managed_round_trip_keeps_preserved_xml_byte_for_byte(storage: str) -> None:
    pulled = cfxmark.to_md_artifact(storage, options=LEGACY)
    base = dataclasses.replace(pulled, protected_regions=(), remote_subtrees=())

    candidate = cfxmark.to_cfx_artifact(
        base.markdown,
        presentation=base.presentation,
        base_artifact=base,
        splice_source=storage,
        options=LEGACY,
    )

    assert "<h1>" not in candidate.xhtml
    assert candidate.xhtml == storage


@pytest.mark.parametrize("body", [BLOCK_BREAK, BLOCK_TILDE_BREAK, "a\n> ```\nb", "<!-- cfxmark:payloads -->"])
def test_block_serialization_cannot_be_closed_by_its_body(body: str) -> None:
    raw = f"<x><![CDATA[{body}]]></x>"
    markdown = "before\n\n" + serialize_opaque(raw, opaque_id_for(raw)) + "\n\nafter\n"

    matches = find_opaque_blocks(markdown)

    assert [match.raw_xml for match in matches] == [raw]
    assert markdown[matches[0].end :] == "\n\nafter\n"


@pytest.mark.parametrize("body", ["a --> b", PAYLOAD_BREAK, "<!-- c -->"])
def test_payload_serialization_cannot_be_closed_by_its_body(body: str) -> None:
    raw = f"<x><![CDATA[{body}]]></x>"
    ident = opaque_id_for(raw)
    markdown = f"see [x](cfx:{ident})\n\n" + serialize_payloads({ident: raw}) + "\n"

    assert parse_payloads(markdown) == {ident: raw}
    assert "Heading from data" not in markdown.split("<!-- /cfxmark:payloads -->")[-1]


def test_plain_bodies_keep_the_readable_format() -> None:
    """Control: ordinary XML stays human-readable in the Markdown file."""

    raw = '<ac:structured-macro ac:name="x"><ac:parameter ac:name="k">v</ac:parameter></ac:structured-macro>'
    ident = opaque_id_for(raw)

    assert raw in serialize_opaque(raw, ident)
    assert raw in serialize_payloads({ident: raw})
