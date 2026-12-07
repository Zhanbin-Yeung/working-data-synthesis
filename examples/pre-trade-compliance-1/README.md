# 示例：pre-trade-compliance-1

一道走完全部五个阶段、被录取的题。除了下载的原始文件，这道题各阶段留下的东西都在这个目录里。

**题目。** 宾夕法尼亚州公立学校雇员退休系统（PSERS）的首席合规官，请合规经理为一个按优先级执行的交易前合规规则引擎
写技术规格和设计文档，交一个 Word 文件。依据是 2025 年 10 月修订的投资政策声明、宾州的相关法规和联邦法规等 15 个公开文件。

| 阶段 | 这道题的结果 | 文件 |
|---|---|---|
| 1 seed | 职业：Compliance Managers；DWA：Develop computer or information systems；execution pattern：Technical specification & design | `seed.json` |
| 2 workspace | 15 个文件，全部来自 pa.gov、palegis.us 和 ecfr.gov，每个都有下载地址 | `workspace.json` |
| 3 specification | evidence graph 111 个事实、67 条跨文件的边；题面 596 词；试做（Sonnet）报告两处缺材料：证券借贷的规模要求和基金净值的定义。题面据此删掉这两处，改后 590 词（这两条其实是部分误报，见下）；rubric 51 条 | `evidence_graph.json`、`specification.json`、`reference/` |
| 4 teacher | gpt-6.2-sol（Codex），37 次工具调用，12 分钟，交出一份 docx | `teacher/` |
| 5 admission | 程序检查通过；题面 28 行全部做到；没有写错；细节标准满足 88%：录取 | `admission.json` |

录取之后的独立盲审（见 [results/](../../results/README.md)）逐条核对了交付物里的 862 条论断，没有发现错误。

**这道题暴露的一个已知问题：** 试做报告的两处缺材料都只缺了一半。证券借贷政策里写明了最大规模由谁建议、谁批准、按什么计量，公开市场政策里写明了基金净值（Fund NAV）的定义，证据图里也有这两条事实（n63、n32）；文件里真正没有的是批准后的规模上限和净值的具体数额。程序对缺材料的报告只核对它引用的题面原话和点名的文件存在，不核对材料是否真的不存在，于是两项要求被整项删掉，题目变简单了一些。见 [docs/design.md](../../docs/design.md) 第 10 节。

**先看哪个。** `TASK.md` 把上面所有内容汇成一份可读的文档（由 `datasyn show` 生成）。

| 文件 | 内容 |
|---|---|
| `teacher/instruction.md` | teacher 收到的全部指令：题面加一段说明工作目录的话 |
| `teacher/trajectory.json` | teacher 的完整轨迹（每一轮的消息和工具调用），这是产品 |
| `teacher/psers_pretrade_compliance_rule_engine_specification.docx` | teacher 交出的交付物 |
| `teacher/result.json` | 这次运行的摘要：轮数、工具调用数、用时 |
| `reference/handover_note.md` | 试做留下的交接说明：题面在哪些地方留了选择余地 |
| `reference/blocked.json` | 试做认为做不了的地方，题面据此改了两处 |
| `admission.json` | 每一行清单、每条标准上两个 judge 的结论和理由，以及程序检查 |

工作区的原始文件没有放进来，按 `workspace.json` 里的地址可以重新下载。
