# 枫骨扇样室·双语扇面样稿寻图

折扇工坊以师傅汉字术语、拼音写法和外籍学徒英文昵称归并找图，按语义标签返回可借阅参考图编号。

## 本地运行

运行环境为 Python 3.11.2。只使用标准库，SQLite 以 WAL 模式保存状态。

```sh
python3 -m app seed
python3 -m app demo
python3 -m app deltas --limit 4
python3 -m app usage 1
python3 -m app usage-build 1
python3 -m app --actor demo-viewer --role viewer search examples/query.json
python3 -m app --actor demo-viewer --role viewer search examples/dirty-query.json
python3 -m app operate examples/operation.json --key sample-operation
python3 -m unittest
python3 -I benchmarks/usage_scale.py --docs 200000
```

正常样例首条结果为 `FS-100`。异常样例结果为空或需澄清。

## 业务流程

- 08:30 工坊档案员装载纹样、扇面布局、用纸材质和图版借阅范围。
- 09:00 学徒以  tuán huā  或团花发起参考搜索，系统返回同一规范术语。
- 09:15 使用描金、留边等限制词时，明确命中的最长保留短语和未识别词。
- 10:00 教学组筛掉有借阅限制的图像，只给符合可复刻范围的编号。
- 11:30 志愿者登记查询中的未覆盖词形，保留待审补词线索。
- 15:00 档案员审定新别称时检查冲突，版本切换后重新验证借阅检索。

## HTTP 服务

设置三个不同的 CATALOG_*_TOKEN 后运行 `python3 -m app serve --seed`。使用 Docker 时，也可运行 `docker compose up --build`。默认绑定同机的 8000 端口。

可用接口见 [HTTP 字段](docs/http.md)，上线与回滚规则见 [变更发布](docs/releases.md)。
