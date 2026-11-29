import hashlib
import os
import tarfile
from pathlib import Path

import pytest

from meridian_provider_fii import identity
from tests.support.contract_schema import errors
from tools import build_archive
from tools.build_archive import COMMAND, SUMS_NAME, ArchiveError, build, plugin_json

TARGET = "x86_64-unknown-linux-gnu"


def _payload(root: Path) -> Path:
    payload = root / "payload"
    (payload / "_internal").mkdir(parents=True)
    executable = payload / "meridian-provider-fii"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    (payload / "_internal" / "library.so").write_bytes(b"synthetic library")
    (payload / "_internal" / "alias.so").symlink_to("library.so")
    return payload


def _analysis(root: Path) -> Path:
    import bs4
    import requests

    analysis = root / "analysis"
    analysis.mkdir()
    entries = [("bs4", bs4.__file__, "PYMODULE"), ("requests", requests.__file__, "PYMODULE")]
    (analysis / "PYZ-00.toc").write_text(repr(("PYZ-00.pyz", entries)), encoding="utf-8")
    (analysis / "COLLECT-00.toc").write_text(repr((entries[:1], [])), encoding="utf-8")
    (analysis / "EXE-00.toc").write_text(repr(("meridian-provider-fii", [])), encoding="utf-8")
    return analysis


def _extract(archive: Path, destination: Path) -> Path:
    with tarfile.open(archive, "r:gz") as bundle:
        bundle.extractall(destination, filter="data")
    return destination


def test_the_archive_holds_the_payload_contracts_plugin_json_and_sums(tmp_path):
    archive, digest = build(_payload(tmp_path), _analysis(tmp_path), tmp_path / "out", TARGET)
    assert archive.name == f"meridian-provider-fii-{identity.VERSION}-{TARGET}.tar.gz"
    assert digest == hashlib.sha256(archive.read_bytes()).hexdigest()
    root = _extract(archive, tmp_path / "version")
    sums = (root / SUMS_NAME).read_text(encoding="utf-8")
    lines = sums.splitlines()
    paths = [line.split("  ", 1)[1] for line in lines]
    assert sums.endswith("\n") and paths == sorted(paths, key=lambda path: path.encode("utf-8"))
    assert SUMS_NAME not in paths
    notices = {path for path in paths if path.startswith("licenses/")}
    assert {path.split("/")[1] for path in notices} == {"beautifulsoup4", "requests", "python"}
    assert {
        "licenses/beautifulsoup4/LICENSE",
        "licenses/requests/NOTICE",
        "licenses/python/LICENSE.openssl-3.txt",
    } <= notices
    assert set(paths) - notices == {
        COMMAND,
        "LICENSE",
        "bin/meridian-provider-fii/_internal/alias.so",
        "bin/meridian-provider-fii/_internal/library.so",
        "contracts/LICENSE",
        "contracts/market-data/v1/openapi.json",
        "contracts/plugin-runtime/v1/openapi.json",
        "plugin.json",
    }
    assert "link:library.so  bin/meridian-provider-fii/_internal/alias.so" in lines
    assert os.access(root / COMMAND, os.X_OK)
    assert build_archive.build_sums(root).decode("utf-8") == sums
    vendored = Path(build_archive.ROOT) / "contracts" / "market-data" / "v1" / "openapi.json"
    assert (root / "contracts/market-data/v1/openapi.json").read_bytes() == vendored.read_bytes()


def test_the_archive_names_no_owner_of_the_build_machine(tmp_path):
    archive, _ = build(_payload(tmp_path), _analysis(tmp_path), tmp_path / "out", TARGET)
    with tarfile.open(archive, "r:gz") as bundle:
        owners = {(member.uid, member.gid, member.uname, member.gname) for member in bundle.getmembers()}
    assert owners == {(0, 0, "", "")}


def test_plugin_json_follows_the_contract_and_the_host_rules():
    document = plugin_json(TARGET)
    assert errors("plugin-runtime", "PluginJson", document) == []
    assert document["binding"] == {"auxiliary": "fii_fundamentals"}
    assert (document["grants"], document["credentials"], document["external_tools"]) == (["plugin_cache"], {}, [])
    assert (document["contract_version"], document["contract_revision"]) == (
        identity.CONTRACT_VERSION,
        identity.CONTRACT_REVISION,
    )


@pytest.mark.parametrize(
    ("name", "link", "message"),
    [
        ("absolute.so", "/etc/hosts", "leaves"),
        ("outside.so", "../../../../outside", "leaves"),
        ("through.so", "dir_link/../../../../outside", "resolves"),
    ],
)
def test_a_link_that_can_leave_the_version_directory_fails_the_build(tmp_path, name, link, message):
    payload = _payload(tmp_path)
    (payload / "_internal" / "dir_link").symlink_to(".")
    (payload / "_internal" / name).symlink_to(link)
    with pytest.raises(ArchiveError, match=message):
        build(payload, _analysis(tmp_path), tmp_path / "out", TARGET)


def test_a_payload_without_the_executable_fails_the_build(tmp_path):
    payload = _payload(tmp_path)
    (payload / "meridian-provider-fii").unlink()
    with pytest.raises(ArchiveError, match="executable"):
        build(payload, _analysis(tmp_path), tmp_path / "out", TARGET)


def test_a_link_in_a_form_that_extraction_changes_is_written_in_normal_form(tmp_path):
    payload = _payload(tmp_path)
    (payload / "_internal" / "dotted.so").symlink_to("./library.so")
    archive, _ = build(payload, _analysis(tmp_path), tmp_path / "out", TARGET)
    root = _extract(archive, tmp_path / "version")
    assert os.readlink(root / "bin/meridian-provider-fii/_internal/dotted.so") == "library.so"
    assert build_archive.build_sums(root) == (root / SUMS_NAME).read_bytes()


def test_a_bundled_site_package_file_without_a_distribution_fails_the_build(tmp_path):
    import bs4

    analysis = _analysis(tmp_path)
    stray = Path(bs4.__file__).resolve().parents[1] / "no_distribution_owns_this.py"
    entries = [("stray", str(stray), "PYMODULE")]
    (analysis / "COLLECT-00.toc").write_text(repr((entries, [])), encoding="utf-8")
    with pytest.raises(ArchiveError, match="belongs to no installed distribution"):
        build(_payload(tmp_path), analysis, tmp_path / "out", TARGET)


def test_a_bundled_file_from_an_unknown_place_fails_the_build(tmp_path):
    analysis = _analysis(tmp_path)
    (analysis / "EXE-00.toc").write_text(repr([("libz.so.1", "/usr/lib/libz.so.1", "BINARY")]), encoding="utf-8")
    with pytest.raises(ArchiveError, match="comes from outside"):
        build(_payload(tmp_path), analysis, tmp_path / "out", TARGET)
