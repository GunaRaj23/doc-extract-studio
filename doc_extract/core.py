"""Schema-backed decoding and deterministic evidence and accounting checks."""

from datetime import date
import json
import re


def object_schema(properties):
    return dict(type="object", properties=properties, required=list(properties), additionalProperties=False)


TEXT = dict(type="string", minLength=1, maxLength=400)
CENTS = dict(type="integer", minimum=0, maximum=1_000_000_000)
FIELDS = {
    "invoice_id": TEXT,
    "vendor": TEXT,
    "invoice_date": dict(**TEXT, pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"),
    "currency": dict(type="string", enum=["USD", "EUR", "GBP", "CAD", "AUD"]),
    "subtotal_cents": CENTS,
    "tax_cents": CENTS,
    "total_cents": CENTS,
}
ITEM = object_schema({
    "description": TEXT,
    "quantity": dict(type="integer", minimum=1, maximum=100_000),
    "unit_cents": CENTS,
    "extended_cents": CENTS,
    "evidence": TEXT,
})
SCHEMA = object_schema({
    **{key: {"anyOf": [object_schema({"value": spec, "evidence": TEXT}), {"type": "null"}]}
       for key, spec in FIELDS.items()},
    "items": dict(type="array", items=ITEM, maxItems=50),
})


def validate(value, schema, path="$"):
    """Validate the JSON Schema subset generated above; fail closed on extra keys."""
    if "anyOf" in schema:
        if value is None:
            return
        validate(value, schema["anyOf"][0], path)
        return
    kind = schema["type"]
    if type(value) is not {"object": dict, "array": list, "integer": int, "string": str}[kind]:
        raise ValueError(f"{path}: expected {kind}")
    if kind == "object":
        properties = schema["properties"]
        if set(value) != set(properties):
            missing = sorted(set(properties) - set(value))
            unexpected = sorted(set(value) - set(properties))
            raise ValueError(f"{path}: missing {missing}; unexpected {unexpected}")
        for key, spec in properties.items():
            validate(value[key], spec, f"{path}.{key}")
    elif kind == "array":
        if len(value) > schema["maxItems"]:
            raise ValueError(f"{path}: too many items")
        for i, item in enumerate(value):
            validate(item, schema["items"], f"{path}[{i}]")
    elif kind == "integer":
        if not schema["minimum"] <= value <= schema["maximum"]:
            raise ValueError(f"{path}: amount out of range")
    else:
        if not value.strip() or len(value) > schema.get("maxLength", 400):
            raise ValueError(f"{path}: empty or too long")
        if "enum" in schema and value not in schema["enum"]:
            raise ValueError(f"{path}: currency not supported")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value):
            raise ValueError(f"{path}: expected YYYY-MM-DD")
        if "pattern" in schema:
            date.fromisoformat(value)


def decode(raw):
    def unique(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError(f"Duplicate JSON field: {key}")
            obj[key] = value
        return obj

    data = json.loads(raw, object_pairs_hook=unique)
    validate(data, SCHEMA)
    return data


MONEY = r"(?<![0-9.,-])([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\.([0-9]{2})(?![0-9.,])"
LABEL = {"subtotal_cents": r"subtotal\b|sub[ -]total\b",
         "tax_cents": r"\btax\b|\bvat\b|\bgst\b",
         "total_cents": r"(?<!sub )(?<!sub-)\btotal\b|\bamount due\b"}


def money_values(line):
    return [int(a.replace(",", "")) * 100 + int(b) for a, b in re.findall(MONEY, line)]


def textual_value(line, value):
    return bool(re.search(r"(?<!\w)" + re.escape(value) + r"(?!\w)", line, flags=re.IGNORECASE))


def review(document, data):
    """Return review issues and 1-based exact evidence references, never an approval."""
    source = document.splitlines()
    refs = {}
    issues = []
    def flag(code, field):
        issues.append({"code": code, "field": field})

    def evidence(field, line):
        matches = [i for i, candidate in enumerate(source, 1) if candidate == line]
        if len(matches) != 1:
            flag("ambiguous_evidence" if matches else "evidence_not_found", field)
            return None
        refs[field] = matches[0]
        return matches[0]

    for key in FIELDS:
        record = data[key]
        if record is None:
            flag("missing_field", key)
            continue
        line, value = record["evidence"], record["value"]
        evidence(key, line)
        if key in LABEL:
            if not re.search(LABEL[key], line, flags=re.IGNORECASE) or money_values(line) != [value]:
                flag("value_not_supported", key)
        elif not textual_value(line, value):
            flag("value_not_supported", key)

    seen = set()
    if not data["items"]:
        flag("no_line_items", "items")
    for i, item in enumerate(data["items"]):
        key = f"items[{i}]"
        line = item["evidence"]
        ref = evidence(key, line)
        if ref is not None and ref in seen:
            flag("reused_item_evidence", key)
        if ref is not None:
            seen.add(ref)
        non_money = re.sub(MONEY, "", line)
        if (not textual_value(line, item["description"])
                or not textual_value(non_money, str(item["quantity"]))
                or money_values(line) != [item["unit_cents"], item["extended_cents"]]):
            flag("item_values_not_supported", key)
        if item["quantity"] * item["unit_cents"] != item["extended_cents"]:
            flag("item_arithmetic", key)

    def val(field):
        return data[field]["value"] if data[field] is not None else None

    subtotal, tax, total = (val(k) for k in ("subtotal_cents", "tax_cents", "total_cents"))
    if subtotal is not None and data["items"] and sum(i["extended_cents"] for i in data["items"]) != subtotal:
        flag("subtotal_mismatch", "subtotal_cents")
    if None not in (subtotal, tax, total) and subtotal + tax != total:
        flag("total_mismatch", "total_cents")
    return {"status": "needs_review" if issues else "checks_passed", "issues": issues, "evidence_lines": refs}
