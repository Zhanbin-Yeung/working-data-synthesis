# 数据集

全部 41 道打过分的题，每道包括 teacher 的完整轨迹、它做的那道题，以及它交出的文件。由 `datasyn export` 生成。

| | |
|---|---|
| 题数 | 41 道：录取 33 道，没录取 8 道，看 `admitted` 字段 |
| `trajectories.jsonl.gz` | 4.3 MB，每行一道题 |
| `deliverables/<task_id>/` | teacher 交出的文件，共 31 MB |

forward-risk-5 交出的工作簿有 83 MB，超过 50 MB，没有放进来。那一行的 `deliverables_left_out` 写着它的文件名。

读取：

```python
import gzip, json
rows = [json.loads(line) for line in gzip.open("dataset/trajectories.jsonl.gz", "rt")]
```

**每行的字段。** GraphForge 公开数据里有的字段，都沿用它的名字。

| 字段 | 内容 |
|---|---|
| `task_id`、`admitted`、`reason` | 题目编号；是否录取；录取，或者没过的是哪一条 |
| `occupation`、`dwa`、`execution_pattern` | 来自 seed：O\*NET 职业、DWA、工作方式 |
| `case` | 第 2 阶段找到的真实案例 |
| `prompt` | 题面，teacher 收到的原文 |
| `reference_files_spec` | 工作区里的文件：文件名、类型、下载地址（`url`）、在这道题里的作用 |
| `deliverable_files_spec` | 要求交的文件：文件名、类型、要求的工作表等 |
| `rubric_json` | 细节标准，只作记录，不决定收不收 |
| `teacher` | 模型、agent 工具、轮数、工具调用数、用时 |
| `messages` | 完整轨迹：系统和用户消息，助手消息（含推理和工具调用），每个工具结果一条 tool 消息 |
| `deliverables`、`deliverables_left_out` | 放进 `deliverables/` 的文件；因为太大没放的文件 |
| `checklist` | 题面清单：题面的每一行原句，以及是否做到。这一项决定收不收 |
| `wrong` | 被一票否决的写错落在哪些标准上 |

**说明。**
- teacher 是 gpt-6.2-sol，经 Codex 0.169.0 和 Harbor 运行。
- 工作区的原始文件没有放进来，按 `reference_files_spec` 里的 `url` 可以重新下载。轨迹里工具读回的内容，就是这些公开文件的摘录。
- 录取的 33 条，录取后都做过独立盲审，每道的结论见 [results/audit.csv](../results/audit.csv)。
  没录取的 8 条，原因见 `reason` 和 `wrong`，可以当作"交付物写错了什么"的实例。
