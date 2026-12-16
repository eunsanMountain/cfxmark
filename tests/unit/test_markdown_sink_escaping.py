"""Storage values reach Markdown as data, never as Markdown structure.

Each test puts text into one storage value that cfxmark writes into Markdown
(a code language, a macro parameter, an inline label, a heading, a color, a
macro name) and checks that the round trip gives back the same storage and
that no new element appears.
"""

from __future__ import annotations

import dataclasses
import re
from xml.sax.saxutils import escape

import pytest

import cfxmark
from cfxmark.opaque import opaque_id_for, serialize_opaque
from cfxmark.parsers.cfx import _parse_fragment_to_element
from cfxmark.xml_ns import ac_attr

LEGACY = cfxmark.ConversionOptions(profile="legacy")
EDITABLE = cfxmark.ConversionOptions(profile="editable")

FOREIGN = (
    '<ac:structured-macro ac:name="widget-x"><ac:plain-text-body>'
    "<![CDATA[payload]]></ac:plain-text-body></ac:structured-macro>"
)
BLOCK = serialize_opaque(FOREIGN, opaque_id_for(FOREIGN))


def _live_macros(xhtml: str, name: str) -> int:
    root = _parse_fragment_to_element(xhtml)
    return sum(
        1
        for element in root.iter()
        if isinstance(element.tag, str)
        and element.tag.endswith("}structured-macro")
        and element.get(ac_attr("name")) == name
    )


def _headings(xhtml: str) -> int:
    root = _parse_fragment_to_element(xhtml)
    return sum(1 for element in root.iter() if isinstance(element.tag, str) and element.tag == "h1")


def _code_macro(language: str, body: str = "x") -> str:
    return (
        '<ac:structured-macro ac:name="code"><ac:parameter ac:name="language">'
        f"{escape(language)}</ac:parameter><ac:plain-text-body><![CDATA[{body}]]></ac:plain-text-body>"
        "</ac:structured-macro>"
    )


CODE_LANGUAGE_NEWLINE = _code_macro("text\n```\n\n" + BLOCK + "\n\n```text")
CODE_LANGUAGE_BACKTICK = _code_macro("a`b", "<h1>not a heading</h1>")
PRE_LANGUAGE = '<pre><code class="language-a`b">x\n# y</code></pre>'
DIRECTIVE_PARAMETER = (
    '<ac:structured-macro ac:name="info"><ac:parameter ac:name="title">'
    f"{escape('t' + chr(10) * 2 + BLOCK)}</ac:parameter>"
    "<ac:rich-text-body><p>see</p></ac:rich-text-body></ac:structured-macro>"
)
INLINE_DIRECTIVE_PARAMETER = (
    '<p>a <ac:structured-macro ac:name="jira"><ac:parameter ac:name="key">'
    f"{escape('K-1' + chr(10) * 2 + BLOCK)}</ac:parameter></ac:structured-macro> b</p>"
)
INLINE_LABEL = f'<p>x <time datetime="2026-01-01">x\n\n{escape(BLOCK)}</time></p>'
HEADING = "<h2>a\n\n# second</h2>"

SAMPLES = {
    "code-language-newline": CODE_LANGUAGE_NEWLINE,
    "code-language-backtick": CODE_LANGUAGE_BACKTICK,
    "pre-language": PRE_LANGUAGE,
    "directive-parameter": DIRECTIVE_PARAMETER,
    "inline-directive-parameter": INLINE_DIRECTIVE_PARAMETER,
    "inline-label": INLINE_LABEL,
    "heading": HEADING,
}


@pytest.mark.parametrize("storage", SAMPLES.values(), ids=SAMPLES.keys())
def test_legacy_string_round_trip_is_exact(storage: str) -> None:
    markdown = cfxmark.to_md(storage, options=LEGACY).markdown or ""

    back = cfxmark.to_cfx(markdown, options=LEGACY, trust_opaque=True).xhtml or ""

    assert _live_macros(back, "widget-x") == 0
    assert _headings(back) == 0
    assert cfxmark.canonicalize_cfx(back) == cfxmark.canonicalize_cfx(storage)


