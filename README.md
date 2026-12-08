# datasyn：用真实公开文件合成金融工作任务的 agent 轨迹

这个项目按 GraphForge（arXiv 2609.38923，第 3 节）的数据构造流程，在金融领域造出长程工作任务，并收集 agent 做这些任务的轨迹。
每道题都从官方网站下载的真实文件出发，比如 10-K、监管规则、政府预算。agent 只拿到题面和文件，要交出 Excel、Word 或 PowerPoint 文件。
只有交付物经程序检查和两个 judge 审过的轨迹才收下，收下的轨迹就是产品。

阶段名和字段名都用论文和 O\*NET 的叫法：DWA 是 O\*NET 的细分工作活动（Detailed Work Activity）；execution pattern 是论文划分的
16 种工作方式，如定量建模、对账与例外处理；Q 是论文按 rubric 加权算出的分数。哪些地方和论文不同、为什么，见 [docs/design.md](docs/design.md)。

- 一道录取题从头到尾的全部产出：[examples/pre-trade-compliance-1](examples/pre-trade-compliance-1/README.md)
- 全部 41 道题的轨迹和交付物（录取 33 道）：[dataset/](dataset/README.md)
- 全部结果的数据表，以及从表重新计算的脚本：[results/](results/README.md)

## 结果

| | 数量 |
|---|---|
| seed（第 1 阶段，从 189 份技能文档推出） | 1,244 条，覆盖 18 个职业、83 个 DWA、16 种 execution pattern |
| 进入第 2 阶段的 seed | 47 |
| 找不到够用的公开文件，在第 2 阶段淘汰 | 4 |
| 出题并打分 | 41 |
| **录取的轨迹** | **33**（占打分题的 80%） |
| 工作区建好、没跑完 | 2 |

录取的 33 道覆盖 16 个职业、15 种 execution pattern、27 个 DWA。

| 每道题平均 | 数值 |
|---|---|
| 工作区文件 | 12.5 个 |
| evidence graph | 115 个事实，48 条跨文件的边 |
| 题面 | 597 词 |
| teacher 做题 | 43 次工具调用（20–119 次），13 分钟。GraphForge 公开的金融类轨迹平均 58 次 |
| 已知花费（不含 teacher） | 中位 $3.4（$1.3–9.0），主要取决于试做用哪个模型 |

**录取的轨迹质量如何。** 详见 [results/](results/README.md)：

| 测的是什么 | 结果 |
|---|---|
| 两个 judge 判得是否一致（2,592 条标准） | 一致率 94.9%，Cohen's κ = 0.74 |
| 录取的轨迹对不对：录取后独立盲审，逐条核对交付物里的 44 万条数字、公式和引用 | 33 道里 29 道没有实质错误、要求全部做到（88%），其中 18 道带页码、条款号这类小错 |
| 轨迹有多长（录取的 33 条） | 中位 9.5 万 token，平均 40 次工具调用 |

**没录取的 8 道。** 7 道是交付物里有写错的地方，1 道是题面有一行没做到（同时有几种原因的，按主要的一种算）：

| 原因 | 道数 | 例子 |
|---|---|---|
| 数字算错或用错 | 4 | lending-2 把另一家银行的利率 2.51% 当成 Truist 的（实为 2.81%），排名因此错了 |
| 引错出处或原文 | 2 | account-opening-compliance-1 把合同第 3.14 条写成第 3.13 条 |
| 对文件的不实描述 | 1 | financial-planning-integration-8 说一份 PDF 的页码重复，实际是连续的 |
| 题面要求的一行没做到 | 1 | order-lifecycle-3 没有对每一类规则说明股票和期权的差别 |

有 3 道只因小错被拒，例如波动率写成 0.36%，而同一文件的表格里是 0.35%。

## 几个测出来的结论

这些是做的过程中量出来的，决定了现在的设计。

1. **论文的加权分不稳定。** 同一份提示词写 3 次 rubric，高权重的条目分别有 4、14、15 条，同一份交付物收不收会跟着变。
   按 Q > 0.90 录取的 35 次里，有 6 次带着 judge 标出的错误。所以准入不用加权分，改用下一节的三条。
2. **让模型整理的清单会偏离题面。** 模型从题面整理出的 453 条清单里，只有 70 条是题面原话，其余被改写，常带进文件里的细节。
   所以清单直接取题面原句，由程序切分。
