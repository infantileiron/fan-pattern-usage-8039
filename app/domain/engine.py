from .lexicon import recognize


PAPERS = {"gauze", "cotton", "coated"}


def bounded(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label}须是 1–{limit} 字的文字")
    return value.strip()


def evaluate(query, records, policy, context):
    raw = bounded(query.get("text"), "寻图词", 160)
    paper = query.get("paper")
    if paper is not None and (not isinstance(paper, str) or paper not in PAPERS):
        raise ValueError("用纸材质应为 gauze/cotton/coated")
    min_match = policy.get("min_match")
    if type(min_match) is not int or not 1 <= min_match <= 10 or policy.get("required_status") != "teaching":
        raise ValueError("寻图阈值无效或策略扩大了教学借阅范围")
    phrases, uncovered = recognize(raw, policy["terms"])
    requested = {entry["term"] for entry in phrases}
    results = []
    for entry in records:
        if entry.get("type") != "image" or entry["status"] != policy["required_status"]:
            continue
        if paper and entry["paper"] != paper:
            continue
        matches = requested.intersection(entry["motifs"])
        if len(matches) < min_match:
            continue
        precision = len(matches) / len(entry["motifs"])
        results.append(((-len(matches), -precision, entry["id"]), {
            "id": entry["id"], "title": entry["title"], "reference_image_id": entry["image"],
            "paper": entry["paper"], "matched_terms": sorted(matches),
        }))
    return {"items": [result for _, result in sorted(results)], "recognized": phrases,
            "uncovered": uncovered, "coverage": round(len(phrases) / max(1, len(phrases) + len(uncovered)), 4)}
