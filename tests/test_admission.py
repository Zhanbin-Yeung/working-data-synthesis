"""Stage 5: the parts of admission that are plain program logic."""
import pytest
import json

from datasyn import admission


def test_statement_lines_cuts_sentences_and_keeps_every_word():
    statement = ("From: Treasury Operations\n\n"
                 "Please rebuild the cash forecast. Use the 10-K and the bank file.\n"
                 "- `Summary` — totals by entity. Flag any gap over $1m.\n"
                 "1. Memo.docx with the conclusion.")
    lines = admission.statement_lines(statement)
    assert lines == ["From: Treasury Operations",
                     "Please rebuild the cash forecast.", "Use the 10-K and the bank file.",
                     "- `Summary` — totals by entity. Flag any gap over $1m.",      # a list item stays whole
                     "1. Memo.docx with the conclusion."]
    assert "".join(lines).replace(" ", "") == statement.replace("\n", "").replace(" ", "")


def test_statement_lines_does_not_cut_after_an_abbreviation_or_a_short_label():
    assert admission.statement_lines("Apply Rev. Proc. 2024-28 to each wallet. Then report the basis.") == [
        "Apply Rev. Proc. 2024-28 to each wallet.", "Then report the basis."]
    assert admission.statement_lines("See Note No. 4 for U.S. Treasury holdings.") == [
        "See Note No. 4 for U.S. Treasury holdings."]
    # "Scope." has fewer than four words, so it is not a line of its own
    assert admission.statement_lines("Scope. Cover the three funds named in the mandate.") == [
        "Scope. Cover the three funds named in the mandate."]


def test_checklist_is_the_statement_line_by_line():
    spec = {"prompt": "Build the three-statement model. Explain the result in a memo.",
            "deliverable_files_spec": [{"deliverable_id": "d1"}]}
    rows = admission.checklist(spec)
    assert [r["criterion_id"] for r in rows] == ["s1", "s2"]
    assert rows[1]["line"] == "Explain the result in a memo." and rows[1]["deliverable_ids"] == ["d1"]
    assert rows[1]["line"] in rows[1]["description"]


def judge(model, **scores):
    """A judge's output: scores given as id=(met, wrong, quote, shown_by, shown_in)."""
    rows = []
    for k, v in scores.items():
        met, wrong, quote, shown, where = (*v, "", "", "")[:5]
        rows.append({"criterion_id": k, "met": met, "wrong": wrong, "quote": quote, "shown_by": shown,
                     "shown_in": where, "reason": f"{model} on {k}"})
    return {"model": model, "usage": {"input_tokens": 10, "output_tokens": 1, "cost_usd": 0.5}, "scores": rows}


RENDERED = {"model.xlsx": "C7: Truist rate 2.51% | D7: rank 1 | E9: Volatility 0.36% | F2: Table volatility 0.35%"}
SOURCES = {"rfp.pdf": "Bid summary: Truist 2.81% fixed; Atlantic Union 2.51% with a 15-year reset."}


def test_met_is_met_if_either_judge_finds_it_met():
    merged = admission._merge([judge("A", s1=(True, False)), judge("B", s1=(False, False))], RENDERED, SOURCES)
    row = merged["scores"][0]
    assert row["met"] is True and row["by_judge"] == {"A": {"met": True, "wrong": ""}, "B": {"met": False, "wrong": ""}}
    assert merged["usage"] == {"input_tokens": 20, "output_tokens": 2, "cost_usd": 1.0}


@pytest.mark.parametrize("shown_in", ["rfp.pdf", "/workspace/rfp.pdf", "rfp.pdf (Bid Summary, PDF p. 9)",
                                      "/workspace/deliverables/_rendered/model.xlsx.txt"])
def test_a_wrong_vetoes_when_its_quote_is_there_and_a_file_shows_it(shown_in):
    a = judge("A", f2=(False, True, "Truist rate 2.51%", "Truist 2.81% fixed (paraphrased)", shown_in))
    row = admission._merge([a, judge("B", f2=(True, False))], RENDERED, SOURCES)["scores"][0]
    assert row["wrong"] is True and row["by_judge"]["A"]["wrong"] == "veto" and row["quote"] == "Truist rate 2.51%"
    assert admission._wrong({"scores": [row]}) == {"wrong": ["f2"], "wrong_not_shown": []}


@pytest.mark.parametrize("quote, shown_in", [
    ("Truist rate 2.51%", "/workspace/_task/source_facts.txt"),       # a model's reading of the files
    ("Truist rate 2.51%", "/workspace/_task/criteria.txt"),
    ("Truist rate 2.51%", ""),
    ("words that are not in the deliverable", "rfp.pdf"),
])
def test_a_wrong_shown_by_a_model_or_quoting_nothing_does_not_veto(quote, shown_in):
    row = admission._merge([judge("A", c40=(False, True, quote, "exactly 43 pairs", shown_in))], RENDERED, SOURCES)["scores"][0]
    assert row["wrong"] is False and row["flagged"] is True
    assert admission._wrong({"scores": [row]})["wrong_not_shown"] == ["c40"]


def test_the_judge_whose_wrong_vetoes_gives_the_quote():
    weak = judge("A", f2=(False, True, "Volatility 0.36%", "", "_task/source_facts.txt"))
    strong = judge("B", f2=(False, True, "Truist rate 2.51%", "Truist 2.81% fixed", "rfp.pdf"))
    row = admission._merge([weak, strong], RENDERED, SOURCES)["scores"][0]
    assert row["wrong"] is True and row["quote"] == "Truist rate 2.51%" and row["shown_in"] == "rfp.pdf"


