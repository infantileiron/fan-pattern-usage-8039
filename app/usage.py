"""纹样用量榜：按图册版本统计每种纹样被多少张样稿用到、共出现多少次。

发布新版本后由补榜任务按变更分批更新；查询时只读取已经补完的版本，
这样补榜中断时师傅仍能看到完整的旧榜。

增量补榜的口径是“旧稿冲销、新稿计入”：对每一张改版样稿，先把它在父版
里贡献的纹样用量减回去，再把新稿的用量加进来。同一张样稿无论重试多少
次，游标之后才处理，已处理的不会重复累加；新稿里彻底去掉的纹样随之减
到零并下榜，不会留下早就不用的纹样。整批更新在一个事务里提交，中断后
本版仍是半成品，对外继续呈现父版那张完整旧榜。
"""
from collections import Counter

from app.domain.lexicon import normalize, phrase_index, scan
from app.errors import Conflict, Missing
from app.jsoncodec import integer, load, text

FIELDS = ("title", "name", "summary", "aliases", "tags", "motifs", "keywords")
MAX_LIMIT = 500
# 师傅的排产口径：每次补榜最多只改三百张样稿。
DEFAULT_BATCH = 300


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


def build(db, generation, batch=DEFAULT_BATCH, after="", full=False):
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
        "INSERT INTO usage_builds(generation,parent,status,cursor,processed) VALUES (?,?, 'complete', ?, ?)",
        (generation, release["parent"], "~", processed),
    )
    return {"generation": generation, "status": "complete", "processed": processed,
            "next_after": "", "remaining": 0}


def _build_delta(db, release, phrases, batch, after):
    generation, parent = release["generation"], release["parent"]
    state = db.execute("SELECT * FROM usage_builds WHERE generation=?", (generation,)).fetchone()
    if state is None:
        complete = db.execute(
            "SELECT 1 FROM usage_builds WHERE generation=? AND status='complete'",
            (parent,),
        ).fetchone()
        if complete is None:
            raise Conflict("The parent usage board is not complete")
        # 新榜先整版继承旧榜，随后只对改版样稿做带符号调整；在本版补完之前，
        # 这批中间数据不会被任何查询读到。
        db.execute(
            "INSERT INTO usage_totals(generation,motif,images,occurrences) "
            "SELECT ?, motif, images, occurrences FROM usage_totals WHERE generation=?",
            (generation, parent),
        )
        db.execute(
            "INSERT INTO usage_builds(generation,parent,status,cursor,processed) "
            "VALUES (?,?, 'partial', '', 0)",
            (generation, parent),
        )
        state = db.execute("SELECT * FROM usage_builds WHERE generation=?", (generation,)).fetchone()
    elif state["status"] == "complete":
        return {"generation": generation, "status": "complete", "processed": 0,
                "next_after": "", "remaining": 0}
    # 续跑游标以库里持久化的位置为准：调用方传入的 after 只允许指向已处理位置，
    # 停版重试因此不可能把同一批改动再累加一遍。
    saved_cursor = state["cursor"] or ""
    if after and after <= saved_cursor:
        start = saved_cursor
    elif after and saved_cursor and after > saved_cursor:
        raise Conflict("Resume cursor skips unprocessed documents")
    else:
        start = saved_cursor
    pending = _pending_ids(db, generation, parent, start, batch)
    if pending:
        _apply_batch(db, release, phrases, pending)
    next_cursor = pending[-1] if pending else start
    remaining = len(_pending_ids(db, generation, parent, next_cursor, 1))
    status = "partial" if remaining else "complete"
    db.execute(
        "UPDATE usage_builds SET status=?, cursor=?, processed=processed+?, "
        "updated=CURRENT_TIMESTAMP WHERE generation=?",
        (status, next_cursor, len(pending), generation),
    )
    return {"generation": generation, "status": status, "processed": len(pending),
            "next_after": next_cursor if remaining else "", "remaining": remaining}


def _pending_ids(db, generation, parent, after, limit):
    """与父版内容不同（含撤版、新增）的样稿，按编号顺序取游标之后的一批。

    用两个走索引的集合差/并查询代替全外连接，避免对二十万行做大表扫描。
    """
    return [row[0] for row in db.execute(
        # 新版有、父版没有，或同编号正文不同
        "SELECT n.document_id FROM release_documents AS n "
        "WHERE n.generation=:generation AND n.document_id>:after AND ("
        "  NOT EXISTS (SELECT 1 FROM release_documents AS o "
        "              WHERE o.generation=:parent AND o.document_id=n.document_id)"
        "  OR EXISTS (SELECT 1 FROM release_documents AS o "
        "             WHERE o.generation=:parent AND o.document_id=n.document_id "
        "             AND o.body<>n.body)) "
        "UNION "
        # 父版有、新版没有（撤版）
        "SELECT o.document_id FROM release_documents AS o "
        "WHERE o.generation=:parent AND o.document_id>:after AND NOT EXISTS ("
        "  SELECT 1 FROM release_documents AS n "
        "  WHERE n.generation=:generation AND n.document_id=o.document_id) "
        "ORDER BY document_id LIMIT :limit",
        {"parent": parent, "generation": generation, "after": after, "limit": limit},
    )]


