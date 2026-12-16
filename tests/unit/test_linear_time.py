"""Conversion time grows linearly with the size of the input.

Each case converts an input built from ``k`` and from ``4 * k`` in a child
process and compares the two times. Linear work takes about four times as
long at four times the size and quadratic work sixteen times, so the case
fails when the larger run takes more than eight times the smaller one, or
longer than six seconds however it grew.

The growth harness (``assert_grows_linearly`` and its child script) and the
inputs in ``UPSTREAM_CASES`` are adapted from the mcp-atlassian project
(https://github.com/sooperset/mcp-atlassian, files
``tests/unit/preprocessing/test_linear_time.py`` and
``tests/unit/preprocessing/test_conversion_growth.py``). Its entry points are
mapped onto cfxmark's: Markdown to Confluence storage is ``to_cfx``, Jira wiki
to Markdown is ``from_jira_wiki``, Markdown to Jira wiki is ``to_jira_wiki``.
Inputs that took a fixed size upstream are expressed in ``k`` so that the
``4 * k`` input is the upstream one. Four growth cases whose larger input
took several seconds here use a quarter of the upstream ``k``, so a slower
runner stays under the six-second cap; they still fail before the fix. Cases for Cloud-only formats (ADF) are
left out. Those files are used under the following license:

    MIT License

    Copyright (c) 2024 Hyeonsoo Lee

    Permission is hereby granted, free of charge, to any person obtaining a
    copy of this software and associated documentation files (the
    "Software"), to deal in the Software without restriction, including
    without limitation the rights to use, copy, modify, merge, publish,
    distribute, sublicense, and/or sell copies of the Software, and to permit
    persons to whom the Software is furnished to do so, subject to the
    following conditions:

    The above copyright notice and this permission notice shall be included
    in all copies or substantial portions of the Software.

    THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS
    OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF
    MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN
    NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM,
    DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
    OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE
    USE OR OTHER DEALINGS IN THE SOFTWARE.

``CFXMARK_CASES`` are cfxmark's own shapes: storage, Markdown and Jira wiki
inputs whose conversion time once grew with the square of their size.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

import cfxmark
from cfxmark.parsers.md import MAX_INLINE_RUN_WORK, _inline_run_work

#: Each entry is (entry point, input built from ``k``, ``k``).
UPSTREAM_CASES: dict[str, tuple[str, str, int]] = {
    # Growth cases (test_linear_time._GROWTH_CASES).
    "md_open_brackets": ("to_cfx", "'[' * k", 16384),
    "md_tilde_after_punctuation": ("to_cfx", "'.~a ' * k", 4096),
    "md_open_footnote_refs": ("to_cfx", "'[^a ' * k", 4096),
    "md_heading_lines": ("to_cfx", "'# a\\n' * k", 8192),
    "md_rule_lines": ("to_cfx", "'---\\n' * k", 8192),
    "md_fenced_blocks": ("to_cfx", "'```\\nx\\n```\\n' * k", 2730),
    "md_open_tags": ("to_cfx", "'<a b' * k", 8192),
    "md_inline_html": ("to_cfx", "'<b>' * k", 43688),
    "md_code_spans": ("to_cfx", "'`c` ' * k", 8192),
    "md_quoted_headings": ("to_cfx", "'> a\\n# b\\n' * k", 4096),
    "md_headings_after_pipes": ("to_cfx", "'|a\\n# h\\n' * k", 4681),
    "md_admonitions": ("to_cfx", "'!!! note\\n# h\\n' * k", 2340),
    # Upstream nests ``k`` levels deep, which makes the input grow with the
    # square of ``k``; nesting ``sqrt(k)`` levels makes ``4 * k`` four times
    # the input, as in every other case.
    "md_deep_indentation": ("to_cfx", "''.join('  ' * i + '- a\\n' for i in range(int(k**0.5)))", 16384),
    "md_paragraphs": ("to_cfx", "'a\\n\\n' * k", 5450),
    "md_nested_directives": ("to_cfx", "':::info\\n' * k + 'a\\n' + ':::\\n' * k", 1500),
    "jira_fence_runs": ("from_jira_wiki", "'```' * k", 10500),
    "jira_unclosed_fences": ("from_jira_wiki", "'x```\\n' * k", 6500),
    # Growth cases (test_conversion_growth).
    "md_list_scan_after_blank_lines": ("to_jira_wiki", "'a' + '\\n' * k + '9' * k", 25000),
    "jira_inline_code_openers": ("from_jira_wiki", "'{{' * k", 80000),
    "jira_wiki_link_openers": ("from_jira_wiki", "'[a|' * k", 40000),
    "jira_panel_openers": ("from_jira_wiki", "'{panel:' * k", 80000),
    "jira_color_openers": ("from_jira_wiki", "'{color:' * k", 80000),
    # Jira wiki inputs with a fixed budget (CLEAN_JIRA_TEXT_INPUTS).
    "jira_unterminated_smart_links": ("from_jira_wiki", "'[|' * k", 500),
    "jira_open_brackets": ("from_jira_wiki", "'[' * k", 5000),
    "jira_unterminated_wiki_links": ("from_jira_wiki", "'[a|' * k", 2500),
    "jira_brackets_before_link_targets": ("from_jira_wiki", "'[' * k + '](x)' * k", 2500),
    "jira_unterminated_wiki_link_targets": ("from_jira_wiki", "'[' * k + '|' + 'a' * k", 2500),
    "jira_unterminated_inline_code_after_brace": ("from_jira_wiki", "'{{a}' * k", 2500),
    "jira_unterminated_mentions": ("from_jira_wiki", "'[~accountid:' * k", 1250),
    "jira_unterminated_inline_code": ("from_jira_wiki", "'{{' * k", 5000),
    "jira_many_inline_code_spans": ("from_jira_wiki", "'{{a}} ' * k", 3000),
    "jira_unterminated_panels": ("from_jira_wiki", "'{panel:' * k", 2250),
    "jira_panel_openers_before_one_brace": ("from_jira_wiki", "'{panel:' * k + '}'", 32000),
    "jira_many_table_headers": ("from_jira_wiki", "'||a||\\n' * k", 25000),
    "jira_unterminated_colors": ("from_jira_wiki", "'{color:' * k", 3000),
    "jira_unterminated_code_blocks": ("from_jira_wiki", "'{code:a}' * k", 2000),
    "jira_repeated_alt_params": ("from_jira_wiki", "'!a|' + 'alt=x' * k", 1500),
    "jira_image_sources_without_terminator": ("from_jira_wiki", "'!a' * k", 7500),
    "jira_open_angle_brackets": ("from_jira_wiki", "'<' * k", 15000),
    # Markdown inputs with a fixed budget (MARKDOWN_TO_JIRA_INPUTS).
    "jw_asterisk_run": ("to_jira_wiki", "'*' * k", 1000),
    "jw_underscore_run": ("to_jira_wiki", "'_' * k", 1000),
    "jw_mixed_delimiter_run": ("to_jira_wiki", "'*_' * k", 500),
    "jw_open_angle_brackets": ("to_jira_wiki", "'<' * k", 7500),
    "jw_unterminated_autolinks": ("to_jira_wiki", "'<a:' * k", 2500),
    "jw_unterminated_color_spans": ("to_jira_wiki", "'<span style=\"color:#f\">' * k", 1000),
    "jw_unterminated_cite_tags": ("to_jira_wiki", "'<cite>' * k", 2500),
    "jw_unterminated_image_alts": ("to_jira_wiki", "'![a' * k", 2500),
    "jw_delimiter_runs_of_falling_length": ("to_jira_wiki", "' '.join('*' * n for n in range(k, 0, -1))", 75),
    "jw_many_inline_code_spans": ("to_jira_wiki", "'`a` ' * k", 5000),
    "jw_blank_lines": ("to_jira_wiki", "'\\n' * k", 4000),
    "jw_blank_lines_before_number": ("to_jira_wiki", "'\\n' * k + '1'", 4000),
    "jw_many_tables": ("to_jira_wiki", "'|a|\\n|-|\\nx\\n' * k", 3125),
    # Storage inputs with a fixed budget (sibling elements, lists, tables).
    "storage_sibling_images": (
        "to_md",
        "'<ac:image><ri:url ri:value=\"https://i.example/a.png\"/></ac:image>' * k",
        2000,
    ),
    "storage_sibling_links": ("to_md", "'<p><ac:link><ri:user ri:userkey=\"u\"/></ac:link></p>' * k", 2000),
    "storage_sibling_macros": (
        "to_md",
        '\'<ac:structured-macro ac:name="expand"><ac:rich-text-body>'
        "<p>a</p><p>b</p></ac:rich-text-body></ac:structured-macro>' * k",
        2000,
    ),
    "storage_long_ordered_list": ("to_md", "'<ol>' + '<li>a</li>' * k + '</ol>'", 1500),
    "storage_many_header_rows": ("to_md", "'<table><thead>' + '<tr><td>a</td></tr>' * k + '</thead></table>'", 750),
}

CFXMARK_CASES: dict[str, tuple[str, str, int]] = {
    "storage_empty_paragraphs": ("to_md", "'<p/>' * k", 2500),
    "storage_unknown_inline_elements": ("to_md", "'<p>' + '<x/>' * k + '</p>'", 2500),
    "storage_inline_comments": ("to_md", "'<p>' + '<!---->' * k + '</p>'", 2500),
    "storage_line_breaks_in_list_item": ("canonicalize_cfx", "'<ul><li>' + '<br/>' * k + '</li></ul>'", 5000),
    "storage_trailing_line_breaks": ("canonicalize_cfx", "'<p>' + '<br/>' * k + '</p>'", 5000),
    "storage_paragraphs_md_artifact": ("to_md_artifact", "''.join(f'<p>para {i}</p>' for i in range(k))", 500),
    "storage_identical_paragraphs_md_artifact": ("to_md_artifact", "'<p>same</p>' * k", 500),
    "md_paragraphs_cfx_artifact": ("to_cfx_artifact", "'a\\n\\n' * k", 500),
    "md_fence_lines_with_backtick_info": ("to_cfx", "'```a`\\n' * k", 1000),
    "md_info_directives": ("to_cfx", "'::: info\\na\\n:::\\n\\n' * k", 1500),
    "md_payload_markers": ("to_cfx", "'<!-- cfxmark:payloads -->\\n\\n' * k", 1000),
    "jira_strong_openers": ("from_jira_wiki", "'x ' + '*a ' * k", 1250),
    "jira_open_brackets_after_text": ("from_jira_wiki", "'x ' + '[' * k", 2500),
    "jira_macro_openers": ("from_jira_wiki", "'x ' + '{a:' * k", 5000),
}

#: Upstream inputs whose time grows inside mistletoe, the Markdown parser
#: cfxmark uses. Each is one inline run, which cfxmark refuses once its
#: length times its count of ``]``, plus the square of its count of ``*`` and
#: ``_``, passes ``MAX_INLINE_RUN_WORK``; the ``*_paragraphs`` cases show that a document
#: of runs under that limit grows linearly.
THIRD_PARTY_CASES: dict[str, tuple[str, str, int]] = {
    "md_balanced_nested_brackets": ("to_cfx", "'[' * k + 'a' * 20 + ']' * k", 10000),
    "md_disjoint_nested_brackets": (
        "to_cfx",
        "'![' * k + 'a' * 20 + ']' * k + ' ' + '[' * k + ']' * k",
        6000,
    ),
    "md_open_bracket_before_link": ("to_cfx", "'[ [a](b) ' * k", 3500),
    "md_links": ("to_cfx", "'[a](b) ' * k", 36000),
    "md_open_link_targets": ("to_cfx", "'[a](' * k", 4096),
    "md_emphases": ("to_cfx", "'*e* ' * k", 32768),
    "md_closed_bracket_runs": ("to_cfx", "'[' * k + 'a' * 20 + ']' * k", 8000),
    "jw_unterminated_image_sources": ("to_jira_wiki", "'![](x' * k", 3000),
    "md_open_link_target_paragraphs": ("to_cfx", "('[a](' * 250 + '\\n\\n') * k", 40),
    "md_link_paragraphs": ("to_cfx", "('[a](b) ' * 250 + '\\n\\n') * k", 40),
    "jw_open_image_source_paragraphs": ("to_jira_wiki", "('![](x' * 250 + '\\n\\n') * k", 40),
}

_GROWTH_SCRIPT = """
import logging, sys, time
logging.disable(logging.CRITICAL)
import cfxmark

