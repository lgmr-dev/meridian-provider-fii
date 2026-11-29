import json
from functools import cache
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.jsonschema import DRAFT202012

ROOT = Path(__file__).resolve().parents[2] / "contracts"
FILES = {
    "plugin-runtime": "plugin-runtime/v1/openapi.json",
    "market-data": "market-data/v1/openapi.json",
}
BASE = "https://contracts.invalid/"


@cache
def _registry() -> Registry:
    resources = []
    for relative in FILES.values():
        document = json.loads((ROOT / relative).read_text(encoding="utf-8"))
        resources.append((BASE + relative, Resource.from_contents(document, default_specification=DRAFT202012)))
    return Registry().with_resources(resources)


def errors(family: str, schema: str, instance: object) -> list[str]:
    reference = {"$ref": f"{BASE}{FILES[family]}#/components/schemas/{schema}"}
    validator = Draft202012Validator(reference, registry=_registry())
    return [error.message for error in validator.iter_errors(instance)]
