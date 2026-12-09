from app.errors import Conflict, Missing
from app.inventory import (
    _stream_digest,
    change_number,
    head_digest_stream,
    rows_at_head,
    snapshot_digest,
)
from app.jsoncodec import integer, load
from app.policies import get
from app.postings import build

CHUNK = 2000


def active(db):
    row = db.execute("SELECT releases.* FROM releases JOIN live USING(generation)").fetchone()
    return dict(row) if row else None


def require_generation(db, expected):
    integer(expected, "expected_generation")
    current = active(db)
    observed = current["generation"] if current else 0
    if observed != expected:
        raise Conflict("Publication changed", details={"generation": observed})
    return current


def get_release(db, generation):
    integer(generation, "generation", 1)
    row = db.execute("SELECT * FROM releases WHERE generation=?", (generation,)).fetchone()
    if row is None:
        raise Missing("Release does not exist")
    return dict(row)


def all_releases(db):
    return [dict(row) for row in db.execute("SELECT * FROM releases ORDER BY generation DESC LIMIT 100")]


def materialized(db, generation):
    return [(row["document_id"], row["sequence"], load(row["body"])) for row in db.execute(
        "SELECT * FROM release_documents WHERE generation=? ORDER BY document_id", (generation,))]


def checked_snapshot(db, release):
    rows = materialized(db, release["generation"])
    if snapshot_digest(rows) != release["checksum"]:
        raise Conflict("Published snapshot does not match its checksum")
    return rows


def _head_cursor(db):
    return db.execute(
        "SELECT id, sequence, body FROM documents WHERE withdrawn=0 ORDER BY id"
    )


def _rollback_cursor(db, target):
    # 回滚：以目标版的编号集合为模板，取工作区当前值（新值、权限或撤版仍然优先）。
    return db.execute(
        "SELECT t.document_id, d.sequence, d.body FROM release_documents AS t "
        "JOIN documents AS d ON d.id=t.document_id AND d.withdrawn=0 "
        "WHERE t.generation=? ORDER BY t.document_id",
        (target,),
    )


def _stream_signature(cursor):
    def rows():
        while True:
            batch = cursor.fetchmany(CHUNK)
            if not batch:
                return
            for row in batch:
                yield row[0], row[1], load(row[2])

    return _stream_digest(rows())


def _materialize_stream(db, generation, cursor):
    """把游标里的 (id, sequence, body) 分块落进新版快照，全程只持有一个分块。"""
    while True:
        batch = cursor.fetchmany(CHUNK)
        if not batch:
            return
        db.executemany(
            "INSERT INTO release_documents VALUES (?,?,?,?)",
            [(generation, row[0], row[1], row[2]) for row in batch],
        )


def publish(db, revision, expected, actor, reason="publish", target=None):
    previous = require_generation(db, expected)
    get(db, revision)
    high_water = change_number(db)
    parent = previous["generation"] if previous else None
    if target is None:
        signature = head_digest_stream(db)
    else:
        get_release(db, target)
        signature = _stream_signature(_rollback_cursor(db, target))
    # 仅常规发布且快照、词表、水位线三者完全一致时才复用旧版；回滚等显式
    # 换版动作即使内容相同也要另开一代，保证每代都有自己的榜。
    if previous and reason == "publish" and all(
        previous[key] == value for key, value in
        (("checksum", signature), ("revision", revision), ("high_water", high_water))
    ):
        return previous
    generation = db.execute(
        "INSERT INTO releases(revision,parent,high_water,checksum,reason,actor) VALUES (?,?,?,?,?,?)",
        (revision, parent, high_water, signature, reason, actor)
    ).lastrowid
    if target is None:
        _materialize_stream(db, generation, _head_cursor(db))
    else:
        _materialize_stream(db, generation, _rollback_cursor(db, target))
    build(db, generation, parent)
    db.execute("INSERT INTO live VALUES (1,?) ON CONFLICT(singleton) DO UPDATE SET generation=excluded.generation",
               (generation,))
    return get_release(db, generation)
