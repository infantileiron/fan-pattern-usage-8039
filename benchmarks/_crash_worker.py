"""供 tests/test_usage_crash.py 调用的独立补榜进程。

每个命令都是短生命周期进程，方便父测试用 SIGKILL 在任意时刻杀掉。
"""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import inventory, releases, usage  # noqa: E402
from app.access import Actor  # noqa: E402
from app.service import CatalogService  # noqa: E402

PUBLISHER = Actor("night-operator", "publisher")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("seed")
    revise = sub.add_parser("revise")
    revise.add_argument("--docs", type=int, default=100)
    publish = sub.add_parser("publish")
    publish.add_argument("--revision", type=int)
    sub.add_parser("releases")
    build = sub.add_parser("build")
    build.add_argument("generation", type=int)
    build.add_argument("--batch", type=int, default=7)
    build.add_argument("--after", default="")
    board = sub.add_parser("board")
    board.add_argument("generation", type=int)
    recount = sub.add_parser("recount")
    recount.add_argument("generation", type=int)
    args = parser.parse_args()

    service = CatalogService(Path(args.db))

    if args.command == "seed":
        print(json.dumps(service.seed(), ensure_ascii=False))
        return
    if args.command == "revise":
        events = []
        for index in range(args.docs):
            doc_id = f"FS-CR{index:04d}"
            kind = index % 4
            if kind == 0:
                record = {"id": doc_id, "title": "团花 描金 流水",
                          "motifs": ["团花", "描金", "流水"]}
            elif kind == 1:
                record = {"id": doc_id, "title": "斜折 不对称", "motifs": ["斜折", "不对称"]}
            elif kind == 2:
                record = {"id": doc_id, "title": "留边 渔樵", "motifs": ["留边", "渔樵"]}
            else:
                events.append({"id": doc_id, "sequence": 1, "withdrawn": True})
                continue
            events.append({"id": doc_id, "sequence": 1, "record": record})
        service.edit(PUBLISHER, "ingest", {"events": events}, "crash-revise")
        return
    if args.command == "publish":
        with service.store.transaction(write=True) as db:
            current = releases.active(db)
            revision = args.revision or current["revision"]
            row = releases.publish(db, revision, current["generation"], "crash")
        print(json.dumps(row, ensure_ascii=False))
        return
    if args.command == "releases":
        with service.store.transaction() as db:
            current = releases.active(db)
        print(json.dumps(current, ensure_ascii=False))
        return
    if args.command == "build":
        # 循环补榜直到完成，每批一行输出；父进程读到首行即可在任意提交点强杀。
        after = args.after
        while True:
            output = service.build_usage(PUBLISHER, args.generation, batch=args.batch, after=after)
            print(json.dumps(output, ensure_ascii=False), flush=True)
            if output["status"] == "complete":
                return
            after = output["next_after"]
    if args.command == "board":
        print(json.dumps(service.usage(PUBLISHER, args.generation), ensure_ascii=False))
        return
    if args.command == "recount":
        with service.store.transaction(write=True) as db:
            usage.build(db, args.generation, full=True)
        print(json.dumps(service.usage(PUBLISHER, args.generation), ensure_ascii=False))


if __name__ == "__main__":
    main()
