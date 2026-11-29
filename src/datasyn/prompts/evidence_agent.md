You are reading a workspace of real public files that was assembled for a piece of professional work. Someone else will later write a task from what you record, so your job is only to read the files and record the facts in them that the work would draw on. Do not do the work itself.

The work
- occupation: {occupation}
- work demand: {work_demand}
- the case: {company}

The files are in /workspace (your working directory):
{files}

How to read them
- /workspace/_text/ holds a plain-text rendering of every file that has one, under the same name plus ".txt" (HTML and PDF as text, table cells separated by " | "; workbooks cell by cell). Read and search these renderings with shell tools (grep, sed, head) or Python. Do not print whole large files; look for the parts the work needs.
- Data files (CSV, XLSX, JSON, XML) and archives (ZIP) can be large or have no rendering: explore them with Python (pandas, zipfile, json), and read what the columns mean from any definitions file in the workspace before using them.
- You have no network access. Use only these files.

What to record: 60 to 150 facts in total, covering every file that matters for the work and the different things the work needs rather than many variants of one figure. Prefer specific figures, terms, definitions, thresholds, dates and rules over general description. A fact is one of two kinds.

1. A quoted fact — something a file states.
   - quote: a passage copied EXACTLY from the file's rendering in /workspace/_text/ (one line or a few consecutive lines, at most 400 characters; for a table row, copy the row as it appears there). A program will look for it there character by character, so copy it with a tool instead of retyping it.
   - values: the numbers the fact rests on, each exactly as printed in the quote, without rescaling (negative if shown in parentheses).
2. A computed fact — a figure you derive from a data file or archive that no passage states: a count, a total, a value looked up in a table by key, a statistic over a column.
   - code: a short self-contained Python snippet that, run with /workspace as the working directory, reads the file and prints each value on its own line and nothing else. A program will run it and compare. Keep it to the one fact; no network, no writes.
   - values: the numbers the snippet prints, in order.
   - quote: empty.

For every fact also give:
- file: the file's path as listed above (for a computed fact, the file the snippet reads).
- fact: one sentence stating what the file says or what was computed, with the period or date it refers to and the unit.
- values[].name, values[].unit (for example "USD millions", "USD thousands", "%", "x", "shares", "rows"), values[].period. Empty list if the fact has no number.
- use: a short phrase on how the work would use this fact.

Before finishing, check your own output: every quote is found in its rendering, and every snippet runs and prints the values you recorded. Then write /workspace/output/facts.json:
{{"facts": [{{"file": "...", "fact": "...", "quote": "...", "code": "", "values": [{{"name": "...", "value": 0, "unit": "...", "period": "..."}}], "use": "..."}}]}}