def _motif_rows(db, generation, document_ids, phrases):
    """一次性取回一批样稿的正文并在应用侧算纹样，避免逐稿往返数据库。"""
    placeholders = ",".join("?" for _ in document_ids)
    rows = db.execute(
        f"SELECT document_id, body FROM release_documents "
        f"WHERE generation=? AND document_id IN ({placeholders})",
        (generation, *document_ids),
    ).fetchall()
    return {row["document_id"]: document_motifs(load(row["body"]), phrases) for row in rows}


def _apply_batch(db, release, phrases, document_ids):
    """对一批改版样稿整体做“旧稿冲销、新稿计入”，全部走集合化 SQL。"""
    generation, parent = release["generation"], release["parent"]
    old_counts = _motif_rows(db, parent, document_ids, phrases)
    new_counts = _motif_rows(db, generation, document_ids, phrases)

    db.execute("CREATE TEMP TABLE IF NOT EXISTS _usage_batch(document_id TEXT PRIMARY KEY)")
    db.execute("DELETE FROM _usage_batch")
    db.executemany("INSERT INTO _usage_batch(document_id) VALUES (?)",
                   [(doc_id,) for doc_id in document_ids])
    db.execute("CREATE TEMP TABLE IF NOT EXISTS _usage_delta(motif TEXT PRIMARY KEY, "
               "images INTEGER, occurrences INTEGER)")
    db.execute("DELETE FROM _usage_delta")

    # 1) 冲销父版旧贡献：images 按含该纹样的样稿数、occurrences 按总次数汇总后一次减回。
    old_agg = Counter()
    old_images = Counter()
    for counts in old_counts.values():
        for motif, value in counts.items():
            old_agg[motif] += value
            old_images[motif] += 1
    if old_agg:
        db.executemany(
            "INSERT INTO _usage_delta(motif,images,occurrences) VALUES (?,?,?)",
            [(motif, old_images[motif], value) for motif, value in old_agg.items()],
        )
        updated = db.execute(
            "UPDATE usage_totals SET images=images-("
            "  SELECT COALESCE(SUM(images),0) FROM _usage_delta d WHERE d.motif=usage_totals.motif),"
            "occurrences=occurrences-("
            "  SELECT COALESCE(SUM(occurrences),0) FROM _usage_delta d WHERE d.motif=usage_totals.motif)"
            " WHERE generation=? AND motif IN (SELECT motif FROM _usage_delta)",
            (generation,),
        )
        if updated.rowcount != len(old_agg):
            raise Conflict("Usage board is missing an inherited motif")

    # 2) 清掉这批样稿在共享明细表中的旧行，再写入新稿明细。
    db.execute("DELETE FROM usage_current WHERE document_id IN "
               "(SELECT document_id FROM _usage_batch)")
    detail = [(doc_id, motif, value) for doc_id, counts in new_counts.items()
              for motif, value in counts.items()]
    if detail:
        db.executemany(
            "INSERT INTO usage_current(document_id,motif,occurrences) VALUES (?,?,?)",
            detail,
        )

    # 3) 新稿贡献同样按“含纹样的样稿数 / 总次数”汇总后一次性 upsert 进总榜。
    new_agg = Counter()
    new_images = Counter()
    for counts in new_counts.values():
        for motif, value in counts.items():
            new_agg[motif] += value
            new_images[motif] += 1
    if new_agg:
        db.execute("DELETE FROM _usage_delta")
        db.executemany(
            "INSERT INTO _usage_delta(motif,images,occurrences) VALUES (?,?,?)",
            [(motif, new_images[motif], value) for motif, value in new_agg.items()],
        )
        db.execute(
            "INSERT INTO usage_totals(generation,motif,images,occurrences) "
            "SELECT ?, motif, SUM(images), SUM(occurrences) FROM _usage_delta GROUP BY motif "
            "ON CONFLICT(generation,motif) DO UPDATE SET "
            "images=images+excluded.images, occurrences=occurrences+excluded.occurrences",
            (generation,),
        )

    # 4) 减到零的纹样直接下榜：改回原样、纹样彻底去掉后榜上不留残影。
    db.execute("DELETE FROM usage_totals WHERE generation=? AND (images<=0 OR occurrences<=0)",
               (generation,))


def board(db, generation, limit=MAX_LIMIT):
    integer(generation, "generation", 1)
    integer(limit, "limit", 1, MAX_LIMIT)
    # 只取已经补完的版本；本版还在分批补榜时，师傅看到的是上一版完整旧榜。
    build_row = db.execute(
        "SELECT generation, status FROM usage_builds WHERE generation<=? AND status='complete' "
        "ORDER BY generation DESC LIMIT 1",
        (generation,),
    ).fetchone()
    if build_row is None:
        raise Missing("No usage board has been built")
    items = [
        {"motif": row["motif"], "images": row["images"], "occurrences": row["occurrences"]}
        for row in db.execute(
            "SELECT motif, images, occurrences FROM usage_totals WHERE generation=? "
            "ORDER BY images DESC, occurrences DESC, motif LIMIT ?",
            (build_row["generation"], limit),
        )
    ]
    return {"generation": build_row["generation"], "requested_generation": generation,
            "status": build_row["status"], "items": items,
            "motifs": len(items)}
