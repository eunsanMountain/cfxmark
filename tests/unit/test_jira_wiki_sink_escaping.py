"""Markdown text reaches Jira wiki as text, never as Jira markup."""

from __future__ import annotations

import re

import pytest

import cfxmark
from cfxmark.ast import Image, InlineCode, Link, Paragraph
from cfxmark.exceptions import ConversionError

MACRO = "{panel}x{panel}"


def _wiki(markdown: str) -> cfxmark.ConversionResult:
    return cfxmark.to_jira_wiki(markdown, input_format="markdown", heading_promotion="jira")


def _live_macro(wiki: str) -> bool:
    return re.search(r"(?<!\\)\{panel\}", wiki) is not None


def test_inline_code_cannot_close_its_monospace_run() -> None:
    result = _wiki(f"a `x}}}} {MACRO} {{{{y` b")

    assert not _live_macro(result.jira_wiki or "")
    assert result.warnings


def test_inline_code_without_braces_stays_monospace() -> None:
    """Control."""

    assert _wiki("a `x{y}` b").jira_wiki == "a {{x{y}}} b\n"


def test_code_body_with_a_closing_code_tag_is_refused() -> None:
    with pytest.raises(ConversionError):
        _wiki("```\nfoo {code} bar\n```")
    with pytest.raises(ConversionError):
        _wiki("```\nfoo {CODE} bar\n```")


def test_code_language_outside_the_allowlist_is_dropped() -> None:
    result = _wiki("~~~x}" + MACRO + "{code:y\ncode\n~~~")
    wiki = result.jira_wiki or ""

    assert wiki.startswith("{code}\n")
    assert not _live_macro(wiki)
    assert any("language" in warning for warning in result.warnings)


def test_code_language_map_value_is_checked_too() -> None:
    result = cfxmark.to_jira_wiki("```ts\ncode\n```", input_format="markdown", code_language_map={"ts": "x}" + MACRO})

    assert (result.jira_wiki or "").startswith("{code}\n")


def test_link_url_cannot_close_the_link() -> None:
    url = "http://example.invalid/a]" + MACRO + "[b|c{d}"
    wiki = _wiki(f"[a](<{url}>)").jira_wiki or ""

    assert not _live_macro(wiki)
    paragraph = cfxmark.from_jira_wiki(wiki).document.children[0]  # type: ignore[union-attr]
    assert isinstance(paragraph, Paragraph)
    links = [node for node in paragraph.children if isinstance(node, Link)]
    assert len(links) == 1


@pytest.mark.parametrize("line", ["h1. title", "h6. title", "bq. quote"])
@pytest.mark.parametrize("prefix", ["", "first\\\n"])
def test_text_at_a_line_start_is_not_a_block_marker(line: str, prefix: str) -> None:
    wiki = _wiki(prefix + line).jira_wiki or ""

    assert not any(re.match(r"^(h[1-6]|bq)\.\s", item) for item in wiki.splitlines())
    blocks = cfxmark.from_jira_wiki(wiki).document.children  # type: ignore[union-attr]
    assert all(isinstance(block, Paragraph) for block in blocks)


def test_text_cannot_open_an_image() -> None:
    wiki = _wiki("see !https://example.invalid/track.png! here").jira_wiki or ""

    paragraph = cfxmark.from_jira_wiki(wiki).document.children[0]  # type: ignore[union-attr]
    assert isinstance(paragraph, Paragraph)
    assert not any(isinstance(node, Image) for node in paragraph.children)


def test_sentence_punctuation_is_left_alone() -> None:
    """Control: an exclamation mark before a space or at the end stays plain."""

    assert _wiki("Hello! World!").jira_wiki == "Hello! World!\n"


def test_real_markup_still_renders() -> None:
    """Control: headings, images and inline code written in Markdown still map."""

    wiki = _wiki("# Title\n\n![a](https://example.invalid/i.png) `c`").jira_wiki or ""

    assert wiki.startswith("h1. Title\n")
    blocks = cfxmark.from_jira_wiki(wiki).document.children  # type: ignore[union-attr]
    assert isinstance(blocks[1], Paragraph)
    assert any(isinstance(node, Image) for node in blocks[1].children)
    assert any(isinstance(node, InlineCode) for node in blocks[1].children)
