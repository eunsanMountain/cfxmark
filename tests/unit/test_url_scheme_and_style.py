"""Link and image targets use an allowed scheme; colors are one CSS color."""

from __future__ import annotations

import pytest

import cfxmark
from cfxmark.parsers.cfx import _parse_fragment_to_element

CODE = "url-scheme-disallowed"

DISALLOWED = [
    "[x](javascript:void(0))",
    "[x](JaVaScRiPt:void(0))",
    "[x](java&#9;script:void(0))",
    "[x](%20javascript:void(0))".replace("%20", " "),
    "[x](data:text/html;base64,AAAA)",
    "[x](vbscript:msgbox)",
    "[x](file:///etc/hosts)",
    "<javascript:void(0)>",
    "![i](javascript:void(0))",
    "![i](data:image/png;base64,AA==)",
]
ALLOWED = [
    "[x](https://example.invalid/a)",
    "[x](http://example.invalid/a)",
    "[x](mailto:someone@example.invalid)",
    "[x](page.html)",
    "[x](/wiki/a)",
    "[x](#anchor)",
    "[x](?q=1)",
    "<https://example.invalid/>",
    "![i](https://example.invalid/i.png)",
    "![i](assets/i.png)",
]


def _targets(xhtml: str) -> list[str]:
    root = _parse_fragment_to_element(xhtml)
    found: list[str] = []
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        for name, value in element.attrib.items():
            if name == "href" or name.endswith("}value"):
                found.append(value)
    return found


@pytest.mark.parametrize("markdown", DISALLOWED)
def test_disallowed_scheme_is_removed_with_a_blocking_diagnostic(markdown: str) -> None:
    for result in (cfxmark.to_cfx(markdown), cfxmark.to_cfx_artifact(markdown)):
        xhtml = result.xhtml or ""
        assert _targets(xhtml) == []
        assert result.push_safe is False
        codes = [item for item in result.diagnostics if item.code == CODE]
        assert len(codes) == 1
        assert codes[0].blocking


@pytest.mark.parametrize("markdown", ALLOWED)
def test_allowed_scheme_is_kept(markdown: str) -> None:
    """Control."""

    result = cfxmark.to_cfx(markdown)

    assert len(_targets(result.xhtml or "")) == 1 or "assets/i.png" in result.attachments
    assert not [item for item in result.diagnostics if item.code == CODE]


@pytest.mark.parametrize(
    "markdown",
    [
        '<mark data-cfx-color="red;position:fixed;top:0">x</mark>',
        '<span style="color: expression(alert(1))">x</span>',
        '<span data-cfx-color="expression(alert(1))">x</span>',
    ],
)
def test_color_that_is_not_one_css_value_is_not_written(markdown: str) -> None:
    result = cfxmark.to_cfx(markdown)
    xhtml = result.xhtml or ""

    assert "position" not in xhtml
    assert "expression" not in xhtml
    assert result.push_safe is False


def test_only_the_color_declaration_of_a_style_is_read() -> None:
    """Control: other declarations never reach storage."""

    xhtml = cfxmark.to_cfx('<span style="color: red;background-image:url(x)">x</span>').xhtml or ""

    assert "url(" not in xhtml


def test_valid_markdown_colors_still_render() -> None:
    """Control."""

    result = cfxmark.to_cfx('<span style="color:#ff0000">x</span> <mark data-cfx-color="yellow">y</mark>')

    assert "#ff0000" in (result.xhtml or "")
    assert "background-color" in (result.xhtml or "")
    assert result.push_safe is True


def test_jira_color_that_is_not_one_css_value_is_reported() -> None:
    result = cfxmark.from_jira_wiki('{color:red"><b x="}t{color}')

    assert "<span" not in (result.markdown or "")
    assert "t" in (result.markdown or "")
    assert any("color" in warning for warning in result.warnings)


def test_jira_renderer_writes_only_safe_colors() -> None:
    from cfxmark.ast import ColorSpan, Document, Paragraph, Text
    from cfxmark.renderers.jira_wiki import render_jira_wiki

    document = Document(children=(Paragraph(children=(ColorSpan(color="red}{panel}", children=(Text("t"),)),)),))

    wiki, _warnings = render_jira_wiki(document)

    assert "{panel}" not in wiki


@pytest.mark.parametrize("profile", ["legacy", "editable"])
def test_managed_round_trip_keeps_targets_the_page_already_had(profile: str) -> None:
    """Positive control: a pulled page with other schemes still publishes unchanged."""

    options = cfxmark.ConversionOptions(profile=profile)  # type: ignore[arg-type]
    storage = '<p>a <a href="tel:+100">call</a> b</p><p><ac:image><ri:url ri:value="ftp://x/i.png"/></ac:image></p>'
    pulled = cfxmark.to_md_artifact(storage, options=options)

    candidate = cfxmark.to_cfx_artifact(
        pulled.markdown,
        presentation=pulled.presentation,
        base_artifact=pulled,
        splice_source=storage,
        options=options,
    )
    cfxmark.validate_managed_cfx_artifact(candidate, source_storage=storage, options=options)
    assert candidate.xhtml == storage
    assert candidate.push_safe is True

    added = cfxmark.to_cfx_artifact(
        pulled.markdown + "\n[new](tel:+200)\n",
        presentation=pulled.presentation,
        base_artifact=pulled,
        splice_source=storage,
        options=options,
    )
    assert "tel:+200" not in added.xhtml
    assert added.push_safe is False
    assert [item.code for item in added.diagnostics if item.code == CODE] == [CODE]