3. **模型写的标准不能当判错的证据。** journal-entry-prep-10 的一条标准，把"同一天、同一合同号才算一对冲销"当成唯一答案。
   交付物按题面允许的另一种配对方式数出 47 对，因此被判为写错。所以"写错"只认工作区文件或交付物本身作为证据。
4. **试做能找出题面的毛病。** 41 道里有 14 道，试做的模型报告了做不了的地方，比如缺文件、题面和文件矛盾，题面据此改了对应的一行。
5. **judge 会漏掉错误，漏多少取决于用哪个模型。** 在同样 5 道题的交付物上，Gemini + DeepSeek 抓到 4 处核实过的错误，
   Sonnet + DeepSeek 一处没抓到。录取后的盲审也一样：前一组录取的 18 道里 1 道有问题，后一组的 15 道里 3 道。所以 judge 用 Gemini 和 DeepSeek 两家一起打。

## 流程

```mermaid
flowchart LR
  A[O*NET 职业和 DWA<br>+ 技能文档] --> B[1 seed]
  B --> C[2 workspace<br>search agent 下载真实文件]
  C --> D[3 specification<br>evidence graph → 题面 → 试做 → rubric]
  D --> E[4 teacher<br>只凭题面和文件做题]
  E --> F[5 admission<br>程序检查 + 两个 judge]
  F --> G[录取的轨迹]
```

| 阶段 | 做什么 | 留下什么 | 代码 |
|---|---|---|---|
| 1 seed | 从公开的技能文档推出一类工作：职业、DWA、work demand、execution pattern、文件类型。不指定公司 | `seeds.jsonl` | `seed.py` |
| 2 workspace | search agent 给这类工作找一个真实案例，只从官方网站下载文件，不合成任何内容 | `workspace/`、`workspace.json` | `workspace.py` |
| 3 specification | agent 读文件抽出事实，每条事实由程序核对原文或重跑代码；据此写题面；另一家的模型试做一遍；最后写 rubric | `evidence_graph.json`、`specification.json`、`reference/` | `specification.py`、`reference.py` |
| 4 teacher | teacher 只拿题面和文件做题 | `runs/<名字>/`：轨迹、交付物 | `teacher.py` |
| 5 admission | 程序检查交付物，两个 judge 打分，决定收不收 | `admission.json` | `admission.py` |

**准入规则。** 三条都满足才收：

1. **程序检查通过：** 要求的文件都在、能打开，有要求的工作表和公式，重算后没有 Excel 错误；做题过程自己结束，没有原地打转。
2. **题面的每一行都做到：** 清单就是题面本身，逐字不改。
3. **没有写错：** judge 指出的错误要摘出交付物原文，并指明是哪个工作区文件或交付物的哪一处证明它错，否则不算。

模型写的细节标准（rubric）也打分，但只作记录，不决定收不收。

## 使用

需要 Python 3.12、Docker 和 Harbor 0.25.0。Harbor 是在容器里运行 agent 工具的开源框架。

```bash
pip install -e ".[dev]"
uv tool install harbor==0.25.0
docker build -t datasyn-sandbox:0.5 docker/sandbox
```

**密钥**写在项目根目录的 `.env` 里（不进 git）：

```
DEEPSEEK_API_KEY=...      # 单次调用（seed、题面、rubric）、search agent、evidence agent、一个 judge
GEMINI_API_KEY=...        # 另一个 judge；可以在配置的 gemini.keys 里再列几个 key 一起用
ANTHROPIC_API_KEY=...     # 试做，以及 teacher 的备选
OPENAI_API_KEY=...        # teacher
OPENAI_BASE_URL=...       # 只在单次调用用 gpt-* 模型时需要；teacher 的接口写在配置里
```

teacher 的接口（配置里 `teacher.base_url`）现在指向本机的一个代理，由 `datasyn forward` 转给容器。
直接用 OpenAI 的接口时，改成 `https://api.openai.com/v1`，不需要 `datasyn forward`。

