# 示例：cim-builder-5

一道走完全部五个阶段、被录取的题。除了下载的原始文件，这道题各阶段留下的东西都在这个目录里。

**题目。** 交易团队负责人请分析团队为 CyrusOne 被 KKR 和 GIP 以约 150 亿美元私有化一案，写一份给投资人看的
保密信息备忘录（Confidential Information Memorandum，CIM），交一个 Word 文件。依据是 CyrusOne 在 SEC 的 10-K、10-Q、
合并委托书、业绩公告等 9 个公开文件。

| 阶段 | 这道题的结果 | 文件 |
|---|---|---|
| 1 seed | Financial Managers；DWA：Prepare financial documents, reports, or budgets；execution pattern：Transaction / case package | `seed.json` |
| 2 workspace | 9 个文件，全部来自 sec.gov 和 ecfr.gov，每个都有下载地址 | `workspace.json` |
| 3 specification | evidence graph 129 个事实、60 条跨文件的边；题面 547 词；试做（Sonnet）没有发现做不了的地方，题面没改；rubric 56 条 | `evidence_graph.json`、`specification.json`、`reference/` |
| 4 teacher | gpt-6.2-sol（Codex），47 次工具调用，12 分钟，交出一份 docx | `teacher/` |
| 5 admission | 程序检查通过；题面 22 行全部做到；没有写错；细节标准满足 91%：录取 | `admission.json` |

**先看哪个。** `TASK.md` 把上面所有内容汇成一份可读的文档（由 `datasyn show` 生成）。

| 文件 | 内容 |
|---|---|
| `teacher/instruction.md` | teacher 收到的全部指令：题面加一段说明工作目录的话 |
| `teacher/trajectory.json` | teacher 的完整轨迹（每一轮的消息和工具调用），这是产品 |
| `teacher/CyrusOne_Confidential_Information_Memorandum.docx` | teacher 交出的交付物 |
| `teacher/result.json` | 这次运行的摘要：轮数、工具调用数、token 用量、用时 |
| `reference/handover_note.md` | 试做留下的交接说明：题面在哪些地方留了选择余地 |
| `reference/blocked.json` | 试做认为做不了的地方（这道题为空） |
| `admission.json` | 每一行清单、每条标准上两个 judge 的结论和理由，以及程序检查 |

工作区的原始文件没有放进来，按 `workspace.json` 里的地址可以重新下载。
