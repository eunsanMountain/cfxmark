"""Crafted input fails with a cfxmark error, never with a Python exception."""

from __future__ import annotations

import contextlib
from collections.abc import Callable

import pytest

import cfxmark

STORAGE = {
    "list-start-many-digits": '<ol start="' + "1" * 5000 + '"><li>a</li></ol>',
    "list-start-ten-digits": '<ol start="1234567890"><li>a</li></ol>',
    "list-start-superscript-digit": '<ol start="²"><li>a</li></ol>',
    "info-with-comment-child": (
        '<ac:structured-macro ac:name="info"><!-- c --><ac:rich-text-body><p>x</p></ac:rich-text-body>'
        "</ac:structured-macro>"
    ),
    "expand-with-comment-child": (
        '<ac:structured-macro ac:name="expand"><!-- c --><ac:rich-text-body><p>x</p></ac:rich-text-body>'
        "</ac:structured-macro>"
    ),
    "jira-with-comment-child": (
        '<ac:structured-macro ac:name="jira"><!-- c --><ac:parameter ac:name="key">A-1</ac:parameter>'
        "</ac:structured-macro>"
    ),
    "toc-with-pi-child": '<ac:structured-macro ac:name="toc"><?pi x?></ac:structured-macro>',
}
STORAGE_ENTRYPOINTS: dict[str, Callable[[str], object]] = {
    "to_md": cfxmark.to_md,
    "to_md_artifact": cfxmark.to_md_artifact,
    "to_jira_wiki": lambda source: cfxmark.to_jira_wiki(source, input_format="xhtml"),
}
MARKDOWN = {
    "image-fragment-superscript": "![](a.png#cfxmark:w=²)",
    "image-fragment-many-digits": "![](a.png#cfxmark:w=" + "9" * 5000 + ")",
    "image-comment-superscript": '![](a.png)<!-- cfxmark:img w=² --><!-- cfxmark:asset src="a.png" -->',
    "image-comment-many-digits": (
        "![](a.png)<!-- cfxmark:img w=" + "9" * 5000 + ' --><!-- cfxmark:asset src="a.png" -->'
    ),
}
JIRA = {
    "image-width-superscript": "!a.png|width=²!",
    "image-width-many-digits": "!a.png|width=" + "9" * 5000 + "!",
}


def _call(entrypoint: Callable[[str], object], source: str) -> None:
    with contextlib.suppress(cfxmark.CfxmarkError):
        entrypoint(source)


@pytest.mark.parametrize("entrypoint", STORAGE_ENTRYPOINTS.values(), ids=STORAGE_ENTRYPOINTS.keys())
@pytest.mark.parametrize("source", STORAGE.values(), ids=STORAGE.keys())
def test_crafted_storage(entrypoint: Callable[[str], object], source: str) -> None:
    _call(entrypoint, source)


@pytest.mark.parametrize("source", MARKDOWN.values(), ids=MARKDOWN.keys())
def test_crafted_markdown(source: str) -> None:
    _call(cfxmark.to_cfx, source)
    _call(cfxmark.to_cfx_artifact, source)


@pytest.mark.parametrize("source", JIRA.values(), ids=JIRA.keys())
def test_crafted_jira_wiki(source: str) -> None:
    _call(cfxmark.from_jira_wiki, source)


def test_list_start_markdown_cannot_carry_keeps_exact_storage() -> None:
    storage = '<ol start="1234567890"><li>a</li></ol>'

    markdown = cfxmark.to_md(storage).markdown or ""
    back = cfxmark.to_cfx(markdown, trust_opaque=True).xhtml or ""

    assert cfxmark.canonicalize_cfx(back) == cfxmark.canonicalize_cfx(storage)


def test_comment_children_do_not_change_known_macros() -> None:
    """A comment child does not stop a known macro from converting."""

    markdown = cfxmark.to_md(STORAGE["info-with-comment-child"], options=cfxmark.ConversionOptions(profile="editable"))

    assert (markdown.markdown or "").startswith("::: info\nx\n:::")