**数据**放在 `data/raw/onet/`（不进 git）：从 [O\*NET 数据库](https://www.onetcenter.org/database.html)下载 31.0 版的
Task Statements 和 Tasks to DWAs 两张表，存成 `task_statements_31_0.csv` 和 `tasks_to_dwas.csv`。
技能文档由第 1 阶段自己从 GitHub 下载。

```bash
datasyn seed --config configs/finance.yaml --derive     # 第 1 阶段，只需做一次
datasyn forward --config configs/finance.yaml           # 模型接口只在本机监听时，另开终端一直开着
datasyn batch --n 8 --config configs/finance.yaml       # 按覆盖面挑 8 条 seed 跑完第 2 到第 5 阶段；没跑完的先续跑
datasyn summary                                         # 漏斗、覆盖面、质量信号、花费，写到 SUMMARY.md
datasyn show <task_id>                                  # 一道题的全部产出汇成 TASK.md
datasyn export                                          # 全部打过分的题的轨迹和交付物，写到 dataset/
```

每个阶段也能单独跑（`workspace`、`spec`、`teach`、`admit`、`task`），`datasyn -h` 列出全部命令。一道题从头到尾会启动 6 次 agent。

**换模型和 agent 工具。** 五个 agent 角色在 `configs/finance.yaml` 里各有一段同样格式的设置，换工具或模型只改这里：

| 角色 | 现在的设置 |
|---|---|
| search agent | Claude Code + deepseek-flash |
| evidence agent | Claude Code + deepseek-flash |
| 试做 | Claude Code + claude-sonnet-5-5 |
| teacher | Codex + gpt-6.2-sol（备选：Claude Code + claude-sonnet-5-5） |
| judge | Gemini CLI + gemini-4-hydrogen，和 Claude Code + deepseek-flash，一起打 |

```yaml
teacher:
  agent: codex              # codex、claude-code 或 gemini-cli
  model: gpt-6.2-sol
  effort: high
  timeout_sec: 3600
  base_url: ...             # gemini-cli 不需要
  api_key_name: OPENAI_API_KEY
  context_window: 1000000
```

三套工具都通过 Harbor 在同一个沙箱镜像里运行，入口只有一个：`agents.py` 的 `run()`。
每套工具能连的接口是固定的：Codex 要 OpenAI 的 Responses 接口，Claude Code 要 Anthropic 格式的接口，Gemini CLI 只连 Google。
写了接不上的搭配，启动前就会报错。

## 目录

```
configs/finance.yaml     全部设置：职业范围、技能文档来源、模型、每个 agent 角色
src/datasyn/
  seed.py  workspace.py  specification.py  reference.py  teacher.py  admission.py     五个阶段
  agents.py              在沙箱里运行一个 agent
  batch.py               一条 seed 走完全程、批量、汇总
  report.py              每道题的 TASK.md
  llm.py                 返回指定格式 JSON 的单次模型调用，结果缓存在磁盘上
  config.py  cli.py      路径和设置；命令行
  prompts/               全部提示词，每个一份文件
  harbor_agents/         Gemini CLI 的接入和下载工具
docker/sandbox/          沙箱镜像
examples/                一道录取题的全部产出
dataset/                 全部 41 道题的轨迹和交付物（datasyn export 生成）
results/                 全部结果的数据表、盲审，以及重新计算的脚本
tests/                   程序逻辑的单元测试（pytest）
docs/design.md           设计说明
```

## 局限

- **错误不保证查出。** 判写错要 judge 摘出原文、由程序核对；判做到只凭 judge 写的理由，程序不核对，而一份交付物引用上百个数字，
  核对哪些由 judge 自己定。录取后的盲审在 33 道里查出 3 道有实质错误、1 道漏了一项要求，这 4 道都是被判"做到"放过的（见 results/），
  其中 3 道是 Sonnet + DeepSeek 打的分（这一组录取了 15 道）。盲审本身也会漏，所以真实的比例可能更高。
- **样本小，来源不完全一样。** 41 道题里，31 道的工作区由早一版的 search agent（Codex + DeepSeek，没有搜索引擎）建，5 道由 Gemini CLI 加
  Google 搜索建，5 道由现在的设置建。
- **交付类型偏窄。** 题面提示词允许 6 种文件类型（xlsx、docx、pdf、pptx、csv、md），实际只出现了 xlsx、docx、pptx。
- **花费不全。** teacher 用的模型价格未知，没有计入。

## 来源和许可

- 技能文档来自 4 个 GitHub 仓库（Apache-2.0 或 MIT），仓库和提交号写在配置文件里。
- 职业和 DWA 来自 O\*NET 31.0。
- 工作区文件都是从官方网站下载的公开文件，每个文件的地址记在 `workspace.json` 里，本仓库不附带这些文件。
- GraphForge 公开的数据只用来对照格式和统计，没有随本项目分发。
