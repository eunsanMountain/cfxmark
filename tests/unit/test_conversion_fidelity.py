"""Content that used to be lost, moved or shown badly in a conversion."""

from __future__ import annotations

import pytest

import cfxmark

READABLE = cfxmark.ConversionOptions(profile="readable")
PROFILES = [cfxmark.ConversionOptions(profile=name) for name in ("legacy", "editable", "readable")]


# --- Empty table cells written as ``||`` ------------------------------------


def test_empty_first_markdown_table_cell_stays_first() -> None:
    markdown = "|a|b|\n|-|-|\n||x|\n"

    assert cfxmark.to_jira_wiki(markdown, input_format="markdown").jira_wiki == "||a||b||\n| |x|\n"
    assert cfxmark.to_cfx(markdown).xhtml == (
        "<table><thead><tr><th>a</th><th>b</th></tr></thead><tbody><tr><td/><td>x</td></tr></tbody></table>"
    )


def test_empty_middle_markdown_table_cell_keeps_its_column() -> None:
    markdown = "|a|b|c|\n|-|-|-|\n|x||y|\n"

    assert "<tr><td>x</td><td/><td>y</td></tr>" in (cfxmark.to_cfx(markdown).xhtml or "")


def test_double_pipe_outside_a_table_is_text() -> None:
    """Control: only table rows change."""

    assert cfxmark.to_cfx("a||b\n").xhtml == "<p>a||b</p>"


# --- Readable profile -------------------------------------------------------

_TASK_LIST = (
    "<ac:task-list>"
    "<ac:task><ac:task-id>1</ac:task-id><ac:task-status>incomplete</ac:task-status>"
    "<ac:task-body>todo one</ac:task-body></ac:task>"
    "<ac:task><ac:task-id>2</ac:task-id><ac:task-status>complete</ac:task-status>"
    "<ac:task-body>done <strong>two</strong></ac:task-body></ac:task>"
    "</ac:task-list>"
)
_PANEL = (
    '<ac:structured-macro ac:name="panel"><ac:parameter ac:name="title">My Title</ac:parameter>'
    "<ac:rich-text-body><p>panel body</p><p>second</p></ac:rich-text-body></ac:structured-macro>"
)
_STATUS = (
    '<p>state <ac:structured-macro ac:name="status"><ac:parameter ac:name="title">In Progress</ac:parameter>'
    '<ac:parameter ac:name="colour">Blue</ac:parameter></ac:structured-macro> now</p>'
)
_USERS = '<p>hi <ac:link><ri:user ri:username="jdoe"/></ac:link> and <ac:link><ri:user ri:userkey="k1"/></ac:link></p>'


def test_readable_task_list_is_a_markdown_task_list() -> None:
    assert cfxmark.to_md(_TASK_LIST, options=READABLE).markdown == "- [ ] todo one\n- [x] done **two**\n"


def test_readable_panel_is_a_quote_led_by_its_bold_title() -> None:
    assert cfxmark.to_md(_PANEL, options=READABLE).markdown == "> **My Title**\n>\n> panel body\n>\n> second\n"


def test_readable_status_shows_its_title() -> None:
    assert cfxmark.to_md(_STATUS, options=READABLE).markdown == "state [In Progress] now\n"


def test_readable_user_link_shows_its_username() -> None:
    assert cfxmark.to_md(_USERS, options=READABLE).markdown == "hi @jdoe and [@user]\n"


@pytest.mark.parametrize("profile", ["legacy", "editable"])
@pytest.mark.parametrize("storage", [_TASK_LIST, _PANEL, _STATUS, _USERS])
def test_round_trip_profiles_keep_these_constructs_as_storage(profile: str, storage: str) -> None:
    """Control: only the readable profile renders them differently."""

    options = cfxmark.ConversionOptions(profile=profile)
    pulled = cfxmark.to_md_artifact(storage, options=options)
    pushed = cfxmark.to_cfx_artifact(
        pulled.markdown,
        base_artifact=pulled,
        splice_source=storage,
        presentation=pulled.presentation,
        options=options,
    )

    assert cfxmark.canonicalize_cfx(pushed.xhtml) == cfxmark.canonicalize_cfx(storage)


# --- Jira wiki tasks, mentions and list depth --------------------------------


