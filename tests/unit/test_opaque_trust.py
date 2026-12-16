"""Opaque storage in Markdown is honoured only when its origin is trusted.

An opaque block or payload sidecar entry whose id equals the hash of its body
is well formed, but anyone can compute that hash. The managed API honours only
the opaque XML its base artifact produced; the string API and a bare
``to_cfx_artifact`` honour none unless the caller opts in.
"""

from __future__ import annotations

import dataclasses

import pytest

import cfxmark
from cfxmark.opaque import opaque_id_for, serialize_opaque
from cfxmark.parsers.cfx import _parse_fragment_to_element
from cfxmark.xml_ns import ac_attr

UNTRUSTED_CODE = "opaque-content-untrusted"

FOREIGN = (
    '<ac:structured-macro ac:name="widget-x"><ac:plain-text-body>'
    "<![CDATA[payload]]></ac:plain-text-body></ac:structured-macro>"
)
FOREIGN_INLINE = (
    '<ac:structured-macro ac:name="widget-y"><ac:parameter ac:name="src">https://example.invalid/</ac:parameter>'
    "</ac:structured-macro>"
)
PULLED_BLOCK = (
    '<ac:structured-macro ac:name="drawio" ac:schema-version="1" '
    'ac:macro-id="11111111-1111-1111-1111-111111111111"><ac:parameter ac:name="diagramName">d</ac:parameter>'
    "<ac:plain-text-body><![CDATA[blob]]></ac:plain-text-body></ac:structured-macro>"
)
PULLED_INLINE = (
    '<p>see <ac:structured-macro ac:name="status" ac:schema-version="1" '
    'ac:macro-id="22222222-2222-2222-2222-222222222222"><ac:parameter ac:name="title">OK</ac:parameter>'
    "</ac:structured-macro> end</p>"
)


def _live_macros(xhtml: str, name: str) -> int:
    root = _parse_fragment_to_element(xhtml)
    return sum(
        1
        for element in root.iter()
        if isinstance(element.tag, str)
        and element.tag.endswith("}structured-macro")
        and element.get(ac_attr("name")) == name
    )


def _block_markdown(body: str = FOREIGN, ident: str | None = None) -> str:
    return "hello\n\n" + serialize_opaque(body, ident or opaque_id_for(body)) + "\n"


def _sidecar_markdown(body: str = FOREIGN_INLINE, ident: str | None = None) -> str:
    ident = ident or opaque_id_for(body)
    return (
        f"see [here]{{cfx:{ident}}} end\n\n"
        f"<!-- cfxmark:payloads -->\n<!-- {ident}\n{body}\n-->\n<!-- /cfxmark:payloads -->\n"
    )


def _untrusted(diagnostics: tuple[cfxmark.ConversionDiagnostic, ...]) -> list[cfxmark.ConversionDiagnostic]:
    return [item for item in diagnostics if item.code == UNTRUSTED_CODE]


# ---------------------------------------------------------------------------
# String API and bare artifact API: off by default
# ---------------------------------------------------------------------------


def test_to_cfx_does_not_honour_hash_valid_opaque_block_by_default() -> None:
    result = cfxmark.to_cfx(_block_markdown())

    assert _live_macros(result.xhtml or "", "widget-x") == 0
    assert result.push_safe is False
    found = _untrusted(result.diagnostics)
    assert len(found) == 1
    assert found[0].blocking


def test_to_cfx_reports_one_diagnostic_per_untrusted_block() -> None:
    second = FOREIGN.replace("payload", "other")
    markdown = _block_markdown() + "\n" + serialize_opaque(second, opaque_id_for(second)) + "\n"

    result = cfxmark.to_cfx(markdown)

    assert len(_untrusted(result.diagnostics)) == 2


def test_to_cfx_does_not_honour_hash_valid_payload_sidecar_by_default() -> None:
    for markdown in (_sidecar_markdown(), _sidecar_markdown().replace("]{cfx:", "](cfx:").replace("} end", ") end")):
        result = cfxmark.to_cfx(markdown)

        assert _live_macros(result.xhtml or "", "widget-y") == 0
        assert result.push_safe is False
        assert len(_untrusted(result.diagnostics)) == 1


def test_bare_to_cfx_artifact_does_not_honour_opaque_by_default() -> None:
    for markdown, name in ((_block_markdown(), "widget-x"), (_sidecar_markdown(), "widget-y")):
        artifact = cfxmark.to_cfx_artifact(markdown)

        assert _live_macros(artifact.xhtml, name) == 0
        assert artifact.push_safe is False
        assert len(_untrusted(artifact.diagnostics)) == 1


def test_explicit_opt_in_restores_hash_authenticated_opaque() -> None:
    result = cfxmark.to_cfx(_block_markdown(), trust_opaque=True)
    artifact = cfxmark.to_cfx_artifact(_sidecar_markdown(), trust_opaque=True)

    assert _live_macros(result.xhtml or "", "widget-x") == 1
    assert result.push_safe is True
    assert not _untrusted(result.diagnostics)
    assert _live_macros(artifact.xhtml, "widget-y") == 1
    assert not _untrusted(artifact.diagnostics)


