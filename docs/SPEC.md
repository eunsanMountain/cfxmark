# cfxmark conversion spec

This document is the authoritative reference for what cfxmark
guarantees about every construct it knows. Constructs are graded
**I**, **II**, or **III** (see [`REQUIREMENTS.md`](REQUIREMENTS.md));
this file enumerates each grade-I and grade-II construct and lists
the grade-III escape hatches.

## Conventions

* `<ac:>` is `xmlns:ac="http://atlassian.com/content"`.
* `<ri:>` is `xmlns:ri="http://atlassian.com/resource/identifier"`.
* "Lossless after canonicalization" is a construct-level claim for the
  supported mapping table and means
  `cfxmark.canonicalize_cfx(original) == cfxmark.canonicalize_cfx(round_tripped)`
  — not byte-for-byte equality of the raw XML, since Confluence
  injects volatile attributes and editor cosmetics that have no
  semantic role. It is not a blanket authorization to publish an edited
  remote page.
* Volatile attributes stripped during canonicalization:
  `ac:macro-id`, `ac:local-id`, `ac:schema-version`, `ac:thumbnail`,
  `ac:border`, `ac:align`, `ri:version-at-save`, `data-uuid`,
  `data-highlight-colour`.

## Managed conversion and informed migration

The public artifact pipeline distinguishes five values:

* **S0** — fresh remote storage.
* **M0** — deterministic baseline Markdown derived from S0.
* **C0** — baseline candidate rendered from M0.
* **M1** — user-edited Markdown.
* **C1** — final candidate rendered from M1.

`to_md_artifact(S0)` returns both `markdown` and `managed_markdown`.
`markdown` is the body used by source ranges and source maps.
`managed_markdown` is the user-file projection with disclosure, summary, and
per-occurrence comments. Prefixing the latter does not move ranges recorded
against the former.

The artifact's `migration_report` classifies actual diagnostic producers.
Every `MigrationOccurrence.occurrence_id` is derived from the source storage
hash, diagnostic code, stable location identity, and ordinal. A code absent
from the producer inventory is not automatically exempt or equivalent. An
occurrence ID reused across different physical locations is preserved as an
ambiguity and makes the candidate fatal; aggregation never turns that collision
into one consent atom.

Calling `to_cfx_artifact(M1, base_artifact=..., splice_source=S0)` creates a
managed candidate and independently derives:

* Markdown edit operations from M0 -> M1;
* atomic migration occurrences from S0 -> C0; and
* the complete storage-leaf diff from S0 -> C1.

The bidirectional storage source map must attribute every final changed leaf
to exactly one owner: an actual edit operation ID or an actual migration
occurrence ID. Delete ownership retains a tombstone identity. Move ownership
is accepted only for globally unique correspondence. Zero owners, multiple
owners, migration/user overlap, incomplete or ambiguous maps, duplicate
identity, and move-plus-edit ambiguity are fatal. Stage membership alone is
not ownership evidence.

The immutable `ownership_proof` contains fingerprints for S0/M0/C0/M1/C1,
converter and profile, source leaf snapshots, intended and migration-owned
changes, unclassified/multiply-owned/overlapping changes, and fatal diagnostic
codes. `validate_managed_cfx_artifact(candidate, source_storage=fresh_s0,
options=options)`
rebuilds the semantic matcher and source-map claims from the candidate
document, binds every intended leaf to the independently derived edit
operation, requires an exact fresh-source match, and rejects a demoted,
incomplete, or fatal envelope before publication. A stored owner ID or stage
diff membership is not accepted as its own attribution witness.

Unknown or opaque content therefore has two explicit contracts. The legacy
profile can re-emit a verified opaque XML payload while its markers remain
valid. Editable/managed projections either splice source-bound content with a
complete proof or report the resulting migration; they do not silently treat
opaque preservation as universal.

## Grade I — Native CommonMark / GFM

