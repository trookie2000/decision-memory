# 虚构缓存样例

[`requirement-cache.zip`](../requirement-cache.zip) 包含同一虚构需求的分析与设计材料，采用题面的目录和文件命名。ZIP 中的四份 Markdown 来自本目录。

在仓库根目录运行。需要 Python 3.11+、已配置的模型网关和 `config.local.toml`。模板和凭证设置见 [评委本地运行](../../docs/judge-run.md)。

```bash
python3 -m decision_memory inspect --dataset examples/requirement-cache.zip --unit stage
python3 -m decision_memory run --dataset examples/requirement-cache.zip --scope stage \
  --config config.local.toml --output runs/cache-demo
```

检查命令应识别 2 个阶段。运行后打开 `runs/cache-demo/report.html`。需求分析应保留“最多尝试 3 次，含首次”的当阶段约定。技术设计应识别改为不重试，并将报警阈值保留为待确认。引文应各自指向本阶段原文。条目措辞及数量随模型而变。
