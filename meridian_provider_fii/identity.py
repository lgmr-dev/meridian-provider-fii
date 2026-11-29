PLUGIN_ID = "meridian-provider-fii"
VERSION = "0.1.2"
FAMILY = "market-data"
CONTRACT_VERSION = "1.0.0"
CONTRACT_REVISION = "172718857d1cefa4f74970482d8675c67271328f985fc38ddf3ac913ef2731a5"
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