@pytest.mark.parametrize("options", PROFILES, ids=lambda item: item.profile)
def test_jira_task_items_read_as_markdown_task_items(options: cfxmark.ConversionOptions) -> None:
    assert cfxmark.from_jira_wiki("* [ ] todo\n* [x] done\n", options=options).markdown == "- [ ] todo\n- [x] done\n"


def test_jira_task_items_write_back_unchanged() -> None:
    markdown = cfxmark.from_jira_wiki("* [ ] todo\n* [x] done\n").markdown or ""

    assert cfxmark.to_jira_wiki(markdown, input_format="markdown").jira_wiki == "* [ ] todo\n* [x] done\n"


def test_jira_user_mention_reads_as_at_name_in_readable() -> None:
    result = cfxmark.from_jira_wiki("hi [~jdoe] there", options=READABLE)

    assert result.markdown == "hi @jdoe there\n"
    assert result.losses == ()


@pytest.mark.parametrize("profile", ["legacy", "editable"])
def test_jira_user_mention_outside_readable_is_unchanged(profile: str) -> None:
    """Control: the editable and legacy projections still drop it as a loss."""

    result = cfxmark.from_jira_wiki("hi [~jdoe] there", options=cfxmark.ConversionOptions(profile=profile))

    assert result.markdown == "hi  there\n"
    assert result.losses == ("user mention [~jdoe] dropped",)


@pytest.mark.parametrize(
    ("wiki", "markdown"),
    [
        ("** deep\n", "- - deep\n"),
        ("*# deep\n", "- 1. deep\n"),
        ("* a\n** b\n*# c\n", "- a\n  - b\n  1. c\n"),
    ],
)
def test_jira_list_items_keep_their_depth(wiki: str, markdown: str) -> None:
    read = cfxmark.from_jira_wiki(wiki).markdown

    assert read == markdown
    assert cfxmark.to_jira_wiki(read or "", input_format="markdown").jira_wiki == wiki


@pytest.mark.parametrize(
    ("wiki", "markdown"),
    [("* a\n\n----\n\nh2. P\n", "- a\n\n---\n\n## P\n"), ("* a\n----\nb\n", "- a\n\n---\n\nb\n")],
)
def test_jira_rule_after_a_list_stays_a_rule(wiki: str, markdown: str) -> None:
    """``----`` ends a list; it used to become an item four levels down."""

    assert cfxmark.from_jira_wiki(wiki).markdown == markdown


# --- Markdown task items to storage -----------------------------------------


def test_markdown_task_items_become_a_confluence_task_list() -> None:
    xhtml = cfxmark.to_cfx("- [ ] a\n- [x] b *c*\n").xhtml

    assert xhtml == (
        "<ac:task-list>"
        "<ac:task><ac:task-status>incomplete</ac:task-status><ac:task-body>a</ac:task-body></ac:task>"
        "<ac:task><ac:task-status>complete</ac:task-status><ac:task-body>b <em>c</em></ac:task-body></ac:task>"
        "</ac:task-list>"
    )


def test_managed_markdown_task_items_become_a_confluence_task_list() -> None:
    candidate = cfxmark.to_cfx_artifact("- [ ] a\n- [X] b\n")

    assert candidate.xhtml.startswith("<ac:task-list><ac:task><ac:task-status>incomplete</ac:task-status>")
    assert "<ac:task-status>complete</ac:task-status><ac:task-body>b</ac:task-body>" in candidate.xhtml
    assert candidate.push_safe


@pytest.mark.parametrize(
    "markdown",
    ["- [ ] a\n- b\n", "- \\[ \\] a\n", "1. [ ] a\n", "- [ ]a\n"],
    ids=["mixed", "escaped", "ordered", "no-space"],
)
def test_lists_that_are_not_all_task_items_stay_lists(markdown: str) -> None:
    """Control: only a bullet list whose every item opens with a checkbox changes."""

    assert "ac:task" not in (cfxmark.to_cfx(markdown).xhtml or "")


def test_pulled_text_that_looks_like_a_checkbox_stays_text() -> None:
    """Control: a pull escapes it, so pushing the pull back keeps a plain list."""

    storage = "<ul><li>[ ] a</li><li>[x] b</li></ul>"
    markdown = cfxmark.to_md(storage).markdown or ""

    assert cfxmark.to_cfx(markdown).xhtml == storage