@pytest.mark.parametrize("options", [LEGACY, EDITABLE], ids=["legacy", "editable"])
@pytest.mark.parametrize("storage", SAMPLES.values(), ids=SAMPLES.keys())
def test_managed_round_trip_adds_nothing(storage: str, options: cfxmark.ConversionOptions) -> None:
    pulled = cfxmark.to_md_artifact(storage, options=options)
    for base in (pulled, dataclasses.replace(pulled, protected_regions=(), remote_subtrees=())):
        candidate = cfxmark.to_cfx_artifact(
            base.markdown,
            presentation=base.presentation,
            base_artifact=base,
            splice_source=storage,
            options=options,
        )

        assert _live_macros(candidate.xhtml, "widget-x") == 0
        assert _headings(candidate.xhtml) == 0
        if candidate.push_safe:
            assert cfxmark.canonicalize_cfx(candidate.xhtml) == cfxmark.canonicalize_cfx(storage)


def test_heading_stays_one_line() -> None:
    markdown = cfxmark.to_md(HEADING, options=LEGACY).markdown or ""

    assert [line for line in markdown.splitlines() if line.strip()] == [markdown.strip()]


def test_jira_code_language_outside_the_allowlist_is_dropped_with_a_warning() -> None:
    result = cfxmark.from_jira_wiki("{code:a`b}\n" + BLOCK + "\n{code}\n")
    markdown = result.markdown or ""

    back = cfxmark.to_cfx(markdown, trust_opaque=True).xhtml or ""

    assert _live_macros(back, "widget-x") == 0
    assert _live_macros(back, "code") == 1
    assert any("language" in warning for warning in result.warnings)


def test_inline_label_text_is_escaped() -> None:
    storage = '<p>see <ac:link><ri:page ri:content-title="T &lt;!-- note --&gt; [z]"/></ac:link> end</p>'

    markdown = cfxmark.to_md(storage, options=LEGACY).markdown or ""
    back = cfxmark.to_cfx(markdown, options=LEGACY, trust_opaque=True).xhtml or ""

    body = markdown.split("<!-- cfxmark:payloads -->")[0]
    assert re.search(r"(?<!\\)<!-- note", body) is None
    assert cfxmark.canonicalize_cfx(back) == cfxmark.canonicalize_cfx(storage)


@pytest.mark.parametrize("options", [LEGACY, EDITABLE], ids=["legacy", "editable"])
def test_invalid_color_is_not_written_into_markdown(options: cfxmark.ConversionOptions) -> None:
    storage = '<p><span style="color: red&gt;&lt;!-- note --&gt;&lt;b">x</span></p>'

    result = cfxmark.to_md(storage, options=options)

    assert "<!-- note" not in (result.markdown or "")
    assert "<b" not in (result.markdown or "")
    assert result.push_safe is False


def test_valid_colors_still_round_trip() -> None:
    """Control: ordinary color forms keep their exact value."""

    for color in ("#ff0000", "rgb(255, 0, 0)", "red", "var(--ds-text-accent-red, #ae2a19)"):
        storage = f'<p><span style="color: {color}">x</span></p>'
        markdown = cfxmark.to_md(storage, options=LEGACY).markdown or ""
        back = cfxmark.to_cfx(markdown, options=LEGACY).xhtml or ""
        assert cfxmark.canonicalize_cfx(back) == cfxmark.canonicalize_cfx(storage), color


def test_unsupported_marker_names_only_a_plain_macro_name() -> None:
    storage = (
        '<ac:structured-macro ac:name="two words: note --&gt;"><ac:rich-text-body><p>x</p>'
        "</ac:rich-text-body></ac:structured-macro>"
        '<ac:structured-macro ac:name="drawio-2"><ac:rich-text-body><p>x</p>'
        "</ac:rich-text-body></ac:structured-macro>"
    )

    markdown = cfxmark.to_md(storage, options=EDITABLE).markdown or ""

    markers = re.findall(r"<!-- cfxmark:unsupported[^\n]*?-->", markdown)
    assert len(markers) == 2
    assert "macro=" not in markers[0]
    assert 'macro="drawio-2"' in markers[1]
    assert "two words" not in markdown
