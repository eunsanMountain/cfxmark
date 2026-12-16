"""cfxmark AST → Jira wiki markup renderer."""

from __future__ import annotations

import logging
import re
from collections import Counter
from dataclasses import dataclass, field

from cfxmark.ast import (
    BlockNode,
    BlockQuote,
    CellType,
    Citation,
    CodeBlock,
    ColorSpan,
    DirectiveMacro,
    Document,
    Emphasis,
    HardBreak,
    Heading,
    HorizontalRule,
    Image,
    InlineCode,
    InlineDirectiveMacro,
    InlineNode,
    InlineOpaque,
    Link,
    List,
    ListType,
    OpaqueBlock,
    Paragraph,
    PassthroughComment,
    SoftBreak,
    Strikethrough,
    Strong,
    Subscript,
    Superscript,
    Table,
    TableRow,
    TaskItem,
    Text,
    Underline,
    UnsupportedMarker,
    is_safe_code_language,
)
from cfxmark.exceptions import ConversionError
from cfxmark.presentation import is_safe_color

_log = logging.getLogger("cfxmark.renderers.jira_wiki")

_NATIVE_ADMONITIONS = {"info", "note", "warning", "tip"}

# Single-pass escape: every match is replaced independently, so the
# backslash-first ordering issue from a sequential .replace() chain
# disappears.
#
# ``~`` / ``+`` / ``^`` are added in v0.3 so that plain-text containing
# these characters ("v1.0~v2.0", "2~3", "C++", "x^2") does not round
# trip into an accidental subscript / underline / superscript when the
# output is pinged back through a boundary-aware Jira wiki parser.
# Without these escapes the renderer would be lossy on real-world
# version-range and arithmetic notation.
#
# ``]`` is added in v0.3 so that a Markdown link label whose text
# contains a literal ``]`` (e.g. ``[EXAMPLE-100 [draft] spec|url]``)
# round-trips without the trailing ``]`` prematurely closing the Jira
# link on the next parse. Escaping ``[`` alone is insufficient — the
# Jira link recogniser balances brackets, and an escaped opener
# followed by an unescaped closer leaves the count unbalanced. This
# takes nested-bracket labels from three-pass to two-pass convergence.
#
# ``\`` is deliberately NOT escaped. In Jira wiki ``\\`` is always a
# forced line break (HardBreak), so escaping a literal backslash as
# ``\\`` would silently inject a line break. A lone ``\`` followed by
# a non-special character passes through as literal text in Jira's
# renderer, and ``\`` followed by a special character produces the
# desired escape. The only lossy case is a backslash immediately
# before a Jira-special character (e.g. ``\*``), which is already the
# Jira escape sequence for a literal ``*`` — i.e. the right thing.
_ESCAPE_RE = re.compile(r"[*_{[\]|~+^]")

# Constants for `JiraWikiContext.dropped_counts` keys — typo-as-key
# silently bypasses `_DROPPED_LABELS` lookups, so go through the
# constants instead of bare string literals.
_DROP_OPAQUE_BLOCK = "opaque_block"
_DROP_INLINE_OPAQUE = "inline_opaque"

_DROPPED_LABELS: dict[str, str] = {
    _DROP_OPAQUE_BLOCK: "<opaque>",
    _DROP_INLINE_OPAQUE: "<inline opaque>",
}

# Two heading mapping tables, selected by :class:`JiraWikiContext`.
#
# ``confluence`` (the historical default): Markdown headings collapse
# one level starting at H3 (H3→h2, H4→h3, …) so a section subheading
# authored as H3 surfaces as the top-level Jira section after the
# page-title H2 is stripped on push to a Confluence-style page.
#
# ``jira``: a 1:1 mapping — Jira issue descriptions have their own
# title field, so H1 stays H1 and H3 stays H3. This is the correct
# choice when a wrapper is pushing to a Jira issue's ``description``
# instead of a Confluence page body. Added in v0.3.
#
# ``none``: alias for ``jira`` (identity). Exposed so callers that do
# their own heading math upstream can be explicit about opting out.
_HEADING_PROMOTION_CONFLUENCE: dict[int, int] = {
    1: 1,
    2: 2,
    3: 2,
    4: 3,
    5: 4,
    6: 5,
}
_HEADING_PROMOTION_JIRA: dict[int, int] = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6}
_HEADING_PROMOTION_TABLES: dict[str, dict[int, int]] = {
    "confluence": _HEADING_PROMOTION_CONFLUENCE,
    "jira": _HEADING_PROMOTION_JIRA,
    "none": _HEADING_PROMOTION_JIRA,
}


