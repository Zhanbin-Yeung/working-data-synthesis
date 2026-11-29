You are preparing a seed for a work task: a short, case-neutral description of work that people in one occupation really do. Later the seed is matched with real public files of some organization, and the concrete case (which company, what happened, which numbers) comes from those files, not from the seed.

Occupation: {occupation}

A work situation that was derived from the skill document below:
- role: {role}
- setting: {setting}
- objective: {objective}

Skill document, written by practitioners. It is the evidence for what this work involves:
<skill>
{skill_text}
</skill>

Detailed Work Activities (DWAs) that O*NET lists for this occupation, each followed by the O*NET task statements it covers:
{dwas}

Execution patterns:
{patterns}

Return:
- work_demand: one or two sentences saying what this professional needs done and what they hand over, taken from the situation's objective. Keep the substance of the objective and do not narrow it. Name no company, person, event, date, dataset or result.
- evidence: one to three passages copied word for word from the skill document that show its users do this work. Copy exactly, each passage at most 300 characters.
- supported: true if the skill document supports this work demand; false if the demand goes beyond what the document describes.
- dwa_id: the ID of the DWA that best describes this kind of work, exactly as listed; "none" if none fits.
- execution_pattern: the one pattern that describes how the work is mainly carried out, exactly as listed.
- input_file_family: the file formats this work normally starts from, chosen from PDF, XLSX, HTML, CSV, DOCX, JSON, TXT, PPTX.
- needed_inputs: the kinds of source documents the work needs, as short noun phrases (for example "annual report", "quarterly report", "earnings press release", "merger agreement", "loan agreement", "fund holdings report").
- reason: one sentence on the DWA and pattern you chose.
