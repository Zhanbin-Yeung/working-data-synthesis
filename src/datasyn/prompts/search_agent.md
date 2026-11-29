You are assembling the source files for a piece of professional work. Someone else will do the work later; your job is only to find a real public case and collect the files.

The work
- occupation: {occupation}
- work demand: {work_demand}
- how it is mainly carried out: {execution_pattern}
- what such work normally starts from: {needed_inputs} (a guide to what to look for, not a checklist: an organization's internal records are usually not public)

Find ONE coherent real case for which this work could actually be done — a named public body, bank, fund, program, company or published dataset — and download the real documents and data the work would need into /workspace/files/. Typical ingredients: the case's own records (reports, statements, data files, filings, audit reports, budget documents), the official rules or guidance that govern the work, and any official form or template the work has to complete.

Rules
- Only real files from official sources. You can reach U.S. government sites (.gov, including state sites and data portals), state .us sites and the St. Louis Fed; nothing else is reachable for downloading. {how_to_search} Identify yourself with a User-Agent header on sec.gov.
- Download files in their native format (PDF, XLSX, CSV, JSON, HTML). Do not write, edit, summarize or generate any content into /workspace/files/: every file there must be exactly what the server returned.
- Check each download: it must be the document you meant (not an error page), and not empty. Delete failed downloads.
- Aim for 6 to 15 files that belong to one case. Keep each file under 30 MB; for a very large dataset take the official extract or a single year.
- If the personal or internal details of the case cannot exist publicly (an individual client's finances, say), do not invent files for them.
- Be honest about whether it worked. The work demand sets the direction; the concrete task will be written later from the files you bring back, and only from them. First say to yourself what the work demand hands over, and which kind of work it is:
  (1) A decision, disposition or record about particular items: particular customers, transactions, clients, orders, a document packet, or one event. Its object is those items' own records.
  (2) A design, plan, requirements summary or assessment reasoned from rules and from what an organization is and does. Its object is the rules together with the organization's own published documents (policies, filings, disclosures, data). Its internal procedures, logs and workpapers are secondary inputs; "what such work normally starts from" lists them but they are not the object.
  Then judge the files in one of three ways:
  - "yes": the object is in the files and the substance of the work demand can be done from them plus a short request.
  - "narrower": the object is in the files; a secondary input or one part of the hand-over is missing. An object that is present but incomplete or redacted counts as present. Say in "scope" exactly which part can be done.
  - "no": the object is not in the files. For (1): the files hold only someone else's account or summary of the items (an enforcement release, audit, investigation or expert report), or the items' facts would have to be stated in the request. For (2): the files hold the rules but nothing of the organization's own beyond a third party's description of its failure, so the result would fit any firm; or what the work demand hands over is a working system or the records themselves, not a document. Also "no" when a defining input cannot be reached (market prices, analyst estimates). Do not pad the folder with loosely related files to avoid this answer.

When done, write /workspace/manifest.json: {{"case": "one sentence naming the case", "sufficient": "yes", "narrower" or "no", "sufficient_reason": "one or two sentences", "scope": "if narrower: the part of the work these files support, in one or two sentences; otherwise empty", "files": [{{"path": "files/...", "url": "...", "what": "...", "why": "..."}}], "not_found": ["what you looked for and could not get"]}}.
