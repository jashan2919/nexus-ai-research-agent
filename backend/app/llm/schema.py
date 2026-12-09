"""Convert Pydantic models into strict JSON Schemas accepted by provider structured-output modes.

Both Anthropic (``output_config.format``) and OpenAI (``response_format`` strict mode)
require: every object has ``additionalProperties: false`` and lists all properties in
``required``; unsupported validation keywords must be removed. The model output is
validated again with Pydantic afterwards, so dropping keywords loses no safety.
"""

from __future__ import annotations

import copy
from typing import Any

from pydantic import BaseModel

_DROP_KEYS = {"default", "title", "examples", "minLength", "maxLength", "minItems", "maxItems",
              "minimum", "maximum", "exclusiveMinimum", "exclusiveMaximum", "pattern", "format",
              "uniqueItems", "multipleOf", "discriminator"}


def strict_json_schema(model: type[BaseModel]) -> dict[str, Any]:
    schema = copy.deepcopy(model.model_json_schema())
    return _strictify(schema)


# Keys whose value maps names to subschemas. The names are data, not keywords: a field called
# "title" or "format" must survive even though the keywords of the same name are dropped.
_NAME_MAPS = {"properties", "$defs", "definitions"}


def _strictify(node: Any) -> Any:
    if isinstance(node, dict):
        cleaned: dict[str, Any] = {}
        for key, value in node.items():
            if key in _NAME_MAPS and isinstance(value, dict):
                cleaned[key] = {name: _strictify(sub) for name, sub in value.items()}
            elif key not in _DROP_KEYS:
                cleaned[key] = _strictify(value)
        if cleaned.get("type") == "object" or "properties" in cleaned:
            props = cleaned.get("properties", {})
            cleaned["type"] = "object"
            cleaned["properties"] = props
            cleaned["required"] = list(props.keys())
            cleaned["additionalProperties"] = False
        # A lone $ref may not carry siblings like "description" in strict mode.
        if "$ref" in cleaned and len(cleaned) > 1:
            cleaned = {"$ref": cleaned["$ref"]}
        return cleaned
    if isinstance(node, list):
        return [_strictify(v) for v in node]
    return node
