"""Stage 2: what goes into a workspace, and how a file is read as text."""
import hashlib

import openpyxl

from datasyn import workspace


def test_collect_leaves_out_missing_empty_and_duplicate_files(tmp_path):
    downloaded, ws = tmp_path / "downloaded", tmp_path / "workspace"
    (downloaded / "files").mkdir(parents=True)
    ws.mkdir()
    (downloaded / "files" / "a.htm").write_text("<p>one</p>")
    (downloaded / "files" / "copy.htm").write_text("<p>one</p>")
    (downloaded / "files" / "empty.csv").write_text("")
    listed = [{"path": f"files/{n}", "url": f"https://x.gov/{n}", "what": "w"} for n in ("a.htm", "copy.htm", "empty.csv", "gone.pdf")]
    listed.append({"path": "../outside.txt", "url": "https://x.gov/o"})
    files, left_out = workspace._collect(listed, downloaded, ws)
    assert [f["workspace_path"] for f in files] == ["a.htm"]
    assert files[0]["sha256"] == hashlib.sha256(b"<p>one</p>").hexdigest() and files[0]["type"] == "htm"
    assert {f["file"]: f["why"] for f in left_out} == {"copy.htm": "duplicate", "empty.csv": "missing or empty",
                                                      "gone.pdf": "missing or empty", "outside.txt": "missing or empty"}


def test_html_is_read_as_visible_text_with_table_cells_apart(tmp_path):
    p = tmp_path / "f.html"
    p.write_text("<html><head><title>t</title></head><body><script>x()</script><p>Net   sales</p>"
                 "<span style='display: none'>hidden</span><table><tr><td>2025</td><td>1,200</td></tr></table></body></html>")
    assert workspace.file_text(p) == "Net sales\n2025 | 1,200"


def test_a_workbook_is_read_cell_by_cell_with_formulas_shown(tmp_path):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"], ws["B1"], ws["B2"] = "Revenue", 120, "=B1*2"
    p = tmp_path / "m.xlsx"
    wb.save(p)
    assert workspace.file_text(p).splitlines() == ["## sheet: Summary (2 rows x 2 columns)", "A1: Revenue | B1: 120",
                                                   "B2: =B1*2 -> None"]            # no result until it is recalculated


def test_archives_and_images_have_no_text(tmp_path):
    p = tmp_path / "a.zip"
    p.write_bytes(b"PK")
    assert workspace.file_text(p) == ""