call = {
    "to_md": cfxmark.to_md,
    "to_cfx": cfxmark.to_cfx,
    "from_jira_wiki": cfxmark.from_jira_wiki,
    "to_jira_wiki": lambda text: cfxmark.to_jira_wiki(text, input_format="markdown"),
    "canonicalize_cfx": cfxmark.canonicalize_cfx,
    "to_md_artifact": cfxmark.to_md_artifact,
    "to_cfx_artifact": cfxmark.to_cfx_artifact,
}[sys.argv[1]]
make = eval("lambda k: " + sys.argv[2])
cap = float(sys.argv[4])

def timed(value):
    start = time.perf_counter()
    try:
        call(value)
    except cfxmark.CfxmarkError:
        pass
    return time.perf_counter() - start

# Small and large runs alternate, so a burst of load on the machine
# reaches both sizes rather than only one of them.
k = int(sys.argv[3])
small_value, large_value = make(k), make(4 * k)
small, large = [], []
for _ in range(int(sys.argv[5])):
    small.append(timed(small_value))
    if small[-1] * 4 > cap:
        large.append(float("inf"))
        break
    large.append(timed(large_value))
print(min(small), min(large))
"""

#: ``large / small`` above this fails: halfway between linear (4) and
#: quadratic (16) growth on a log scale.
GROWTH_RATIO_LIMIT = 8.0
#: A large run shorter than this passes; such times are mostly noise.
GROWTH_NOISE_SECONDS = 0.2
#: A large run longer than this fails, however it grew.
GROWTH_MAX_SECONDS = 6.0
#: Each size is converted this many times and the best run is kept.
GROWTH_REPEATS = 3


def measure_growth(entry: str, expression: str, k: int, *, cap: float = GROWTH_MAX_SECONDS) -> tuple[float, float]:
    """Return the best times converting ``expression`` at ``k`` and ``4 * k``.

    Runs in a child process so a slow conversion cannot hold up the test
    process past the timeout, and a tracer in this process does not slow it.
    """

    try:
        result = subprocess.run(
            [sys.executable, "-c", _GROWTH_SCRIPT, entry, expression, str(k), str(cap), str(GROWTH_REPEATS)],
            check=True,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except subprocess.TimeoutExpired:
        pytest.fail(f"conversion at k={k} ran longer than 120 s")
    small, large = map(float, result.stdout.split())
    return small, large


def assert_grows_linearly(entry: str, expression: str, k: int) -> None:
    small, large = measure_growth(entry, expression, k)
    assert large < GROWTH_MAX_SECONDS, (small, large)
    assert large < GROWTH_NOISE_SECONDS or large < GROWTH_RATIO_LIMIT * small, (small, large)


@pytest.mark.parametrize(("entry", "expression", "k"), list(UPSTREAM_CASES.values()), ids=list(UPSTREAM_CASES))
def test_upstream_input_time_grows_linearly(entry: str, expression: str, k: int) -> None:
    assert_grows_linearly(entry, expression, k)


@pytest.mark.parametrize(("entry", "expression", "k"), list(CFXMARK_CASES.values()), ids=list(CFXMARK_CASES))
def test_cfxmark_input_time_grows_linearly(entry: str, expression: str, k: int) -> None:
    assert_grows_linearly(entry, expression, k)


@pytest.mark.parametrize(("entry", "expression", "k"), list(THIRD_PARTY_CASES.values()), ids=list(THIRD_PARTY_CASES))
def test_third_party_input_time_grows_linearly(entry: str, expression: str, k: int) -> None:
    assert_grows_linearly(entry, expression, k)


def _largest_count_under_the_limit(unit: str) -> int:
    """How many times ``unit`` repeats in the longest run the limit allows."""

    low, high = 1, MAX_INLINE_RUN_WORK
    while low < high:
        middle = (low + high + 1) // 2
        if _inline_run_work(unit * middle) <= MAX_INLINE_RUN_WORK:
            low = middle
        else:
            high = middle - 1
    return low


@pytest.mark.parametrize("unit", ["[a](", "![](x", "[a](b) ", "*e* "])
def test_inline_run_over_the_work_limit_is_refused(unit: str) -> None:
    refused = unit * (_largest_count_under_the_limit(unit) + 1)

    with pytest.raises(cfxmark.ParseError, match="too many unescaped"):
        cfxmark.to_cfx(refused)
    with pytest.raises(cfxmark.ParseError, match="too many unescaped"):
        cfxmark.to_jira_wiki(refused, input_format="markdown")
    with pytest.raises(cfxmark.ParseError, match="too many unescaped"):
        cfxmark.to_cfx_artifact(refused)


@pytest.mark.parametrize("unit", ["[a](", "![](x"])
def test_inline_run_at_the_work_limit_converts_in_budget(unit: str) -> None:
    """The slowest shapes measured, at about the largest run the limit allows."""

    k = _largest_count_under_the_limit(unit) // 4
    _small, large = measure_growth("to_cfx", f"{unit!r} * k", k)
    assert large < GROWTH_MAX_SECONDS, large


def test_long_inline_run_with_few_link_or_emphasis_characters_converts() -> None:
    prose = ("word " * 40 + "[link](https://example.com) ") * 200

    assert len(prose) > 40_000
    assert "<a href" in cfxmark.to_cfx(prose).xhtml


def test_escaped_link_and_emphasis_characters_do_not_count() -> None:
    """Pulled text escapes them, and mistletoe does not rescan for those."""

    storage = "<p>" + "[a](*e*) " * 6000 + "</p>"
    markdown = cfxmark.to_md(storage).markdown

    assert _inline_run_work(markdown.replace("\\", "")) > MAX_INLINE_RUN_WORK
    assert cfxmark.canonicalize_cfx(cfxmark.to_cfx(markdown).xhtml or "") == cfxmark.canonicalize_cfx(storage)
