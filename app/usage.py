"""纹样用量榜：按图册版本统计每种纹样被多少张样稿用到、共出现多少次。

发布新版本后由补榜任务按变更批量更新；查询时读取最近一次补完的版本，
这样补榜中断时师傅仍能看到完整的旧榜。
"""
from collections import Counter

from app.domain.lexicon import normalize, phrase_index, scan
from app.errors import Conflict, Missing
from app.jsoncodec import integer, load, text

FIELDS = ("title", "name", "summary", "aliases", "tags", "motifs", "keywords")
MAX_LIMIT = 500


def _surfaces(value):
    if isinstance(value, str):
        return [value]
    if isinstance(value, list):
        return [item for item in value[:100] if isinstance(item, str)]
    return []


def document_motifs(record, phrases):
    """一张样稿里每个规范纹样出现的次数；未知词形不计。"""
    counts = Counter()
    for key in FIELDS:
        for value in _surfaces(record.get(key)):
            found, _ = scan(normalize(value), phrases)
            for entry in found:
                counts[entry["term"]] += 1
    return counts


def _release(db, generation):
    row = db.execute("SELECT * FROM releases WHERE generation=?", (generation,)).fetchone()
    if row is None:
        raise Missing("Release does not exist")
    return dict(row)


def _policy(db, revision):
    row = db.execute("SELECT body FROM policies WHERE revision=?", (revision,)).fetchone()
    if row is None:
        raise Missing("Policy revision does not exist")
    return load(row["body"])


def _phrases(policy):
    terms = policy.get("terms") if isinstance(policy, dict) else None
    if not isinstance(terms, dict) or not terms:
        return {}
    return phrase_index(terms)


def build(db, generation, batch=500, after="", full=False):
    integer(generation, "generation", 1)
    integer(batch, "batch", 1, 100_000)
    after = text(after, "after", 80) if after else ""
    release = _release(db, generation)
    phrases = _phrases(_policy(db, release["revision"]))
    if full or release["parent"] is None:
        return _build_full(db, release, phrases)
    return _build_delta(db, release, phrases, batch, after)


def _build_full(db, release, phrases):
    live = db.execute("SELECT generation FROM live").fetchone()
    if live is None or live[0] != release["generation"]:
        raise Conflict("A full usage rebuild is only allowed for the live release")
    generation = release["generation"]
    db.execute("DELETE FROM usage_totals WHERE generation=?", (generation,))
    db.execute("DELETE FROM usage_builds WHERE generation=?", (generation,))
    db.execute("DELETE FROM usage_current")
    cursor = db.execute(
        "SELECT document_id, body FROM release_documents WHERE generation=? ORDER BY document_id",
        (generation,),
    )
    processed = 0
    while True:
        rows = cursor.fetchmany(2000)
        if not rows:
            break
        for row in rows:
            counts = document_motifs(load(row["body"]), phrases)
            db.executemany(
                "INSERT INTO usage_current(document_id,motif,occurrences) VALUES (?,?,?)",
                [(row["document_id"], motif, value) for motif, value in counts.items()],
            )
            processed += 1
    db.execute(
        "INSERT INTO usage_totals(generation,motif,images,occurrences) "
        "SELECT ?, motif, COUNT(*), SUM(occurrences) FROM usage_current GROUP BY motif",
        (generation,),
    )
    db.execute(
        "INSERT INTO usage_builds(generation,parent,status,processed) VALUES (?,?, 'complete', ?)",
        (generation, release["parent"], processed),
    )
    return {"generation": generation, "status": "complete", "processed": processed,
            "next_after": "", "remaining": 0}


def _build_delta(db, release, phrases, batch, after):
    generation, parent = release["generation"], release["parent"]
    state = db.execute("SELECT * FROM usage_builds WHERE generation=?", (generation,)).fetchone()
    if state is None:
        complete = db.execute("SELECT 1 FROM usage_builds WHERE generation=? AND status='complete'",
                              (parent,)).fetchone()
        if complete is None:
            raise Conflict("The parent usage board is not complete")
        db.execute(
            "INSERT INTO usage_totals(generation,motif,images,occurrences) "
            "SELECT ?, motif, images, occurrences FROM usage_totals WHERE generation=?",
            (generation, parent),
        )
        db.execute("INSERT INTO usage_builds(generation,parent,status,processed) VALUES (?,?, 'partial', 0)",
                   (generation, parent))
    pending = _pending_ids(db, generation, parent, after, batch)
    processed = 0
    for document_id in pending:
        row = db.execute("SELECT body FROM release_documents WHERE generation=? AND document_id=?",
                         (generation, document_id)).fetchone()
        counts = document_motifs(load(row["body"]), phrases) if row else Counter()
        _apply_document(db, generation, document_id, counts)
        processed += 1
    cursor = pending[-1] if pending else after
    remaining = len(_pending_ids(db, generation, parent, cursor, 1))
    status = "partial" if remaining else "complete"
    db.execute(
        "UPDATE usage_builds SET status=?, processed=processed+?, updated=CURRENT_TIMESTAMP "
        "WHERE generation=?",
        (status, processed, generation),
    )
    return {"generation": generation, "status": status, "processed": processed,
            "next_after": cursor, "remaining": remaining}


def _pending_ids(db, generation, parent, after, limit):
    return [row[0] for row in db.execute(
        "SELECT document_id FROM ("
        "  SELECT n.document_id AS document_id FROM release_documents AS n"
        "  LEFT JOIN release_documents AS o"
        "    ON o.generation=:parent AND o.document_id=n.document_id"
        "  WHERE n.generation=:generation"
        "    AND (o.document_id IS NULL OR o.sequence<>n.sequence OR o.body<>n.body)"
        ") AS pending WHERE document_id>:after ORDER BY document_id LIMIT :limit",
        {"parent": parent, "generation": generation, "after": after, "limit": limit},
    )]


def _apply_document(db, generation, document_id, counts):
    for motif, value in counts.items():
        db.execute(
            "INSERT INTO usage_totals(generation,motif,images,occurrences) VALUES (?,?,1,?) "
            "ON CONFLICT(generation,motif) DO UPDATE SET "
            "images=images+1, occurrences=occurrences+excluded.occurrences",
            (generation, motif, value),
        )
        db.execute(
            "INSERT INTO usage_current(document_id,motif,occurrences) VALUES (?,?,?) "
            "ON CONFLICT(document_id,motif) DO UPDATE SET occurrences=excluded.occurrences",
            (document_id, motif, value),
        )


def board(db, generation, limit=MAX_LIMIT):
    integer(generation, "generation", 1)
    integer(limit, "limit", 1, MAX_LIMIT)
    build = db.execute(
        "SELECT generation, status FROM usage_builds WHERE generation<=? "
        "ORDER BY generation DESC LIMIT 1",
        (generation,),
    ).fetchone()
    if build is None:
        raise Missing("No usage board has been built")
    items = [
        {"motif": row["motif"], "images": row["images"], "occurrences": row["occurrences"]}
        for row in db.execute(
            "SELECT motif, images, occurrences FROM usage_totals WHERE generation=? "
            "ORDER BY occurrences DESC, images DESC, motif LIMIT ?",
            (build["generation"], limit),
        )
    ]
    return {"generation": build["generation"], "requested_generation": generation,
            "status": build["status"], "items": items,
            "motifs": len(items)}