| Markdown | Confluence storage | Notes |
|---|---|---|
| `# Title` … `###### Title` | `<h1>...</h1>` … `<h6>...</h6>` | Six levels. Setext headings normalised to ATX. Headings containing `<br/>` split into heading + paragraph. A line break in heading text is written as `&#10;` so the heading stays on one line. |
| Plain paragraph | `<p>...</p>` | Empty paragraphs dropped on both sides. |
| `**bold**` | `<strong>...</strong>` | Falls back to inline `<strong>` HTML when CJK adjacency would break the CommonMark boundary rule. |
| `*italic*` | `<em>...</em>` | Same fallback as `**bold**`. |
| `` `code` `` | `<code>...</code>` | Backtick runs are doubled if the content contains a backtick. `\|` inside `<code>` collapses to `|` (GFM table-cell limitation). |
| `~~struck~~` | `<del>...</del>` | GFM extension. |
| `[text](url)` | `<a href="url">text</a>` | `title` is preserved and double-quotes inside it are backslash-escaped. The target must be relative or use `http`, `https` or `mailto`; any other target is removed (the text stays) with the blocking `url-scheme-disallowed` diagnostic, unless the managed base artifact already held that exact target. |
| `![alt](url)` | `<ac:image><ri:url ri:value="url"/></ac:image>` | External URL. Same scheme rule as links; a disallowed image is removed. |
| `![alt](path)` | `<ac:image><ri:attachment ri:filename="path"/></ac:image>` | Local file. Path also surfaces in `result.attachments`. Asset marker emitted (see Asset markers). |
| `![alt](path#cfxmark:w=300,h=200)` | `<ac:image ac:width="300" ac:height="200">…</ac:image>` | Image dimensions encoded in the URL fragment for clean Markdown. |
| `- item` (nested OK) | `<ul><li>...</li></ul>` | Bullet marker normalised to `-`. Singleton-paragraph `<li><p>X</p></li>` flattens to `<li>X</li>`. |
| `1. item` | `<ol><li>...</li></ol>` | Ordered lists carry their `start` index. |
| `> quote` | `<blockquote><p>...</p></blockquote>` | Multi-line quotes supported. |
| `---` | `<hr/>` | |
| `\| a \| b \|` table | `<table><thead><tr>...</tr></thead><tbody>...</tbody></table>` | Simple GFM tables — see "Tables" below for `colspan` / `rowspan` and multi-paragraph cells. |
| ` ```lang\n…\n``` ` | `<ac:structured-macro ac:name="code">…<ac:plain-text-body>` CDATA `</ac:plain-text-body></ac:structured-macro>` | The HTML form `<pre><code>...</code></pre>` is canonicalized to the macro form. Cosmetic params (`linenumbers`, `theme`, …) are stripped. A code language outside `[A-Za-z0-9_+.#-]` cannot be a fence info string: from storage the block is preserved as opaque, from Jira wiki the language is dropped with a warning. |
| HTML entities (`&amp;` `&lt;` `&gt;` `&quot;` `&nbsp;` …) | Same / Unicode | Entities outside the XML-safe set are decoded to Unicode before parsing. CDATA contents are exempted. A name that expands to `<`, `>`, `&`, `"` or `'` (such as `&LT;`) is read as that text, not as markup. |
| `<br/>` (HTML) | `<br/>` | Inside paragraphs and table cells. Lone `<br/>` inside an empty cell is canonicalized away. |

### Tables in detail

* **Simple GFM tables** — pipe syntax with `---` separator row.
* **`colspan`** — encoded in Markdown as a continuation cell with the
  literal `<` character (MultiMarkdown convention):
  ```markdown
  | a | b | c |
  | --- | --- | --- |
  | spans 2 columns | < | x |
  ```
* **`rowspan`** — same idea with `^`:
  ```markdown
  | a | b |
  | --- | --- |
  | spans down | x |
  | ^ | y |
  ```
* **Multi-paragraph cells** — Confluence's `<td><p>X</p><p>Y</p></td>`
  is flattened to inline content joined by `<br>` HTML tags. GFM
  passes `<br>` through verbatim, so the cell renders as two lines.
* **Cells with `<div>` wrappers** — Confluence's editor often wraps
  cell content in `<div class="content-wrapper">`. The wrapper is
  unwrapped during conversion and canonicalization. A div is a block,
  so content before, inside and after it lands on separate lines
  joined by `<br>`, like a multi-paragraph cell.
* **Cells with embedded macros / images / lists** — emit through the
  inline opaque mechanism (see below) so the rest of the table stays
  native.

## Grade II — Directive macros

Each directive macro is rendered in Markdown as a pandoc-style
fenced div:

```
::: name key="value" key="value"
<body markdown>
:::
```

| Confluence macro | Directive | Notes |
|---|---|---|
| `info` | `::: info` | Optional `title` parameter. Rich-text body. |
| `note` | `::: note` | Same shape as `info`. |
| `warning` | `::: warning` | |
| `tip` | `::: tip` | |
| `jira` | `::: jira` | Empty body. Parameters carry `key`, `jqlQuery`, `server`, etc. |
| `expand` | `::: expand title="…"` | Collapsible panel with rich-text body. |
| `toc` | `::: toc maxLevel="2"` | Empty body. Renders as Confluence's table-of-contents macro. |

