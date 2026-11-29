"""Stage 3: the program's checks on a blocked entry of the reference attempt and on the edit that answers it."""
from datasyn import reference

LINES = ["Use the FY2025 10-K and the lender presentation.", "Report covenant headroom for each facility.",
         "Report covenant headroom at year end."]


def entry(**over):
    return {"kind": "missing", "request": "the lender presentation", "file": "10k.htm", **over}


def test_an_entry_is_acted_on_only_if_it_points_at_one_line_and_a_real_file(tmp_path):
    (tmp_path / "10k.htm").write_text("<p>Total debt was $1,200 million at year end.</p>")
    assert reference._check_entry(entry(), LINES, tmp_path) == (0, "")
    assert reference._check_entry(entry(request="covenant headroom"), LINES, tmp_path)[0] is None       # on two lines
    assert reference._check_entry(entry(file="missing.pdf"), LINES, tmp_path)[0] is None
    assert reference._check_entry(entry(kind="unclear"), LINES, tmp_path)[0] is None
    said = entry(kind="contradicted", file_says="Total debt was $1,200 million")
    assert reference._check_entry(said, LINES, tmp_path) == (0, "")
    assert reference._check_entry({**said, "file_says": "Total debt was $900 million"}, LINES, tmp_path)[0] is None


def test_an_edit_may_only_touch_the_quoted_words_briefly_and_say_nothing_about_the_files():
    line, e = LINES[0], entry()
    ok = reference._check_edit(line, e, "and the lender presentation", "and any lender materials you have")
    assert ok == ""
    assert "not a stretch" in reference._check_edit(line, e, "the bank book", "x")
    assert "does not touch" in reference._check_edit(line, e, "FY2025 10-K", "FY2025 annual report")
    assert "talks about the files" in reference._check_edit(line, e, "the lender presentation", "the lender presentation, which is not provided")
    assert "adds a file name" in reference._check_edit(line, e, "the lender presentation", "the lender deck lenders.pptx")
    long = "the lender presentation " + "and more words " * 6
    assert "words longer" in reference._check_edit(line, e, "the lender presentation", long)