@pytest.mark.parametrize("trust_opaque", [False, True])
def test_wrong_id_still_degrades_to_text(trust_opaque: bool) -> None:
    result = cfxmark.to_cfx(_block_markdown(ident="op-00000000"), trust_opaque=trust_opaque)

    assert _live_macros(result.xhtml or "", "widget-x") == 0
    assert not _untrusted(result.diagnostics)


def test_legacy_string_round_trip_needs_the_opt_in() -> None:
    options = cfxmark.ConversionOptions(profile="legacy")
    storage = "<p>x</p>" + PULLED_BLOCK
    markdown = cfxmark.to_md(storage, options=options).markdown or ""

    refused = cfxmark.to_cfx(markdown, options=options)
    trusted = cfxmark.to_cfx(markdown, options=options, trust_opaque=True)

    assert _live_macros(refused.xhtml or "", "drawio") == 0
    assert refused.push_safe is False
    assert trusted.xhtml == storage


# ---------------------------------------------------------------------------
# Managed API: honour exactly what the base artifact produced
# ---------------------------------------------------------------------------


def _managed(storage: str, edit: str, *, profile: str, strip: bool) -> cfxmark.CfxArtifact:
    options = cfxmark.ConversionOptions(profile=profile)  # type: ignore[arg-type]
    pulled = cfxmark.to_md_artifact(storage, options=options)
    base = dataclasses.replace(pulled, protected_regions=(), remote_subtrees=()) if strip else pulled
    return cfxmark.to_cfx_artifact(
        edit.replace("{base}", base.markdown),
        presentation=base.presentation,
        base_artifact=base,
        splice_source=storage,
        options=options,
    )


@pytest.mark.parametrize("profile", ["legacy", "editable"])
@pytest.mark.parametrize("strip", [False, True])
def test_managed_candidate_refuses_opaque_block_the_base_did_not_produce(profile: str, strip: bool) -> None:
    storage = "<p>real</p>"
    candidate = _managed(
        storage, "{base}\n\n" + serialize_opaque(FOREIGN, opaque_id_for(FOREIGN)) + "\n", profile=profile, strip=strip
    )

    assert _live_macros(candidate.xhtml, "widget-x") == 0
    assert candidate.push_safe is False
    assert _untrusted(candidate.diagnostics)
    with pytest.raises(cfxmark.CfxmarkError):
        cfxmark.validate_managed_cfx_artifact(
            candidate,
            source_storage=storage,
            options=cfxmark.ConversionOptions(profile=profile),  # type: ignore[arg-type]
        )


@pytest.mark.parametrize("profile", ["legacy", "editable"])
def test_managed_candidate_refuses_payload_the_base_did_not_produce(profile: str) -> None:
    storage = PULLED_INLINE
    ident = opaque_id_for(FOREIGN_INLINE)
    entry = f"<!-- cfxmark:payloads -->\n<!-- {ident}\n{FOREIGN_INLINE}\n-->"

    def edit(markdown: str) -> str:
        assert markdown.count("<!-- cfxmark:payloads -->") == 1
        return f"more [x](cfx:{ident})\n\n" + markdown.replace("<!-- cfxmark:payloads -->", entry)

    options = cfxmark.ConversionOptions(profile=profile)  # type: ignore[arg-type]
    pulled = cfxmark.to_md_artifact(storage, options=options)
    base = dataclasses.replace(pulled, protected_regions=(), remote_subtrees=())
    candidate = cfxmark.to_cfx_artifact(
        edit(base.markdown),
        presentation=base.presentation,
        base_artifact=base,
        splice_source=storage,
        options=options,
    )

    assert _live_macros(candidate.xhtml, "status") == 1
    assert _live_macros(candidate.xhtml, "widget-y") == 0
    assert candidate.push_safe is False
    assert len(_untrusted(candidate.diagnostics)) == 1


def _second_sidecar(body: str, ident: str) -> str:
    return f"\n\n<!-- cfxmark:payloads -->\n<!-- {ident}\n{body}\n-->\n<!-- /cfxmark:payloads -->\n"


def _wrong_id_entry(markdown: str, body: str, ident: str) -> str:
    assert markdown.count("<!-- cfxmark:payloads -->") == 1
    return markdown.replace("<!-- cfxmark:payloads -->", f"<!-- cfxmark:payloads -->\n<!-- {ident}\n{body}\n-->")


_WRONG_ID = "op-00000000"
_PAYLOAD_EDITS = {
    "second-sidecar": lambda markdown: (
        f"more [x]{{cfx:{opaque_id_for(FOREIGN_INLINE)}}} end\n\n"
        + markdown
        + _second_sidecar(FOREIGN_INLINE, opaque_id_for(FOREIGN_INLINE))
    ),
    "id-not-of-body": lambda markdown: (
        f"more [x]{{cfx:{_WRONG_ID}}} end\n\n" + _wrong_id_entry(markdown, FOREIGN_INLINE, _WRONG_ID)
    ),
}


