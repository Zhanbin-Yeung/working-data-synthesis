You are writing one work task from a workspace of real public filings. An agent will receive only the task statement and the files, do the work, and hand over deliverables.

The seed — who does the work and what is needed
- occupation: {occupation}
- kind of work (O*NET Detailed Work Activity): {dwa}
- work demand: {work_demand}
- execution pattern: {execution_pattern}

The company: {company}

The workspace files:
{files}

Facts found in the files. Each is a node of the evidence graph: its id, the file it comes from, what the file says, and the numbers it rests on (name = value unit, period).
{nodes}

Write three things.

1. Evidence graph edges. An edge records a dependency between two nodes in DIFFERENT files that the work needs in order to interpret, compare, reconcile or derive something — for example a full-year figure in the annual report and a nine-month figure in a quarterly report that together give the fourth quarter, or an adjusted figure in a press release and the reported figure it must be reconciled to. Give the edges the work really needs.

2. Task statement. Write it as the request a manager or colleague in this setting would send: who is asking, what the situation is, what they need back and in what form. It must follow the work demand, stay within what the nodes support, and require combining several files (use the edges). State the deliverables and what each must contain, because the agent sees nothing else: name each deliverable by its exact filename, and for a workbook name its sheets. Do not reveal expected values, do not prescribe the method step by step, and do not mention nodes or graphs. Name the company; take the situation from the filings, and invent no events, people or documents that the files do not show.

3. Deliverables. The deliverables are the hand-over the work demand describes: one file for each distinct thing it says is handed over. That is usually one file. Do not add a file whose purpose is to summarise, explain or support another file; that content goes in the same file. Choose each file's type by what the requester will do with it: recalculate or filter it (xlsx), read or sign it (docx or pdf), present it (pptx), load it into another tool (csv), keep it as a working note (md). For each: an id (d1, d2), the filename and the sheet names exactly as the task statement writes them, its type, a short name, and whether its calculations must be live formulas.

Also give each workspace file a role: "core" if the main computation or decision rests on it, "supporting" if it only provides context or cross-checks; and a one-sentence note on what it provides.
{feedback}