@dataclass
class JiraWikiContext:
    warnings: list[str] = field(default_factory=list)
    dropped_counts: Counter[str] = field(default_factory=Counter)
    heading_promotion: str = "confluence"
    code_language_map: dict[str, str] | None = None


def _escape_wiki(content: str, *, followed_by_space: bool = True) -> str:
    """Escape Jira markup characters in a text run.

    ``!`` is escaped where it could open an image (``!target!``): before any
    character other than whitespace, and at the end of the run when the
    next run does not start with whitespace.
    """

    escaped = _ESCAPE_RE.sub(lambda m: "\\" + m.group(0), content)
    out: list[str] = []
    for index, character in enumerate(escaped):
        if character == "!":
            following = escaped[index + 1 : index + 2]
            if (following and not following.isspace()) or (not following and not followed_by_space):
                out.append("\\")
        out.append(character)
    return "".join(out)


# A paragraph line that starts like a heading or quote marker is text, not
# markup. Jira wiki has no escape for a letter, so the dot is escaped.
_LINE_START_BLOCK_RE = re.compile(r"^(?P<indent>[ \t]*)(?P<marker>h[1-6]|bq)\.(?=\s|$)", re.MULTILINE)


def _escape_line_starts(text: str) -> str:
    return _LINE_START_BLOCK_RE.sub(lambda m: f"{m.group('indent')}{m.group('marker')}\\.", text)


# Characters that would end or split ``[label|url]`` are percent-encoded.
_URL_UNSAFE = {character: f"%{ord(character):02X}" for character in "[]|{}!\r\n\t "}


def _wiki_url(url: str) -> str:
    return "".join(_URL_UNSAFE.get(character, character) for character in url)


def _escape_image_component(content: str, *, parameter: bool = False) -> str:
    """Escape one field in Jira's ``!target|key=value!`` grammar."""

    escaped: list[str] = []
    for ch in content:
        if ch in {"\\", "!"} or (parameter and ch == ",") or _ESCAPE_RE.fullmatch(ch):
            escaped.append("\\")
        escaped.append(ch)
    return "".join(escaped)


def _inline_text(nodes: tuple[InlineNode, ...]) -> str:
    """Return flattened plain text content for heading/section comparisons."""
    parts: list[str] = []
    for n in nodes:
        if isinstance(n, Text):
            parts.append(n.content)
        elif isinstance(
            n, (Emphasis, Strong, Strikethrough, Subscript, Superscript, Underline, ColorSpan, Citation, Link)
        ):
            parts.append(_inline_text(n.children))
        elif isinstance(n, InlineCode):
            parts.append(n.content)
        elif isinstance(n, InlineDirectiveMacro):
            parts.append(_inline_directive_text(n))
        elif isinstance(n, (SoftBreak, HardBreak)):
            parts.append(" ")
        # Image, InlineOpaque contribute nothing textual
    return "".join(parts)


