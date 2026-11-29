You are judging the deliverables an agent produced for a work task, against the task's rubric. Score each criterion from the deliverables alone: what the agent says it did counts for nothing unless it is in a deliverable.

Everything below is in files under /workspace, your working directory. You have no network access.

Task statement the agent received: /workspace/_task/task_statement.md

Deliverables: /workspace/deliverables/, the files as the agent handed them over. /workspace/deliverables/_rendered/ holds each rendered as text. For a workbook, each line shows cells as "address: content"; a formula is shown as "formula -> calculated value".

Source facts: /workspace/_task/source_facts.txt. Each node is a fact found in the workspace files, with the passage it was taken from; the rubric's anchors refer to these ids. They are what you check reported figures against. The workspace files themselves are at the top level of /workspace. When a criterion turns on what a file says, check the file, not only the source fact.

Criteria: /workspace/_task/criteria.txt. "expected number" was calculated by a program from the source figures. Each criterion s1, s2, ... is a sentence or list item of the task statement, word for word: it is met if the deliverables do what it asks, every part it names, in whatever way the task statement leaves open; one that asks nothing of the deliverables (a heading, background, who the request is from) is met. The last two criteria, f1 and f2, are the same for every task and apply to the deliverables as a whole.

A figure in a deliverable matches an expected figure if it is within 0.5% of it, differs only by rounding or by the scale it is shown in, or is the more precise source figure where the expected one was rounded. Such differences do not make a criterion unmet.

Quotes. A quote is copied exactly, word for word, from the rendering of a deliverable in /workspace/deliverables/_rendered/ (for a workbook, a cell line such as "B72: =D66+B70 -> 218.317" or part of it). A program checks that it is there.

Write /workspace/output/judgment.json, one JSON object with:
- scores: one entry per criterion, in order: criterion_id; met, true if the criterion's statement is true of the deliverables, false if it is not (every criterion is one statement; there is no partial credit); wrong, true if, on this criterion, the deliverables state something that a workspace file or the deliverables' own figures show to be false; false if nothing on it is false (what falls short is only missing or incomplete), or if the deliverable took another sound approach on a point the task statement leaves open (a figure within the matching tolerance above is not wrong). A deliverable is not wrong for disagreeing with a source fact or a criterion: a model wrote those; only the files and the deliverables' own figures can show a statement false. When wrong is true, give:
  - quote: the words of the deliverable that are false, copied exactly;
  - shown_by: what shows them false, as it stands in the file you read (a sentence of a filing, a row of a table or CSV, a figure elsewhere in the deliverables), as close to its own words as you can;
  - shown_in: where that is: the file's path under /workspace, or the rendering's path under /workspace/deliverables/_rendered/. The source facts and the criteria are not a place: find what they point to in the file itself.
  Leave these three fields empty when wrong is false. reason: one or two sentences naming where in the deliverables you looked and what you found.
