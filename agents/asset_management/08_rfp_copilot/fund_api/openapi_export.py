"""Export the fund API contract as OpenAPI 3.0.3 for Azure API Management import.

FastAPI emits OpenAPI 3.1, where optional fields are ``anyOf: [X, {type: null}]``.
This module rewrites those to the 3.0 ``nullable`` form so the APIM importer
and the MCP tool schemas it derives stay simple and predictable.

    python -m fund_api.openapi_export          (from agents/asset_management/08_rfp_copilot)
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path

TARGET = Path(__file__).resolve().parents[4] / "infra" / "scenarios" / "rfp-copilot" / "fund-api.openapi.json"


def _downgrade(node):
    if isinstance(node, dict):
        variants = node.get("anyOf")
        if isinstance(variants, list) and any(v == {"type": "null"} for v in variants):
            remaining = [v for v in variants if v != {"type": "null"}]
            merged = {k: v for k, v in node.items() if k != "anyOf"}
            if len(remaining) == 1:
                merged.update(_downgrade(remaining[0]))
            else:
                merged["anyOf"] = [_downgrade(v) for v in remaining]
            merged["nullable"] = True
            node = merged
        node = dict(node)
        # JSON Schema 2020 numeric bounds -> OpenAPI 3.0 boolean form.
        for exclusive, bound in (("exclusiveMinimum", "minimum"), ("exclusiveMaximum", "maximum")):
            value = node.get(exclusive)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                node[bound] = value
                node[exclusive] = True
        return {k: _downgrade(v) for k, v in node.items()}
    if isinstance(node, list):
        return [_downgrade(v) for v in node]
    return node


def build_spec() -> dict:
    os.environ.setdefault("WOODGROVE_BACKEND_KEY", "export-only")
    from .app import app

    spec = copy.deepcopy(app.openapi())
    spec = _downgrade(spec)
    spec["openapi"] = "3.0.3"
    spec.pop("servers", None)
    for path in spec.get("paths", {}).values():
        for operation in path.values():
            # Pydantic's generic 422 schema adds noise to every tool description.
            operation.get("responses", {}).pop("422", None)
    schemas = spec.get("components", {}).get("schemas", {})
    for name in ("HTTPValidationError", "ValidationError"):
        schemas.pop(name, None)
    return spec


def render() -> str:
    return json.dumps(build_spec(), indent=2, sort_keys=True) + "\n"


def main() -> None:
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(render(), encoding="utf-8")
    print(f"Wrote {TARGET}")


if __name__ == "__main__":
    main()