def test_quote_found_takes_pieces_joined_with_dots_and_ignores_short_quotes():
    text = "Total assets rose to 5,075. Dividends were restricted in 2025."
    assert admission._quote_found("total assets rose ... dividends were restricted", text)
    assert not admission._quote_found("total assets rose ... dividends were unrestricted", text)
    assert not admission._quote_found("5,075", text)


def test_score_counts_the_checklist_and_the_detailed_criteria_apart():
    asked = [{"criterion_id": "s1", "line": "Build the model."}, {"criterion_id": "s2", "line": "Explain it."}]
    criteria = [{"criterion_id": "c1"}, {"criterion_id": "c2"}]
    judged = {"scores": [{"criterion_id": "s1", "met": True}, {"criterion_id": "s2", "met": False},
                         {"criterion_id": "c1", "met": True}, {"criterion_id": "c2", "met": "partly"}]}
    out = admission._score(asked, criteria, judged, {"c1": False})
    assert out["coverage"] == 0.5 and out["checklist_unmet"] == ["s2"]
    assert out["detail_coverage"] == 0.5                      # anything but true counts as not met
    assert out["judge_and_program_disagree"] == ["c1"]        # met, but the program did not find its number
    assert [r["criterion_id"] for r in out["criteria"]] == ["s1", "s2", "c1", "c2", "f1", "f2"]
    assert out["criteria"][-1]["reason"] == "not scored by the judge"


def test_number_search_allows_a_change_of_scale_but_not_a_near_miss():
    numbers = admission.deliverable_numbers({"a.md": "## sheet: Summary (40 rows x 8 columns)\nEBITDA $1,250.4m (12.5%)"})
    assert 40.0 not in numbers                                  # the rendering's own header line is left out
    assert admission._found(1250.4, numbers) and admission._found(1_250_400_000, numbers)
    assert admission._found(0.125, numbers)                     # a percentage given as a fraction
    assert not admission._found(1300, numbers)


def call(name, arguments, call_id):
    return {"id": call_id, "type": "function", "function": {"name": name, "arguments": json.dumps(arguments)}}


def test_trajectory_checks_count_repeats_but_not_waiting():
    result = {"finished": True, "error": None, "turns": 9, "tool_calls": 9}
    same = [m for i in range(5) for m in (
        {"role": "assistant", "content": "", "tool_calls": [call("exec_command", {"cmd": "python build.py"}, f"a{i}")]},
        {"role": "tool", "tool_call_id": f"a{i}", "content": f"Chunk ID: {i}\nWall time: 0.{i} seconds\nTraceback"})]
    waiting = [m for i in range(5) for m in (
        {"role": "assistant", "content": "", "tool_calls": [call("write_stdin", {"chars": ""}, f"w{i}")]},
        {"role": "tool", "tool_call_id": f"w{i}", "content": "still running"})]
    finished, repeats = admission.trajectory_checks(result, same)
    assert finished["ok"] and not repeats["ok"] and "5x" in repeats["detail"]
    assert all(c["ok"] for c in admission.trajectory_checks(result, waiting))
    assert not admission.trajectory_checks({**result, "error": "AgentTimeoutError"}, [])[0]["ok"]


def test_excerpt_leaves_short_deliverables_alone_and_cuts_long_sheets():
    short = {"a.md": "hello"}
    assert admission.excerpt(short) == short
    long = {"big.xlsx": "## sheet: Data (9 rows)\n" + "\n".join(f"A{i}: {'x' * 1000}" for i in range(2000))}
    cut = admission.excerpt(long)["big.xlsx"]
    assert len(cut) < admission.MAX_SHOWN_CHARS and "more lines of this part are not shown" in cut


def _workbook(path, formula_value, text_value):
    from openpyxl import Workbook
    wb = Workbook()
    ws = wb.active
    ws.title = "Data"
    ws["A1"] = formula_value
    ws["B1"] = text_value
    wb.save(path)


def test_formula_errors_reports_a_formula_cell_that_recalculates_to_an_error(tmp_path):
    _workbook(tmp_path / "orig.xlsx", "=1/0", "=SUM(A1)")
    _workbook(tmp_path / "calc.xlsx", "#DIV/0!", 5)          # openpyxl stores "#DIV/0!" as an error value
    assert admission.formula_errors(tmp_path / "orig.xlsx", tmp_path / "calc.xlsx") == ["Data!A1: #DIV/0!"]


def test_formula_errors_ignores_error_looking_text_that_is_not_a_formula(tmp_path):
    _workbook(tmp_path / "orig.xlsx", "#N/A", "n/a")
    _workbook(tmp_path / "calc.xlsx", "#N/A", "n/a")
    assert admission.formula_errors(tmp_path / "orig.xlsx", tmp_path / "calc.xlsx") == []


def test_formula_errors_is_empty_for_a_clean_workbook(tmp_path):
    _workbook(tmp_path / "orig.xlsx", "=1+1", "total")
    _workbook(tmp_path / "calc.xlsx", 2, "total")
    assert admission.formula_errors(tmp_path / "orig.xlsx", tmp_path / "calc.xlsx") == []
