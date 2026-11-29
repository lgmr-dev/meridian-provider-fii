PLUGIN_ID = "meridian-provider-fii"
VERSION = "0.2.0"
FAMILY = "market-data"
CONTRACT_VERSION = "1.0.0"
CONTRACT_REVISION = "68a138cae2e4d343007a45757e93c7ee2b5796834b2fd72f1e6ccf7f0666a4d8"
OPERATIONS = ("fund_fundamentals",)
MAX_CONCURRENCY = 8

PROVIDER_PLUGIN = {
    "id": PLUGIN_ID,
    "version": VERSION,
    "contract_version": CONTRACT_VERSION,
    "contract_revision": CONTRACT_REVISION,
}


def manifest() -> dict:
    return {
        "id": PLUGIN_ID,
        "family": FAMILY,
        "version": VERSION,
        "contract_version": CONTRACT_VERSION,
        "contract_revision": CONTRACT_REVISION,
        "capabilities": {"operations": list(OPERATIONS), "max_concurrency": MAX_CONCURRENCY},
    }
