"""Plain storage text stays text after a round trip through Markdown.

Text that spells cfxmark's own Markdown extensions (directive fences, inline
macros, alignment markers) and text written with HTML5 entity names that
expand to markup characters must come back as the same text.
"""

from __future__ import annotations

import dataclasses

import pytest

import cfxmark
from cfxmark.ast import Link, Paragraph, Text
from cfxmark.parsers.cfx import _parse_fragment_to_element, parse_cfx

LEGACY = cfxmark.ConversionOptions(profile="legacy")
EDITABLE = cfxmark.ConversionOptions(profile="editable")

TEXT_SAMPLES = {
    "directive-open": '<p>::: jira server="S" jqlQuery="project = A"</p><p>:::</p>',
    "directive-indented": "<p>a<br/>  ::: info</p><p>b</p>",
    "directive-close-in-body": (
        '<ac:structured-macro ac:name="info"><ac:rich-text-body><p>a</p><p>:::</p><p>b</p>'
        "</ac:rich-text-body></ac:structured-macro>"
    ),
    "inline-directive": '<p>see {{jira key="K-1"}} here</p>',
    "align-marker-alone": "<p>{cfxalign=center}</p>",
    "align-marker-trailing": "<p>text {CFXALIGN=right}</p>",
    "entity-markup": (
        '<p>a &LT;ac:structured-macro ac:name="widget-x"&GT;&LT;/ac:structured-macro&GT; &AMP;amp; b</p>'
    ),
}


def _macros(xhtml: str) -> list[str]:
    root = _parse_fragment_to_element(xhtml)
    return [
        str(element.tag)
        for element in root.iter()
        if isinstance(element.tag, str) and "structured-macro" in element.tag
    ]


def _expected(storage: str) -> str:
    return cfxmark.canonicalize_cfx(storage.replace("&LT;", "&lt;").replace("&GT;", "&gt;").replace("&AMP;", "&amp;"))


@pytest.mark.parametrize("options", [LEGACY, EDITABLE], ids=["legacy", "editable"])
@pytest.mark.parametrize("storage", TEXT_SAMPLES.values(), ids=TEXT_SAMPLES.keys())
def test_string_round_trip_keeps_text(storage: str, options: cfxmark.ConversionOptions) -> None:
    markdown = cfxmark.to_md(storage, options=options).markdown or ""

    back = cfxmark.to_cfx(markdown, options=options, trust_opaque=True).xhtml or ""

    assert len(_macros(back)) == len(_macros(storage))
    assert cfxmark.canonicalize_cfx(back) == _expected(storage)


@pytest.mark.parametrize("storage", TEXT_SAMPLES.values(), ids=TEXT_SAMPLES.keys())
def test_managed_round_trip_keeps_text(storage: str) -> None:
    pulled = cfxmark.to_md_artifact(storage, options=EDITABLE)
    base = dataclasses.replace(pulled, protected_regions=(), remote_subtrees=())

    candidate = cfxmark.to_cfx_artifact(
        base.markdown,
        presentation=base.presentation,
        base_artifact=base,
        splice_source=storage,
        options=EDITABLE,
    )

    assert len(_macros(candidate.xhtml)) == len(_macros(storage))


def test_entity_names_that_expand_to_markup_characters_stay_text() -> None:
    document, _warnings = parse_cfx(
        '<p>a &LT;b&GT; &nvlt; &AMP;lt;</p><p><a href="https://e.invalid/x&QUOT; title=&QUOT;y">t</a></p>'
    )

    first, second = document.children
    assert isinstance(first, Paragraph) and isinstance(second, Paragraph)
    assert (
        "".join(node.content for node in first.children if isinstance(node, Text)) == "a <b> <" + chr(0x20D2) + " &lt;"
    )
    link = second.children[0]
    assert isinstance(link, Link)
    assert link.url == 'https://e.invalid/x" title="y'
    assert link.title is None


def test_other_entity_names_still_decode() -> None:
    """Control."""

    document, _warnings = parse_cfx("<p>a&nbsp;b&ndash;c&rarr;d</p>")

    paragraph = document.children[0]
    assert isinstance(paragraph, Paragraph)
    assert "".join(node.content for node in paragraph.children if isinstance(node, Text)) == "a b–c→d"
