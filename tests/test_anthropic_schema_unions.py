"""Exercise the SDK conversion that rejected nullable RTT quality fields."""

from copy import deepcopy

import jsonschema

from rubric_gen.runtime.llm import anthropic_schema


def test_nullable_type_arrays_convert_without_mutation_or_changed_validation():
    source = {
        "type": "object",
        "properties": {
            "note": {"type": ["string", "null"], "enum": ["observation", None]},
            "values": {"type": "array", "items": {"type": ["number", "null"]}},
        },
        "required": ["note", "values"],
        "additionalProperties": False,
    }
    original = deepcopy(source)
    converted = anthropic_schema(source)
    assert source == original
    for instance in (
        {"note": None, "values": [1, None]},
        {"note": "observation", "values": []},
        {"note": 3, "values": []},
        {"note": "outside-enum", "values": []},
        {"note": None, "values": ["invalid"]},
        {"note": None},
    ):
        expected = jsonschema.Draft202012Validator(source).is_valid(instance)
        assert jsonschema.Draft202012Validator(converted).is_valid(instance) == expected


def test_ordinary_schema_conversion_matches_the_sdk():
    from anthropic import transform_schema
    source = {"type": "number", "minimum": 0, "maximum": 1}
    assert anthropic_schema(source) == transform_schema(source)
