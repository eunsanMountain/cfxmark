"""Attachment paths never name a file outside the folder they belong to."""

from __future__ import annotations

from pathlib import Path

import pytest

import cfxmark
from cfxmark.exceptions import AssetSecurityError

CODE = "attachment-path-unsafe"
UNSAFE_LOCAL = ["../../../etc/hosts", "/etc/hosts", "~/.ssh/id_x", "..\\x\\y.png", "a/../../b.png", "%2e%2e/x.png"]


@pytest.mark.parametrize("path", UNSAFE_LOCAL)
def test_to_cfx_does_not_list_or_reference_an_unsafe_local_image(path: str) -> None:
    for result in (cfxmark.to_cfx(f"![a]({path})"), cfxmark.to_cfx_artifact(f"![a]({path})")):
        assert result.attachments == ()
        assert "ri:attachment" not in (result.xhtml or "")
        assert result.push_safe is False
        assert [item.code for item in result.diagnostics if item.code == CODE] == [CODE]


def test_relative_image_inside_the_folder_is_listed() -> None:
    """Control."""

    result = cfxmark.to_cfx("![a](assets/x.png) ![b](y%20z.png)")

    assert result.attachments == ("assets/x.png", "y z.png")
    assert result.push_safe is True


@pytest.mark.parametrize("name", ["../outside/z.png", "/abs.png", "~x.png"])
def test_to_md_does_not_list_an_unsafe_attachment_name(name: str) -> None:
    result = cfxmark.to_md(
        f'<p><ac:image><ri:attachment ri:filename="{name}"/></ac:image><ac:image><ri:attachment ri:filename="ok.png"/></ac:image></p>'
    )

    assert result.attachments == ("ok.png",)
    assert result.push_safe is False
    assert [item.code for item in result.diagnostics if item.code == CODE] == [CODE]


def test_from_jira_wiki_does_not_list_an_unsafe_attachment_name() -> None:
    result = cfxmark.from_jira_wiki("!../../../etc/hosts.png! !/abs.png! !ok.png! [^../x.txt]")

    assert result.attachments == ("ok.png",)
    assert len([loss for loss in result.losses if "attachment filename" in loss]) == 3


@pytest.mark.parametrize("strict", [True, False])
def test_resolve_assets_never_writes_outside_asset_dir(tmp_path: Path, strict: bool) -> None:
    base = tmp_path / "lane" / "assets"
    markdown = '![](../victim.png)<!-- cfxmark:asset src="../victim.png" -->\n'

    with pytest.raises(AssetSecurityError):
        cfxmark.resolve_assets(markdown, lambda _name: b"X", asset_dir=base, strict_filenames=strict)

    assert not (tmp_path / "lane" / "victim.png").exists()


def test_resolve_assets_non_strict_still_writes_inside_asset_dir(tmp_path: Path) -> None:
    """Control: the non-strict mode keeps writing ordinary names."""

    base = tmp_path / "assets"
    markdown = '![](img.png)<!-- cfxmark:asset src="img.png" -->\n'

    cfxmark.resolve_assets(markdown, lambda _name: b"X", asset_dir=base, strict_filenames=False)

    assert (base / "img.png").read_bytes() == b"X"
