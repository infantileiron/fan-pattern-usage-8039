# 纹样用量榜

发布新图册后，档案员为这版图册补一张纹样用量榜：每种规范纹样被多少张样稿
用到（`images`），以及这些样稿里一共提到多少次（`occurrences`）。雕刻师傅按
用量决定先刻哪种纹样，排产和估料都看这一张榜。

## 补榜与续跑

```sh
python3 -m app usage-build 3
python3 -m app usage-build 3 --batch 500 --after FS-120
python3 -m app usage-build 3 --full
python3 -m app usage 3
```

补榜任务按样稿编号顺序处理与上一版不同的样稿，`--batch` 限制单次最多处理多少张。
返回里的 `next_after` 是下一次续跑的游标，`status` 为 `partial` 或 `complete`。

`--full` 只在当前生效版本上重算整榜，用于人工修复；大图册上的常规换版走增量补榜。

## 查询口径

`usage` 返回请求版本或它之前最近一次补完版本的整榜，附带实际的 `generation`
和 `status`。补榜还没完成时，师傅继续看到上一版完整的榜；旧版的结果保持不动。

每张样稿的可检索字段里，规范纹样的别称每出现一次计入一次 `occurrences`；
同一张样稿里无论出现几次，都只给对应纹样增加一张 `images`。
