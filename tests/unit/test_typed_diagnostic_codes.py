"""Diagnostic codes come from the producer, never from message wording."""

from __future__ import annotations

import pytest

import cfxmark
from cfxmark.diagnostics import diagnostics_from_messages

LEGACY = cfxmark.ConversionOptions(profile="legacy")
EDITABLE = cfxmark.ConversionOptions(profile="editable")


@pytest.mark.parametrize(
    "text",
    [
        "XML comments and processing instructions are not represented in Markdown",
        "HTML comment dropped",
        "inline HTML tag <x> dropped — no equivalent in Confluence",
    ],
)
def test_message_text_alone_carries_no_code(text: str) -> None:
    """A plain string that happens to equal a producer message is only a note."""

    (diagnostic,) = diagnostics_from_messages(warnings=(), losses=(text,), source="s")

    assert diagnostic.code == "conversion-note"
    assert not diagnostic.blocking


def test_rewording_a_producer_message_keeps_its_code_and_severity() -> None:
    from cfxmark.diagnostics import diagnostic_message

    original = diagnostic_message("xml-comment-dropped", "XML comments are not represented")
    reworded = diagnostic_message("xml-comment-dropped", "Comments were removed.")

    first, second = diagnostics_from_messages(warnings=(), losses=(original, reworded), source="s")

    assert (first.code, first.category, first.severity) == (second.code, second.category, second.severity)
    assert first.code == "xml-comment-dropped"
    assert first.blocking


def test_unknown_producer_code_is_refused() -> None:
    from cfxmark.diagnostics import diagnostic_message

    with pytest.raises(KeyError):
        diagnostic_message("no-such-code", "text")


PRODUCERS = [
    ("to_md", "<p>a</p><!-- c --><p>b</p>", LEGACY, "xml-comment-dropped"),
    (
        "to_md",
        '<ac:layout><ac:layout-section ac:type="single"><ac:layout-cell><p>a</p></ac:layout-cell></ac:layout-section></ac:layout>',
        LEGACY,
        "layout-flattened",
    ),
    ("to_md", "<table><tbody><tr><td>a</td></tr></tbody></table>", EDITABLE, "body-only-table-header-synthesized"),
    ("to_md", '<p><ac:emoticon ac:name="smile"/></p>', LEGACY, "emoticon-to-unicode"),
    ("to_md", '<p><span data-x="1">x</span></p>', LEGACY, "html-tag-stripped"),
    (
        "to_md",
        '<table><tbody><tr><td style="background-color: notacolor(1)">a</td></tr></tbody></table>',
        LEGACY,
        "table-cell-background-invalid",
    ),
    (
        "to_md",
        '<ac:structured-macro ac:name="x-unknown"><ac:rich-text-body><p>a</p></ac:rich-text-body></ac:structured-macro>',
        EDITABLE,
        "unsupported-confluence-content",
    ),
    ("to_md", '<p><ac:image><ri:attachment ri:filename="../x.png"/></ac:image></p>', LEGACY, "attachment-path-unsafe"),
    ("to_cfx", "a\n\n<!-- c -->\n\nb", LEGACY, "html-comment-dropped"),
    ("to_cfx", "a <foo>b</foo>", LEGACY, "html-tag-stripped"),
    ("to_cfx", "[a](vbscript:x)", LEGACY, "url-scheme-disallowed"),
    ("to_cfx", "![a](../x.png)", LEGACY, "attachment-path-unsafe"),
]


@pytest.mark.parametrize(("entry", "source", "options", "code"), PRODUCERS)
def test_producers_emit_typed_codes(entry: str, source: str, options: cfxmark.ConversionOptions, code: str) -> None:
    """Control: each producer still yields its code end to end."""

    result = getattr(cfxmark, entry)(source, options=options)
    codes = {item.code for item in result.diagnostics}

    assert code in codes
    assert all(item.blocking for item in result.diagnostics if item.code == code)
