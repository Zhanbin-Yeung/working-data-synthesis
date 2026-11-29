You are writing the rubric for a work task. An agent receives only the task statement below and the workspace files, does the work, and hands over the deliverables; a judge then scores the deliverables against your rubric. The agent never sees the rubric.

The seed — who does the work and what is needed
- occupation: {occupation}
- work demand: {work_demand}

The company: {company}

Task statement:
<task>
{task_statement}
</task>

Deliverable requirements:
{deliverables}

Facts found in the workspace files. Each is a node of the evidence graph: its id, the file it comes from, what the file says, and the numbers it rests on (name = value unit, period).
{nodes}

Dependencies between nodes of different files that the work needs:
{edges}

Criteria. A usable rubric has the properties below. Each is defined by the test that shows whether it holds; the tests apply to each criterion as you write it and to the set as a whole.

Semantics: a judge can tell what a criterion asks, and any two judges decide it the same way.
- Self-contained: a judge who reads this criterion with the task statement and the deliverables, and no other criterion, can tell what each of its words refers to (which figure, sheet, section or rule) and what it requires of that thing. A reference is fine if the judge can pin it down. Where the requirement comes from a longer text, such as a rule, a policy or a passage of a file, knowing where to look is not enough: the criterion states what that text requires on the point.
- Decidable: two judges reading the same deliverables reach the same verdict. That takes a statement that is plainly true or false of the deliverables; the right answer, so that a wrong answer fails (for a figure, the formula supplies it); and, for a quality such as "clear", "complete" or "reasonable", what in the deliverable shows it. A requirement that is itself a matter of judgment is still written down to what the judge looks for, as far as it allows.
- Independent: no two criteria are met together and failed together in almost every deliverable, that is, meeting either one makes meeting the other very likely. Such a pair checks one thing twice: the rubric looks wider than it is, and one slip or one success counts twice. The two are merged, or redesigned so that they come apart.

Structure: the shape of each criterion, and how the criteria fit together.
- Atomic: a criterion checks one requirement and holds no sub-criteria. Parts that are each worth something on their own and can be met one without the other are separate criteria, since a criterion gives one verdict. Parts that are worth nothing apart, or that are almost always met or failed together, stay in one criterion. A step the deliverable need not state is not a criterion of its own, because the judge could not decide it; the result it leads to is. How finely to cut follows the task: the unit is what the task treats as one thing to get right.
- Non-redundant: no criterion is implied by another. If meeting A always means meeting B, B checks nothing that A does not, and one of the two goes. This usually comes from cutting halfway, a criterion on a whole beside criteria on some of its parts: check the whole, or check the parts.
- Consistent: one deliverable can meet every criterion at once. Two criteria that each look sound can still exclude each other, so this is a test on the whole set. A conflict that remains however the criteria are worded comes from the task statement; that point is then open, and no criterion takes either side.
- Yes means met: each criterion is one statement about the deliverables, true exactly when the requirement is met. A requirement that something be absent is stated as its absence ("the memo does not ..."), so that a yes always scores. Every criterion is written in the same form.

Completeness: the set checks what was asked, and only that.
- Complete: every requirement of the task statement is checked. A requirement is something the statement asks for in words, or something every correct response to it must contain though the statement does not say so. It is checked when a deliverable that fails it fails some criterion. What a criterion may require a part of a deliverable to contain comes from one of three places: what the task statement says that part must contain or answer; for a part that corrects or updates a workspace file, that file's content as it stands, changed only where the statement names a defect or a node shows the file is wrong; or a fact a node carries without which the response would be wrong, not merely less complete. Where none of these says what a part contains, the criterion checks that the part is there, and nothing about its content. A requirement made of many like items, such as the figures of one table, is checked through the items the work turns on, not one criterion per item.
- Relevant: every criterion checks a requirement of this task, in the sense above, however relevant anything else looks. Not requirements: the branch of a condition that this case does not trigger; background given as context rather than as a demand, including the facts in the nodes that the statement does not ask about; a prohibition the work does not come near. Background or a prohibition becomes a requirement only when a correct response has to deal with it.

Correctness: what the criteria say is so.
- True: every figure, fact and rule a criterion states is what the sources say: what the files say, as the nodes record it, and what the rules of the field are. A false criterion fails every correct deliverable.
- Sound reasoning: the reasoning a criterion asks for is right for the question: the issue it asks to have analysed arises in this case, the rule it applies governs the case, and its steps lead to its result.
- Open where the task is open: a criterion does not fail a sound way of doing the work that the task statement and the nodes leave open. On such a point it checks what holds whichever sound choice is made, and that is still something a judge can decide. Test: a deliverable that took the alternative recorded in the outline still meets the criterion.

For each criterion:
- outline_item: the id of the outline entry it checks.
- description: the criterion, one statement about the deliverables as described above. For a figure it names which figure (item, period, basis) and where in the deliverables it belongs; it does not state the value, which the formula supplies. For an open entry whose point is a conclusion the deliverable has to reach (which way a judgment, a classification or a recommendation comes out), the description requires that the deliverable states the conclusion, gives its reasons, each of which supports the conclusion, and deals with each finding listed in the description that points against the conclusion it reaches. The findings listed are those that fixed entries of this outline check and that bear on this conclusion, whichever way they point; if there are none, none are listed.
- formula: if the criterion checks a figure (a criterion checks at most one), an arithmetic expression that computes exactly that figure from node values, written with the literal numbers copied from the nodes (for example "(641.2 - 187.4) / 4580.0"). The judge is told its result as the figure the criterion expects, so it computes the figure the description names, not a total, a part or another figure. Use only numbers, + - * / and parentheses, and do not append the result. If the figure is stated directly in one node, give that number. Leave empty if the criterion does not check a figure.
- unit: the unit of the formula's result (for example "USD millions", "%", "x"); empty if no formula. A percentage is written as a percentage (12.5, not 0.125).
- evidence_anchors: the ids of every node the criterion rests on, including each node that supplies a number used in the formula.
- deliverable_ids: the deliverables in which the judge should look.
