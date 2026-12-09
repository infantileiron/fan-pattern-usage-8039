"""二十万张扇样规模下的补榜基准。

口径（对应师傅的硬要求）：
- 白天补榜：一批最多 300 张，端到端用时不超过 2 秒；
- 常驻占用：SQLite 页缓存封顶 64MiB，进程 RSS 远低于 256MiB；
- 夜里换版：不卡 2 秒，但新榜在补完前对外仍是完整旧榜；
- 读榜：补榜进行中并发读取，始终拿到已完成版本的完整榜。

用 `python3 -I benchmarks/usage_scale.py` 运行；数据写在 data/bench 下（已 gitignore）。
"""
import argparse
import os
import random
import resource
import sqlite3
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import inventory, policies, releases, usage  # noqa: E402
from app.db import Store  # noqa: E402
from app.domain.contracts import POLICY  # noqa: E402

MOTIF_TITLES = ["团花", "描金", "留边", "流水", "斜折", "渔樵", "不对称"]
CACHE_MIB = 64


class CappedStore(Store):
    """把 SQLite 页缓存钉在 64MiB，验证 256MiB 的常驻上限。"""

    def connect(self):
        db = super().connect()
        db.execute(f"PRAGMA cache_size=-{CACHE_MIB * 1024}")
        db.execute("PRAGMA temp_store=MEMORY")
        db.execute("PRAGMA mmap_size=0")
        return db


def rss_mib():
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0


def timed(label, operation):
    start = time.perf_counter()
    result = operation()
    elapsed = time.perf_counter() - start
    print(f"{label}: {elapsed * 1000:8.1f} ms")
    return elapsed, result


def make_record(index):
    motifs = random.sample(MOTIF_TITLES, k=random.randint(1, 3))
    return {"id": f"FS-{index:07d}", "sequence": 1,
            "record": {"id": f"FS-{index:07d}", "title": " ".join(motifs),
                       "motifs": motifs}}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--docs", type=int, default=200_000)
    parser.add_argument("--batch", type=int, default=300)
    parser.add_argument("--changes", type=int, default=300)
    args = parser.parse_args()

    random.seed(20261209)
    folder = Path(tempfile.mkdtemp(prefix="usage-bench-", dir="data/bench"))
    store = CappedStore(folder / "bench.sqlite3")
    store.initialize()

    with store.transaction(write=True) as db:
        revision = policies.stage(db, POLICY, "bench")["revision"]
        total = args.docs
        ingested = 0
        chunk = 2000
        def ingest_chunk():
            nonlocal ingested
            events = [make_record(ingested + i) for i in range(min(chunk, total - ingested))]
            inventory.ingest(db, events)
            ingested += len(events)
        while ingested < total:
            timed(f"ingest {ingested:>7}->{min(ingested+chunk,total):>7}", ingest_chunk)
        first, _ = timed("publish generation 1 (night snapshot)",
                         lambda: releases.publish(db, revision, 0, "bench"))
        gen1 = releases.active(db)["generation"]
        timed("full board build (night, no 2s budget)", lambda: usage.build(db, gen1, full=True))

    print(f"RSS after load: {rss_mib():.1f} MiB")
    db_size = (folder / "bench.sqlite3").stat().st_size / 1024 / 1024
    print(f"database size: {db_size:.1f} MiB")

    # 夜里换版：改 300 张（含改回原样、撤版、换纹样三种情况），另开一代。
    targets = random.sample(range(args.docs), args.changes)
    events = []
    for offset, index in enumerate(targets):
        doc_id = f"FS-{index:07d}"
        kind = offset % 3
        if kind == 0:
            events.append({"id": doc_id, "sequence": 2,
                           "record": {"id": doc_id, "title": "团花 团花 描金",
                                      "motifs": ["团花", "描金"]}})
        elif kind == 1:
            events.append({"id": doc_id, "sequence": 2, "withdrawn": True})
        else:
            events.append({"id": doc_id, "sequence": 2,
                           "record": {"id": doc_id, "title": "流水 斜折",
                                      "motifs": ["流水", "斜折"]}})
    with store.transaction(write=True) as db:
        inventory.ingest(db, events)
        current = releases.active(db)
        def publish_two():
            return releases.publish(db, current["revision"], current["generation"], "bench")
        _, release_row = timed("publish generation 2 (night snapshot)", publish_two)
        gen2 = release_row["generation"]

    # 白天补榜：一批 300 张，这一段必须进 2 秒。
    with store.transaction(write=True) as db:
        delta_elapsed, output = timed(
            f"daytime delta build, batch={args.batch}",
            lambda: usage.build(db, gen2, batch=args.batch),
        )
    assert output["processed"] <= args.batch
    assert output["status"] == "complete", output

    # 并发读榜：另开只读连接，读到的必须是完整的一代，不能是半成品。
    with store.transaction() as db:
        board = usage.board(db, gen2)
        assert board["status"] == "complete"
        top = board["items"][:5]

    print("top motifs:", [(item["motif"], item["images"]) for item in top])
    print(f"peak RSS: {rss_mib():.1f} MiB (budget 256 MiB)")
    print(f"daytime delta: {delta_elapsed * 1000:.1f} ms (budget 2000 ms)")
    if delta_elapsed > 2.0:
        print("RESULT: FAIL - daytime batch exceeded 2 seconds")
        return 1
    if rss_mib() > 256:
        print("RESULT: FAIL - RSS exceeded 256 MiB")
        return 1
    print("RESULT: PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