def _render_inline(nodes: tuple[InlineNode, ...], ctx: JiraWikiContext) -> str:
    buf: list[str] = []
    for index, n in enumerate(nodes):
        if isinstance(n, Text):
            following = nodes[index + 1] if index + 1 < len(nodes) else None
            followed_by_space = (
                following is None
                or isinstance(following, (SoftBreak, HardBreak))
                or (isinstance(following, Text) and following.content[:1].isspace())
            )
            buf.append(_escape_wiki(n.content, followed_by_space=followed_by_space))
        elif isinstance(n, SoftBreak):
            buf.append(" ")
        elif isinstance(n, HardBreak):
            buf.append("\\\\\n")
        elif isinstance(n, Strong):
            buf.append("*" + _render_inline(n.children, ctx) + "*")
        elif isinstance(n, Emphasis):
            buf.append("_" + _render_inline(n.children, ctx) + "_")
        elif isinstance(n, Strikethrough):
            buf.append("-" + _render_inline(n.children, ctx) + "-")
        elif isinstance(n, Subscript):
            buf.append("~" + _render_inline(n.children, ctx) + "~")
        elif isinstance(n, Superscript):
            buf.append("^" + _render_inline(n.children, ctx) + "^")
        elif isinstance(n, Underline):
            buf.append("+" + _render_inline(n.children, ctx) + "+")
        elif isinstance(n, ColorSpan):
            inner = _render_inline(n.children, ctx)
            if is_safe_color(n.color):
                buf.append(f"{{color:{n.color}}}{inner}{{color}}")
            else:
                ctx.warnings.append("color value is not one CSS color and was dropped")
                buf.append(inner)
        elif isinstance(n, Citation):
            buf.append("??" + _render_inline(n.children, ctx) + "??")
        elif isinstance(n, InlineCode):
            if "}}" in n.content:
                # ``}}`` would end the monospace run early; keep the text.
                ctx.warnings.append("inline code containing '}}' is written as plain text in Jira wiki")
                buf.append(_escape_wiki(n.content).replace("}", "\\}"))
            else:
                buf.append("{{" + n.content + "}}")
        elif isinstance(n, Link):
            inner = _render_inline(n.children, ctx)
            if n.title:
                ctx.warnings.append("link title is not representable in Jira wiki and was omitted")
            url = _wiki_url(n.url)
            buf.append(f"[{inner}|{url}]" if inner else f"[{url}]")
        elif isinstance(n, Image):
            target = n.src if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", n.src) else n.src.rsplit("/", 1)[-1]
            params: list[str] = []
            if n.alt:
                params.append(f"alt={_escape_image_component(n.alt, parameter=True)}")
            if n.width is not None:
                params.append(f"width={n.width}")
            if n.height is not None:
                params.append(f"height={n.height}")
            if n.thumbnail:
                params.append("thumbnail=true")
            if n.align in {"center", "right"}:
                params.append(f"align={n.align}")
            suffix = f"|{','.join(params)}" if params else ""
            buf.append(f"!{_escape_image_component(target)}{suffix}!")
        elif isinstance(n, InlineDirectiveMacro):
            buf.append("{{" + _inline_directive_text(n) + "}}")
        elif isinstance(n, UnsupportedMarker):
            ctx.warnings.append("unsupported Confluence marker omitted from Jira wiki output")
        elif isinstance(n, InlineOpaque):
            buf.append(f"(cfx:{n.label})")
            ctx.dropped_counts[_DROP_INLINE_OPAQUE] += 1
    rendered = "".join(buf)
    # A line break inside inline content starts a new wiki line.
    return _escape_line_starts(rendered) if "\n" in rendered else rendered


def _inline_directive_text(node: InlineDirectiveMacro) -> str:
    params = " ".join(f'{key}="{value}"' for key, value in node.parameters)
    return f"{node.name} {params}".rstrip()


def _render_table_row(row: TableRow, ctx: JiraWikiContext) -> str:
    """Render a single table row to Jira wiki syntax.

    Table rows must be single-line in Jira wiki. Any ``\\\\\\n``
    (HardBreak) inside a cell is collapsed to ``\\\\`` so the row
    does not spill across lines.
    """
    parts: list[str] = []
    for cell in row.cells:
        if cell.colspan > 1:
            ctx.warnings.append(
                f"Table cell colspan={cell.colspan} not supported in Jira wiki — only the first cell is emitted"
            )
        if cell.rowspan > 1:
            ctx.warnings.append(
                f"Table cell rowspan={cell.rowspan} not supported in Jira wiki — only the first cell is emitted"
            )
        content = _render_inline(cell.children, ctx)
        # Collapse HardBreak newlines so the row stays on one line.
        content = content.replace("\\\\\n", "\\\\")
        # Ensure non-empty content so adjacent delimiters (``||``) are
        # not mis-parsed as a header-cell opener on re-read.
        if not content:
            content = " "
        if cell.kind == CellType.HEADER:
            parts.append(f"||{content}")
        else:
            parts.append(f"|{content}")
    # Close the row with the matching delimiter.
    if row.cells and row.cells[-1].kind == CellType.HEADER:
        parts.append("||")
    else:
        parts.append("|")
    return "".join(parts)


def _render_table(node: Table, ctx: JiraWikiContext) -> str:
    """Render a Table node to Jira wiki syntax."""
    lines: list[str] = []
    if node.header is not None:
        lines.append(_render_table_row(node.header, ctx))
    for row in node.body:
        lines.append(_render_table_row(row, ctx))
    return "\n".join(lines)