@pytest.mark.parametrize("profile", ["legacy", "editable"])
@pytest.mark.parametrize("strip", [False, True])
@pytest.mark.parametrize("edit", sorted(_PAYLOAD_EDITS))
def test_managed_candidate_reports_every_payload_entry_it_does_not_honour(profile: str, strip: bool, edit: str) -> None:
    """A sidecar entry is never dropped silently: it is reported like an untrusted block."""

    storage = PULLED_INLINE
    options = cfxmark.ConversionOptions(profile=profile)  # type: ignore[arg-type]
    pulled = cfxmark.to_md_artifact(storage, options=options)
    base = dataclasses.replace(pulled, protected_regions=(), remote_subtrees=()) if strip else pulled

    candidate = cfxmark.to_cfx_artifact(
        _PAYLOAD_EDITS[edit](base.markdown),
        presentation=base.presentation,
        base_artifact=base,
        splice_source=storage,
        options=options,
    )

    assert _live_macros(candidate.xhtml, "widget-y") == 0
    assert candidate.push_safe is False
    assert len(_untrusted(candidate.diagnostics)) == 1
    assert ("opaque-content-untrusted", "fatal") in {
        (occurrence.code, occurrence.effect) for occurrence in candidate.migration_report.occurrences
    }
    with pytest.raises(cfxmark.CfxmarkError):
        cfxmark.validate_managed_cfx_artifact(candidate, source_storage=storage, options=options)


@pytest.mark.parametrize("trust_opaque", [False, True])
def test_string_api_payload_entries_outside_the_rule(trust_opaque: bool) -> None:
    """Without trust every unhonoured entry is reported; the opt-in keeps the previous silent rule."""

    ident = opaque_id_for(FOREIGN_INLINE)
    wrong_id = _sidecar_markdown(ident=_WRONG_ID)
    second = f"a [x]{{cfx:{ident}}} b\n\n<!-- cfxmark:payloads -->\n<!-- /cfxmark:payloads -->" + _second_sidecar(
        FOREIGN_INLINE, ident
    )

    for markdown in (wrong_id, second):
        result = cfxmark.to_cfx(markdown, trust_opaque=trust_opaque)

        assert _live_macros(result.xhtml or "", "widget-y") == 0
        assert len(_untrusted(result.diagnostics)) == (0 if trust_opaque else 1)


@pytest.mark.parametrize("profile", ["legacy", "editable"])
@pytest.mark.parametrize("strip", [False, True])
@pytest.mark.parametrize("storage", ["<p>x</p>" + PULLED_BLOCK, PULLED_INLINE])
def test_managed_pulled_opaque_round_trips_byte_for_byte(profile: str, strip: bool, storage: str) -> None:
    """Positive control: genuine pulled macros keep their exact storage."""

    if profile == "editable" and strip and storage.endswith(PULLED_BLOCK):
        pytest.skip("editable projects a body macro as a protected region; stripping it is a migration")
    options = cfxmark.ConversionOptions(profile=profile)  # type: ignore[arg-type]

    candidate = _managed(storage, "{base}", profile=profile, strip=strip)

    assert candidate.xhtml == storage
    assert candidate.push_safe is True
    assert not _untrusted(candidate.diagnostics)
    cfxmark.validate_managed_cfx_artifact(candidate, source_storage=storage, options=options)


def test_managed_base_without_splice_source_uses_the_base_allowlist() -> None:
    options = cfxmark.ConversionOptions(profile="legacy")
    storage = "<p>x</p>" + PULLED_BLOCK
    pulled = cfxmark.to_md_artifact(storage, options=options)
    edited = pulled.markdown + "\n\n" + serialize_opaque(FOREIGN, opaque_id_for(FOREIGN)) + "\n"

    candidate = cfxmark.to_cfx_artifact(edited, base_artifact=pulled, options=options)

    assert _live_macros(candidate.xhtml, "drawio") == 1
    assert _live_macros(candidate.xhtml, "widget-x") == 0
    assert len(_untrusted(candidate.diagnostics)) == 1


def test_managed_allowlist_comes_from_parsed_storage_not_from_markdown_text() -> None:
    """Storage text that the pull rendered as a well-formed opaque block is not an opaque node."""

    from xml.sax.saxutils import escape

    block = serialize_opaque(FOREIGN, opaque_id_for(FOREIGN))
    language = "text\n```\n\n" + block + "\n\n```text"
    storage = (
        '<ac:structured-macro ac:name="code"><ac:parameter ac:name="language">'
        f"{escape(language)}</ac:parameter><ac:plain-text-body><![CDATA[x]]></ac:plain-text-body>"
        "</ac:structured-macro>"
    )
    options = cfxmark.ConversionOptions(profile="legacy")
    pulled = cfxmark.to_md_artifact(storage, options=options)

    candidate = cfxmark.to_cfx_artifact(
        pulled.markdown,
        base_artifact=pulled,
        splice_source=storage,
        presentation=pulled.presentation,
        options=options,
    )

    assert _live_macros(candidate.xhtml, "widget-x") == 0
