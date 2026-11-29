import hashlib
import json
from pathlib import Path

from meridian_provider_fii import identity

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"


def _text(relative: str) -> bytes:
    return (CONTRACTS / relative).read_bytes().replace(b"\r\n", b"\n")


def test_the_pinned_market_data_revision_is_the_hash_of_the_vendored_contract_text():
    revision = hashlib.sha256(
        _text("plugin-runtime/v1/openapi.json") + _text("market-data/v1/openapi.json")
    ).hexdigest()
    stated = json.loads(_text("market-data/v1/contract.json"))
    assert stated == {
        "family": identity.FAMILY,
        "contract_version": identity.CONTRACT_VERSION,
        "status": "frozen",
        "revision": revision,
    }
    assert revision == identity.CONTRACT_REVISION


def test_the_pinned_runtime_revision_is_the_hash_of_the_vendored_runtime_text():
    stated = json.loads(_text("plugin-runtime/v1/contract.json"))
    assert stated["revision"] == hashlib.sha256(_text("plugin-runtime/v1/openapi.json")).hexdigest()


def test_the_manifest_declares_only_operations_of_the_market_data_family():
    document = json.loads(_text("market-data/v1/openapi.json"))
    family_operations = {operation["operationId"] for path in document["paths"].values() for operation in path.values()}
    assert set(identity.OPERATIONS) <= family_operations
