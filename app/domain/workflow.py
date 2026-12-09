from hashlib import sha256
import json

from .engine import bounded, evaluate
from .lexicon import normalize, phrase_index


def _record_lookup(payload, records, policy, context):
    lookup = bounded(payload.get("lookup"), "查图登记号", 100)
    actor = context.get("actor", "demo-viewer")
    identifier = "FS-LOG-" + sha256(json.dumps([actor, lookup]).encode()).hexdigest()[:24]
    for row in records:
        if row["id"] == identifier:
            return {"response": row}
    result = evaluate(payload, records, policy, context)
    record = {
        "id": identifier, "type": "lookup", "actor": actor,
        "recognized_terms": sorted({entry["term"] for entry in result["recognized"]}),
        "uncovered": result["uncovered"], "images_seen": len(result["items"]),
        "revision": context.get("revision", 0),
    }
    return {"changes": [record], "response": record}


def _approve_alias(payload, policy, context):
    if context.get("role") not in {"editor", "publisher"}:
        raise ValueError("需要档案编辑权限")
    canonical = bounded(payload.get("term"), "规范纹样", 60)
    alias = bounded(payload.get("alias"), "待审别称", 50)
    if canonical not in policy["terms"]:
        raise ValueError("必须绑定已有的规范纹样")
    existing = phrase_index(policy["terms"])
    normalized = normalize(alias)
    if len(normalized) < 2:
        raise ValueError("别称至少须包含两个汉字或两个词")
    if normalized in existing:
        if existing[normalized] != canonical:
            raise ValueError("该别称已归属另一纹样")
        return {"response": {"term": canonical, "alias": alias, "changed": False}}
    terms = dict(policy["terms"])
    terms[canonical] = terms[canonical] + [alias]
    return {"policy": {**policy, "terms": terms},
            "response": {"term": canonical, "alias": alias, "changed": True}}


def apply(command, payload, records, policy, context):
    if command == "record_lookup":
        return _record_lookup(payload, records, policy, context)
    if command == "approve_alias":
        return _approve_alias(payload, policy, context)
    raise ValueError("未知扇样档案操作")