def _render_list(node: List, ctx: JiraWikiContext, marker_prefix: str = "") -> str:
    """Render a list with ancestor-chain marker concatenation.

    Each nesting level prepends its parent's marker character so that:
    - bullet           → ``*``
    - bullet > bullet  → ``**``
    - ordered > bullet → ``#*``
    - bullet > ordered → ``*#``
    """
    marker_char = "*" if node.list_type == ListType.BULLET else "#"
    marker = marker_prefix + marker_char
    lines: list[str] = []
    for item in node.items:
        if not item.children:
            lines.append(marker + " ")
            continue
        rendered_inline = ""
        rendered_nested: list[str] = []
        for child in item.children:
            if isinstance(child, Paragraph):
                text = _render_inline(child.children, ctx)
                if not rendered_inline:
                    rendered_inline = text
                else:
                    rendered_nested.append(marker + " " + text)
            elif isinstance(child, List):
                rendered_nested.append(_render_list(child, ctx, marker_prefix=marker))
            else:
                if isinstance(child, CodeBlock):
                    ctx.warnings.append(
                        "code block inside a Jira list is emitted after the list because Jira wiki cannot nest it safely"
                    )
                    rendered_nested.append("\n" + _render_block(child, ctx))
                else:
                    rendered_nested.append(_render_block(child, ctx))
        if isinstance(item, TaskItem):
            checkbox = "[x]" if item.checked else "[ ]"
            rendered_inline = f"{checkbox} {rendered_inline}" if rendered_inline else checkbox
        # An item that holds only nested lists is how a deeper marker with no
        # parent item (``** x``) reads; writing it adds no line of its own.
        if rendered_inline or isinstance(item, TaskItem) or not all(isinstance(child, List) for child in item.children):
            lines.append(marker + " " + rendered_inline)
        lines.extend(r for r in rendered_nested if r)
    return "\n".join(lines)


def _render_block(node: BlockNode, ctx: JiraWikiContext) -> str:
    if isinstance(node, Heading):
        # ``ctx.heading_promotion`` is validated once in
        # :func:`render_jira_wiki`; a direct ``[]`` lookup is safe
        # here. ``confluence`` (default) collapses H3→h2 for
        # Confluence-page semantics; ``jira``/``none`` use the
        # identity mapping so a Jira issue description preserves
        # the author's heading levels.
        promoted = _HEADING_PROMOTION_TABLES[ctx.heading_promotion][node.level]
        return f"h{promoted}. {_render_inline(node.children, ctx)}"
    if isinstance(node, Paragraph):
        return _escape_line_starts(_render_inline(node.children, ctx))
    if isinstance(node, CodeBlock):
        lang = node.language
        if lang and ctx.code_language_map and lang in ctx.code_language_map:
            lang = ctx.code_language_map[lang]
        if not is_safe_code_language(lang):
            ctx.warnings.append("code block language is not a plain identifier and was dropped")
            lang = None
        fence_open = f"{{code:{lang}}}" if lang else "{code}"
        content = node.content
        if "{code}" in content.lower():
            raise ConversionError(
                "code block content contains '{code}', which would end the Jira wiki code block early"
            )
        return f"{fence_open}\n{content}\n{{code}}"
    if isinstance(node, BlockQuote):
        inner_blocks = []
        for child in node.children:
            if isinstance(child, BlockQuote):
                # Jira wiki does not support nested {quote} — flatten
                # the inner quote's children and emit a warning.
                ctx.warnings.append("nested blockquote flattened — Jira wiki does not support {quote} nesting")
                for grandchild in child.children:
                    rendered = _render_block(grandchild, ctx)
                    if rendered:
                        inner_blocks.append(rendered)
            else:
                rendered = _render_block(child, ctx)
                if rendered:
                    inner_blocks.append(rendered)
        body_text = "\n\n".join(inner_blocks)
        return f"{{quote}}\n{body_text}\n{{quote}}"
    if isinstance(node, List):
        return _render_list(node, ctx)
    if isinstance(node, HorizontalRule):
        return "----"
    if isinstance(node, Table):
        return _render_table(node, ctx)
    if isinstance(node, DirectiveMacro):
        body_blocks = node.body or ()
        body_text = "\n\n".join(filter(None, (_render_block(b, ctx) for b in body_blocks)))
        if node.name in _NATIVE_ADMONITIONS:
            return f"{{{node.name}}}\n{body_text}\n{{{node.name}}}"
        ctx.warnings.append(f"unknown directive macro {node.name!r}: body inlined")
        return body_text
    if isinstance(node, UnsupportedMarker):
        ctx.warnings.append("unsupported Confluence marker omitted from Jira wiki output")
        return ""
    if isinstance(node, OpaqueBlock):
        ctx.dropped_counts[_DROP_OPAQUE_BLOCK] += 1
        return ""
    if isinstance(node, PassthroughComment):
        # Caller-owned HTML comment on the Markdown side — never
        # serialized to Jira wiki markup. The caller owns this block
        # and synchronizes it out-of-band; emitting it here would
        # send local metadata to Jira, which is exactly what the R1
        # contract forbids. No warning is recorded because this is
        # expected, contract-level behaviour (not a lossy drop).
        return ""
    return ""  # unreachable for well-formed AST