Parameter values are double-quoted. Inside a value, `\\`, `\"`, `\n`
and `\r` stand for a backslash, a double quote, a line feed and a
carriage return, so a value never spans lines. Any other backslash is
literal. The same rule applies to inline macros such as
`{{jira key="…"}}`.

The default registry lives in `cfxmark.macros.builtins`. Custom
macros are added via `MacroRegistry.register(handler)`.

## Grade III — Opaque preservation

Anything not on the lists above is captured verbatim through one of
the opaque mechanisms documented in [`OPAQUE.md`](OPAQUE.md):

* **Block opaque** — sentinel-wrapped fenced code block. Used for
  `<ac:structured-macro>` invocations whose `ac:name` is not in the
  registry, `<table>` with non-cell-span structural problems,
  `<pre><code>` with embedded non-text elements.
* **Inline opaque** — short `[label](cfx:op-XXXXXXXX)` link with the
  XML payload stored in a `cfxmark:payloads` sidecar at the bottom
  of the document. Used for unknown elements that appear in inline
  position (user mentions, inline jira issue references, …) so the
  surrounding paragraph stays native Markdown.

In the legacy profile, an intact and verified opaque block is re-emitted
byte-for-byte, including the `ac:macro-id` UUID. Confluence therefore treats
that re-emitted macro as the same instance. Editable/managed profiles report
unsupported content and bind any accepted source splice to the managed proof
described above.

## Asset markers

Local-attachment images are emitted with a metadata marker that the
caller can resolve later:

```markdown
![](image-3.png#cfxmark:w=700)<!-- cfxmark:asset src="image-3.png" -->
```

`cfxmark.resolve_assets(md, fetcher, mode="sidecar"|"inline")` reads
the markers, calls `fetcher` to download bytes, and either saves
them to a sidecar directory (with relative-path links) or embeds
them as `data:` URIs. The marker is preserved in both cases, so the
resolution is idempotent and a subsequent `to_cfx` always recovers
the original Confluence filename.

## Header notice

When a converted Markdown document contains any opaque or directive
construct, cfxmark prepends a single-line `<!-- cfxmark:notice ... -->`
HTML comment to the top of the document. The comment explains the
marker conventions to humans and AI agents and asks them not to
edit the markers. It is invisible in any Markdown viewer.

## Security hardening

* Inputs containing `<!DOCTYPE>` or `<!ENTITY>` declarations are
  refused before lxml parses them, blocking XXE and billion-laughs
  attacks.
* The lxml parser is configured with `no_network=True`,
  `load_dtd=False`, `huge_tree=False`.
* Opaque sentinels carry a SHA-256 fingerprint. A user typing the
  literal sentinel sequence in their own Markdown does **not** get
  silently re-interpreted as an opaque block; the verification fails
  and the region falls back to plain text.

## Known limitations (as of v0.2)

* **Macro handler API leaks lxml.** Custom `MacroHandler`
  implementations receive and return `lxml.etree._Element` objects
  directly. A thin `MacroBody` adapter is planned for v0.3.
* **HTML comments in Markdown** are dropped with a warning, with the
  exception of cfxmark's own opaque / asset / header markers.
  Confluence drops them on save anyway.
* **Image dimensions ride in the URL fragment.** If the original
  image URL already had a fragment, cfxmark appends with `&`. Do
  not use a `#cfxmark:` fragment for any other purpose.
* **`<th scope="...">`, `<td title="...">`** attributes are stripped
  during canonicalization since Markdown cannot preserve them.

## What does NOT round-trip

| Construct | Behaviour | Reason |
|---|---|---|
| HTML comments in Markdown (other than cfxmark markers) | Dropped with warning | Confluence strips them on save anyway. |
| Inline HTML other than `<strong>` `<em>` `<code>` `<del>` `<s>` `<br>` and the recognised cfxmark markers | Dropped with warning | No reliable Confluence equivalent. |
| Images inside `<pre><code>` | Whole `<pre>` becomes opaque | Cannot be represented in a Markdown code fence. |
| `<span style="color:#aaa">` (non-default colours) and other inline span styling | Style stripped, contents preserved | Markdown has no inline colour syntax. |
| `<ac:structured-macro>` macros not in the default registry (`status`, `drawio`, custom plugins, …) | Captured as opaque (block or inline) | Promote to grade II by registering a `MacroHandler`. |
