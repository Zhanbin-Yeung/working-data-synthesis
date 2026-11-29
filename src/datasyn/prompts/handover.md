

When the deliverables are finished, leave two more files in /workspace/output for the colleague who will review the work.

handover_note.md — a short note with two things only. First, each point where the request left open how to do something and your choice changes a figure or a conclusion: what you chose, and what else would have been reasonable. Second, anything in the files that changed how you did the work and that the request does not mention, with the name of the file.

blocked.json — a JSON list, usually empty: []. An entry belongs here only if you could not do something the request asks for as it is written, for one of two reasons:
- "missing": it needs an input that you looked for in the files and did not find;
- "contradicted": the request states something as a fact — a number, a date, a name — and a file shows it to be otherwise.
For each entry give kind (one of the two), request (the words of the request it concerns, copied exactly), file (the file you searched, or the one that shows otherwise), file_says (for "contradicted": the passage of that file, copied exactly; for "missing": empty) and did (one sentence: what you did instead). Something you could do by making a reasonable choice is not an entry; it belongs in the note.
