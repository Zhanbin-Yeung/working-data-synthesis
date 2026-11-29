"""Stage 1: choosing seeds by coverage, seed ids, reading a skill document."""
from datasyn import seed


def make(seed_id, occupation="13-2051.00", dwa="4.A.1", pattern="Quantitative modeling", files=("XLSX",), status="ok"):
    return {"seed_id": seed_id, "status": status, "occupation": {"soc_code": occupation}, "dwa": {"id": dwa},
            "execution_pattern": pattern, "input_file_family": list(files)}


def test_select_prefers_what_the_taken_seeds_do_not_cover():
    taken = [make("t1")]
    pool = [make("same"), make("new-occupation", occupation="13-2011.00"),
            make("all-new", occupation="13-1041.00", dwa="4.A.2", pattern="Artifact revision", files=("PDF",)),
            make("dropped", occupation="11-3031.01", dwa="4.A.9", pattern="Planning & allocation", status="dropped: x")]
    chosen = [s["seed_id"] for s in seed.select(pool, 3, taken)]
    assert chosen == ["all-new", "new-occupation", "same"]
    assert seed.select(pool + taken, 9, taken) == seed.select(pool, 9, taken)      # a taken seed is not picked again


def test_select_is_deterministic_on_ties():
    pool = [make(f"s{i}") for i in range(6)]
    assert seed.select(pool, 3, []) == seed.select(list(reversed(pool)), 3, [])


def test_seed_ids_put_the_owner_in_front_only_where_two_repositories_share_a_skill_name():
    rows = [{"situation_id": "acme/finance/dcf-model#2", "skill_id": "acme/finance/dcf-model", "skill": "dcf-model"},
            {"situation_id": "other/skills/dcf-model#1", "skill_id": "other/skills/dcf-model", "skill": "dcf-model"},
            {"situation_id": "acme/finance/KYC Review#3", "skill_id": "acme/finance/KYC Review", "skill": "KYC Review"}]
    assert seed.seed_ids(rows) == {"acme/finance/dcf-model#2": "acme-dcf-model-2", "other/skills/dcf-model#1": "other-dcf-model-1",
                                   "acme/finance/KYC Review#3": "kyc-review-3"}


def test_parse_skill_reads_the_front_matter():
    text = "---\nname: dcf-model\ndescription: >\n  Build a DCF\n  from filings.\n---\n# Steps\n1. Gather."
    assert seed._parse_skill(text, "fallback") == ("dcf-model", "Build a DCF from filings.", "# Steps\n1. Gather.")
    assert seed._parse_skill("# No front matter", "folder-name") == ("folder-name", "", "# No front matter")


def test_a_quoted_passage_must_be_in_the_skill_document():
    text = "Start from the **latest 10-K** and reconcile\nsegment revenue to the consolidated total."
    assert seed._contains(text, "start from the latest 10-K and reconcile segment revenue")
    assert not seed._contains(text, "reconcile segment revenue to the audited total")
    assert not seed._contains(text, "latest 10-K")                                  # under 20 characters
