import hashlib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SOURCE_SHA = "ad62666e831c7dbf907a88bd5d5393108ea9a908"
SOURCE_BLOBS = {
    "server/fii_scraper.py": "ad6883315c06041dbbeb36f8b8e360fb85fce0d6",
    "tests/test_fii_scraper.py": "1f71bce54180a59ffb3a532ff0168c1e7a368fa9",
}
DISPLAY_TEXT_RULE_SHA256 = "09898894c9776075a520f08ee987d2dcb19005407a45b9868bdebe7125190dd9"


def _git_blob_id(path: Path) -> str:
    data = path.read_bytes()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


@pytest.mark.parametrize("relative", sorted(SOURCE_BLOBS))
def test_copied_file_is_the_blob_of_the_meridian_source_sha(relative):
    assert _git_blob_id(ROOT / relative) == SOURCE_BLOBS[relative], (
        f"{relative} differs from Meridian {SOURCE_SHA}. A change to the copied code changes the FII path "
        "that the plug-in must keep equal to Meridian, so it needs an owner decision."
    )


def test_display_text_rule_keeps_its_reviewed_bytes():
    digest = hashlib.sha256((ROOT / "server" / "stock_selection_contract.py").read_bytes()).hexdigest()
    assert digest == DISPLAY_TEXT_RULE_SHA256