def _slice_section(document: Document, section_name: str) -> Document | None:
    """Find the first H2 whose text equals ``section_name`` and collect
    blocks until the next H2 / HorizontalRule / EOF."""
    start_idx: int | None = None
    for i, child in enumerate(document.children):
        if isinstance(child, Heading) and child.level == 2 and _inline_text(child.children).strip() == section_name:
            start_idx = i + 1
            break
    if start_idx is None:
        return None
    collected: list[BlockNode] = []
    for child in document.children[start_idx:]:
        if isinstance(child, Heading) and child.level == 2:
            break
        if isinstance(child, HorizontalRule):
            break
        collected.append(child)
    return Document(children=tuple(collected))


def _drop_leading(doc: Document, patterns: tuple[re.Pattern[str], ...]) -> Document:
    """If the first block is a Paragraph whose flattened text matches any
    pattern, remove it."""
    if not doc.children:
        return doc
    first = doc.children[0]
    if not isinstance(first, Paragraph):
        return doc
    flat = _inline_text(first.children)
    if any(p.search(flat) for p in patterns):
        return Document(children=doc.children[1:])
    return doc


def _finalize_warnings(ctx: JiraWikiContext) -> None:
    for key, count in ctx.dropped_counts.items():
        label = _DROPPED_LABELS.get(key, key)
        ctx.warnings.append(f"{label}x{count} will be dropped")


def render_jira_wiki(
    document: Document,
    *,
    section: str | None = None,
    drop_leading_notice: tuple[re.Pattern[str], ...] = (),
    heading_promotion: str = "confluence",
    code_language_map: dict[str, str] | None = None,
) -> tuple[str | None, list[str]]:
    """Render *document* to Jira wiki markup.

    :param section: If set, only the content of the first H2 section
        whose title equals this string is rendered. Returns ``None`` if
        the section is not found.
    :param drop_leading_notice: If the first block of the target
        document is a paragraph whose flattened text matches any pattern
        in this tuple, that paragraph is silently removed.
    :param heading_promotion: Heading level mapping policy. One of:

        * ``"confluence"`` *(default)* — historical Confluence-style
          promotion: H3 collapses to ``h2``, H4 to ``h3``, etc. Use
          when pushing to a Confluence page where the page title
          already occupies the top ``h1``/``h2`` slot.
        * ``"jira"`` — 1:1 identity mapping (H1→``h1``, H3→``h3``,
          …). Use when pushing to a Jira issue ``description`` where
          the issue title lives in a separate field.
        * ``"none"`` — alias for ``"jira"``.

    :param code_language_map: Optional mapping of code block language
        identifiers to their normalized forms (e.g.
        ``{"ts": "javascript", "kotlin": "java"}``). When a
        :class:`CodeBlock` node's ``language`` matches a key, the
        mapped value is emitted instead. ``None`` (default) disables
        normalization — languages pass through unchanged.
    :returns: ``(body, warnings)`` where ``body`` is the rendered Jira
        wiki string (or ``None`` when *section* was not found).
    """
    if heading_promotion not in _HEADING_PROMOTION_TABLES:
        raise ValueError(
            f"heading_promotion must be one of {sorted(_HEADING_PROMOTION_TABLES)}, got {heading_promotion!r}"
        )
    ctx = JiraWikiContext(
        heading_promotion=heading_promotion,
        code_language_map=code_language_map,
    )
    if section is not None:
        target = _slice_section(document, section)
        if target is None:
            return None, []
    else:
        target = document
    if drop_leading_notice:
        target = _drop_leading(target, drop_leading_notice)
    rendered = [_render_block(child, ctx) for child in target.children]
    rendered = [r for r in rendered if r]
    _finalize_warnings(ctx)
    body = ("\n\n".join(rendered).rstrip("\n") + "\n") if rendered else ""
    return body, ctx.warnings


__all__ = [
    "JiraWikiContext",
    "render_jira_wiki",
]
