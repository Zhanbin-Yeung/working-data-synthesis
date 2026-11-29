"""Stage 3: the program's checks on what the models write."""
import pytest

from datasyn import specification


def test_evaluate_does_the_arithmetic_and_returns_the_numbers_used():
    assert specification.evaluate("(641.2 - 187.4) / 4580.0") == (pytest.approx(0.0990829694), [641.2, 187.4, 4580.0])
    assert specification.evaluate("1,250 × 2 − 500 = 2000")[0] == 2000       # commas, typographic signs, an appended result
    assert specification.evaluate("12.5% * 100")[0] == 1250
    with pytest.raises(ValueError):
        specification.evaluate("revenue / 4")
    with pytest.raises(ValueError):
        specification.evaluate("__import__('os').getcwd()")


def test_quoted_accepts_a_passage_joined_from_two_places():
    statement = specification._squash("Build a `Summary` sheet with totals by entity. Flag every gap over $1m in the memo.")
    assert specification._quoted("Build a Summary sheet with totals by entity.", statement)       # marks ignored
    assert specification._quoted("totals by entity ... Flag every gap over $1m", statement)
    assert specification._quoted("Build a Summary sheet with totals by entity. / Flag every gap over $1m in the memo.", statement)
    assert not specification._quoted("totals by entity ... Flag every gap over $5m", statement)
    assert not specification._quoted("Flag", statement)                                            # too short to count


NODES = {"n1": {"id": "n1", "file": "10k.htm", "values": [{"value": 641.2}]},
         "n2": {"id": "n2", "file": "10k.htm", "values": [{"value": 4580000.0}]},       # the same figure in thousands
         "n3": {"id": "n3", "file": "bank.csv", "values": []}}


def criterion(**over):
    return {"description": "The margin is on the Summary sheet.", "evidence_anchors": ["n1"], "deliverable_ids": ["d1"],
            "formula": "", "unit": "", "asked_by": "Compute the margin.", "outline_item": "o1", **over}


def test_compile_criterion_computes_the_number_and_adds_the_node_the_model_left_out():
    problems = []
    out = specification.compile_criterion("c1", criterion(formula="641.2 / 4580.0 * 100", unit="%"), NODES, {"d1"}, problems)
    assert out["expected_value"] == pytest.approx(14.0)
    assert out["evidence_anchors"] == ["n1", "n2"] and out["anchors_added_by_program"] == ["n2"]
    assert out["formula_numbers_not_in_anchors"] == [] and not problems            # 100 is a constant


def test_compile_criterion_reports_numbers_no_node_carries():
    problems = []
    out = specification.compile_criterion("c1", criterion(formula="641.2 - 77.7"), NODES, {"d1"}, problems)
    assert out["formula_numbers_not_in_anchors"] == [77.7] and "no node carries" in problems[0]


def test_compile_criterion_needs_an_anchor_or_a_passage_of_the_statement():
    problems = []
    assert specification.compile_criterion("c1", criterion(evidence_anchors=["n9"], asked_by=""), NODES, {"d1"}, problems) is None
    kept = specification.compile_criterion("c2", criterion(evidence_anchors=[], deliverable_ids=["d7"]), NODES, {"d1"}, [])
    assert kept["evidence_anchors"] == [] and kept["deliverable_ids"] == ["d1"]     # an unknown deliverable: all of them


def test_compile_specification_drops_a_criterion_the_statement_does_not_ask_for():
    task = {"task_statement": "Compute the margin for 2025 and put it on the Summary sheet.",
            "edges": [{"source": "n1", "target": "n3", "relation": "reconcile", "note": ""},
                      {"source": "n1", "target": "n8", "relation": "derive", "note": ""}],
            "deliverables": [{"deliverable_id": "d1", "filename": "m.xlsx", "type": "xlsx"}],
            "file_roles": [{"file": "10k.htm", "role": "core", "note": "the figures"}]}
    rubric = {"outline": [{"id": "o1", "asked_by": "Compute the margin for 2025"},
                          {"id": "o2", "asked_by": "Compare it with the peer median"}],
              "criteria": [criterion(), criterion(outline_item="o2"), criterion(outline_item="o9")]}
    manifest = {"files": [{"workspace_path": "10k.htm", "type": "htm", "source": "real_public_file", "url": "u"},
                          {"workspace_path": "bank.csv", "type": "csv", "source": "real_public_file", "url": "u"}]}
    seed = {"seed_id": "margin-1", "dwa": {"name": "Analyze financial records."}}
    graph, spec, problems, dropped = specification.compile_specification(task, rubric, list(NODES.values()), manifest, seed)
    assert [c["criterion_id"] for c in spec["rubric_json"]["criteria"]] == ["c1"]
    assert [d["criterion_id"] for d in dropped] == ["c2", "c3"]                     # ids are not renumbered
    assert graph["edges"] == [{"source": "n1", "target": "n3", "relation": "reconcile", "note": "", "cross_file": True}]
    assert any("missing node" in p for p in problems)
    assert [f["workspace_role"] for f in spec["reference_files_spec"]] == ["core", "supporting"]
    assert spec["prompt"] == task["task_statement"] and spec["task_id"] == "margin-1"


def test_a_quoted_fact_must_print_its_numbers():
    assert specification._printed(1250.4, "EBITDA was $1,250.4 million")
    assert specification._printed(-35.0, "a loss of (35.0)")
    assert not specification._printed(1250.0, "EBITDA was $1,250.4 million")


def test_listed_file_takes_a_rendering_for_its_file():
    paths = {"a.pdf", "notes.txt"}
    assert specification._listed_file("/workspace/_text/a.pdf.txt", paths) == "a.pdf"
    assert specification._listed_file("notes.txt", paths) == "notes.txt"
