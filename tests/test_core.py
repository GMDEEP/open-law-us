import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import common  # noqa: E402
import fl_statutes  # noqa: E402

HTML = (ROOT / "tests/fixtures/chapter_sample.html").read_text()


def parse():
    return fl_statutes.parse_chapter(HTML, "0900-0999/0999", "2026", "XLIX", "SAMPLE")


def test_parses_sections_and_numbering():
    docs = parse()
    assert [m["section"] for _, m, _ in docs] == ["999.01", "999.02"]
    rel, meta, text = docs[0]
    assert rel == "states/fl/statutes/title-xlix/chapter-0999/999.01.md"
    assert meta["heading"] == "Purpose."
    assert meta["chapter"] == "999"
    assert meta["chapter_name"] == "SAMPLE CHAPTER FOR TESTS"
    assert "(2) Its purposes are:" in text
    assert "(b) To keep nesting." in text
    assert text.startswith("# § 999.01 Purpose.")
    assert text.strip().endswith("History: s. 1, ch. 2000-1.")
    assert meta["source_url"].endswith("URL=0900-0999/0999/Sections/0999.01.html")


def test_repealed_status():
    _, meta, text = parse()[1]
    assert meta["status"] == "repealed"
    assert text.strip()


def test_write_if_changed_is_idempotent(tmp_path):
    rel, meta, text = parse()[0]
    path = tmp_path / rel
    assert common.write_if_changed(path, dict(meta), text) == "added"
    meta2 = dict(meta, retrieved_at="2099-01-01")
    assert common.write_if_changed(path, meta2, text) == "unchanged"
    assert "2099" not in path.read_text()
    assert common.write_if_changed(path, dict(meta), text + "\nNew sentence.") == "changed"


def test_rejects_unofficial_source():
    import pytest
    with pytest.raises(ValueError):
        common.check_source("https://example.com/law")


def test_status_only_from_leading_words():
    assert fl_statutes.detect_status("Repealed statute not revived by implication.", "No statute...") == "active"
    assert fl_statutes.detect_status("Transfer of tax certificates.", "may be transferred") == "active"
    assert fl_statutes.detect_status("Repealed by s. 3, ch. 2019-1.", "") == "repealed"


def test_email_check_allows_only_government_domains():
    import validate
    assert validate.unofficial_emails("Write to SAMH.jitp@myflfamilies.com or clerk@flcourts.gov") == []
    assert validate.unofficial_emails("contact jane@gmail.com") == ["jane@gmail.com"]


def _opinion_result(cid, case, court="fla"):
    return {"cluster_id": cid, "caseName": case, "dateFiled": "2026-05-01", "court": "Supreme Court of Florida",
            "absolute_url": f"/opinion/{cid}/x/", "citation": [], "docketNumber": "SC26-1", "status": "Published"}


def test_redacts_private_emails_but_keeps_government_ones():
    assert common.redact_emails("Served: malaimo@porterwright.com, clerk@flcourts.org") == \
        "Served: [email removed], clerk@flcourts.org"


def test_opinion_found_by_both_searches_is_saved_once(tmp_path):
    import fl_opinions
    import validate
    (tmp_path / "states").mkdir()
    res = _opinion_result(11035060, "In re: Amendments to Florida Probate Rules 5.171 and 5.205")
    text = "Relocation of the ward. Comments from malaimo@porterwright.com."
    # family search first (court folder), then the rule-amendment search
    assert fl_opinions.save_opinion(res, text, "fla", False, root=tmp_path) == "added"
    assert fl_opinions.save_opinion(res, text, "fla", True, root=tmp_path) == "unchanged"
    files = list((tmp_path / "states/fl/opinions").rglob("*.md"))
    assert [f.parent.parent.name for f in files] == ["rule-amendments"]
    meta, body = common.read_doc(files[0])
    assert "rule-amendment" in meta["topic_tags"] and "relocation" in meta["topic_tags"]
    assert "porterwright" not in body
    assert validate.validate(tmp_path) == []


def test_existing_court_copy_is_moved_into_rule_amendments(tmp_path):
    import fl_opinions
    import validate
    (tmp_path / "states").mkdir()
    # a name the rule regex does not match, so the family pass files it under fla/
    res = _opinion_result(42, "Amendments to the Florida Family Law Rules")
    text = "Parenting plan, time-sharing and child support forms."
    assert fl_opinions.save_opinion(res, text, "fla", False, root=tmp_path) == "added"
    assert [f.parent.parent.name for f in (tmp_path / "states/fl/opinions").rglob("*.md")] == ["fla"]
    fl_opinions.save_opinion(res, text, "fla", True, root=tmp_path)
    files = list((tmp_path / "states/fl/opinions").rglob("*.md"))
    assert [f.parent.parent.name for f in files] == ["rule-amendments"]
    assert common.read_doc(files[0])[0]["topic_tags"] == ["child-support", "parenting-plan", "rule-amendment", "time-sharing"]
    assert validate.validate(tmp_path) == []


def test_stuck_search_skips_only_that_pass(tmp_path, monkeypatch):
    import fl_opinions
    calls = []

    class FakeFetcher:
        def __init__(self, **kw):
            self.count = 0

        def get(self, url, headers=None):
            self.count += 1
            calls.append(url)
            if len(calls) == 1:
                raise common.FetchError("Read timed out. (read timeout=60)")
            return type("R", (), {"json": lambda self: {"results": []}})()

    monkeypatch.setenv("COURTLISTENER_TOKEN", "x")
    monkeypatch.setattr(fl_opinions, "PoliteFetcher", FakeFetcher)
    monkeypatch.setattr(fl_opinions, "STATE_PATH", tmp_path / "_state.json")
    result = fl_opinions.run(45)
    assert result["counts"]["errors"] == 1
    assert len(calls) > 1  # later searches still ran
    assert "search family/fla/new" in result["errors"][0]


def test_guard_error_rate_threshold():
    import guard
    summary = {"counts": {"requests": 4, "errors": 1}}
    strict = guard.check("states/does-not-exist", summary, False)
    assert strict["ok"]  # missing collection short-circuits
    path = "states/fl/opinions"
    assert not guard.check(path, summary, False)["ok"]
    assert guard.check(path, summary, False, max_error_rate=0.25)["ok"]


def test_family_search_keeps_only_family_cases(tmp_path):
    import fl_opinions
    (tmp_path / "states").mkdir()
    skip = set()

    def save(cid, case, text):
        return fl_opinions.save_opinion(_opinion_result(cid, case), text, "fla", False, root=tmp_path, skip=skip)

    # one passing mention, or a Bar / criminal case, is not a family case
    assert save(1, "In Re: Certification of Need for Additional Judges",
                "Child support enforcement hearing officers. Relocation of the courthouse.") == "skipped"
    assert save(2, "City of Tallahassee v. Police Benevolent Association",
                "Victims certified for protective or relocation services.") == "skipped"
    assert save(3, "The Florida Bar v. Jane Lawyer", "False statements in an alimony case. Alimony.") == "skipped"
    assert save(4, "John Doe v. State of Florida", "Paternity of the child. Child support.") == "skipped"
    assert skip == {1, 2, 3, 4}
    skip.clear()
    # a family-law statute citation alone does not make a family case
    assert save(7, "Mintz Truppman, P.A. v. Cozen O'Connor",
                "A claim for alimony was not cognizable under section 88.031.") == "skipped"
    assert save(8, "Floridians Against Increased Rates, Inc. v. Clark",
                "Compare section 61.30 (child support findings) and section 61.08 (alimony findings).") == "skipped"
    # core family terms 3 times, or once with a family-court signal
    assert save(5, "Ostrovskiy v. Iunakova", "L.T. Case No. 062024DR019659AXXXCE. "
                "After deducting alimony and child support payments.") == "added"
    assert save(6, "Smith v. Smith", "The former wife appeals the parenting plan.") == "added"
    assert save(9, "Doe v. Doe", "Alimony, child support and equitable distribution.") == "added"
    names = sorted(p.name.split("-")[0] for p in (tmp_path / "states/fl/opinions").rglob("*.md"))
    assert names == ["5", "6", "9"]
    assert skip == {7, 8}


def test_corrected_opinion_replaces_the_original(tmp_path):
    import fl_opinions
    import validate
    (tmp_path / "states").mkdir()
    text = " ".join(f"Rule 12.{i} is amended to read as shown in the appendix." for i in range(60))
    original = dict(_opinion_result(100, "In re: Amendments to Florida Family Law Rules"),
                    dateFiled="2024-02-22", docketNumber="SC2024-0072")
    corrected = dict(original, cluster_id=101, dateFiled="2024-03-15", docketNumber="SC2024-0072 CORRECTED (2)")
    skip, removed = set(), []
    assert fl_opinions.save_opinion(original, text, "fla", True, root=tmp_path, skip=skip) == "added"
    assert fl_opinions.save_opinion(corrected, "CORRECTED OPINION " + text, "fla", True, root=tmp_path,
                                    skip=skip, removed=removed) == "added"
    assert [p.name.split("-")[0] for p in removed] == ["100"] and skip == {100}
    # the original turning up again is not saved next to the correction
    assert fl_opinions.save_opinion(original, text, "fla", True, root=tmp_path, skip=skip) == "skipped"
    # a different opinion in the same case (e.g. after comments) is kept
    later = dict(original, cluster_id=102, dateFiled="2024-09-01")
    assert fl_opinions.save_opinion(later, "On consideration of the comments, we adopt the final forms. "
                                    "Time-sharing and parenting plan forms.", "fla", True, root=tmp_path) == "added"
    names = sorted(p.name.split("-")[0] for p in (tmp_path / "states/fl/opinions").rglob("*.md"))
    assert names == ["101", "102"]
    assert validate.validate(tmp_path) == []


RULING = " ".join(f"We amend rule 12.{i} so that the word number {chr(97 + i % 26)}{chr(97 + i // 26)}x is added."
                  for i in range(40))


def _twins(**full_extra):
    """The court's full release and the shorter law-reporter copy of the same decision."""
    full = dict(_opinion_result(200, "In Re: Amendments to Rule 12"), **full_extra)
    copy = dict(_opinion_result(201, "In re Amendments to Rule 12"), citation=["426 So. 3d 457"])
    appendix = " ".join(f"Subdivision {chr(97 + i % 26)}{chr(97 + i // 26)}q of the rule reads as follows." for i in range(400))
    return (full, f"Supreme Court of Florida PER CURIAM. {RULING} It is so ordered. APPENDIX {appendix}",
            copy, f"PER CURIAM.\n{RULING}\nIt is so ordered.\nAPPENDIX\n*458\n\n*459")


def _saved(root):
    return {p.name.split("-")[0]: common.read_doc(p) for p in (root / "states/fl/opinions").rglob("*.md")}


def test_reporter_copy_is_not_saved_next_to_the_full_opinion(tmp_path):
    import fl_opinions
    import validate
    full, full_text, copy, copy_text = _twins()
    for name, order in {"full-first": [(full, full_text), (copy, copy_text)],
                        "copy-first": [(copy, copy_text), (full, full_text)]}.items():
        root, skip = tmp_path / name, set()
        (root / "states").mkdir(parents=True)
        for res, text in order:
            fl_opinions.save_opinion(res, text, "fla", True, root=root, skip=skip)
        saved = _saved(root)
        assert list(saved) == ["200"] and skip == {201}, name
        assert saved["200"][0]["citation"] == "426 So. 3d 457", name  # the published citation is kept
        assert "Subdivision" in saved["200"][1], name
        assert validate.validate(root) == [], name


def test_corrected_release_replaces_the_reporter_copy_but_a_revised_opinion_does_not(tmp_path):
    import fl_opinions
    full, full_text, copy, copy_text = _twins(dateFiled="2026-06-01")
    for name, heading, expected in (("corrected", "CORRECTED OPINION", ["200"]),
                                    ("revised", "REVISED OPINION", ["200", "201"])):
        root = tmp_path / name
        (root / "states").mkdir(parents=True)
        fl_opinions.save_opinion(copy, copy_text, "fla", True, root=root)
        fl_opinions.save_opinion(full, f"{heading} {full_text}", "fla", True, root=root)
        assert sorted(_saved(root)) == expected, name


def test_dissent_alone_is_never_saved_as_the_opinion(tmp_path):
    import fl_opinions
    (tmp_path / "states").mkdir()
    skip = set()
    res = _opinion_result(300, "In re Amendments to Rules Regulating the Florida Bar")
    for text in ("LABARGA, J., dissenting.\n\nI cannot agree.", "MU\u00d1IZ, C.J., concurring in part and dissenting in part. I",
                 "SASSO, J., specially concurring.\nI write", "BLACK, Judge, dissenting.\nI",
                 "Supreme Court of Florida\nNo. SC2025-1\n\nLAWSON, A.C.J., dissenting.\nI", "*461\nLABARGA, J., dissenting.\nI"):
        assert fl_opinions.save_opinion(res, text, "fla", True, root=tmp_path, skip=skip) == "skipped"
    assert skip == set() and _saved(tmp_path) == {}  # tried again if the ruling is added later
    assert fl_opinions.decision_text([{"id": 1, "type": "dissent"}], None) == ""  # not even downloaded
    ruling = "LaROSE, Judge.\nThe former wife appeals. BLACK, J., dissenting."
    assert not fl_opinions.is_separate_opinion(ruling)


def test_most_complete_version_wins_and_a_revised_ruling_is_kept(tmp_path):
    import fl_opinions
    full, text, _, _ = _twins()
    short = text[:int(len(text) * 0.88)]  # still over 80% the same words
    later = dict(full, cluster_id=203, dateFiled="2026-09-01")
    for name, first, second, expected in (
            ("same-day-shorter", (full, text), (dict(full, cluster_id=203), short), ["200"]),
            ("same-day-longer", (full, short), (dict(full, cluster_id=203), text), ["203"]),
            ("corrected", (full, text), (later, "CORRECTED OPINION " + text), ["203"]),
            ("corrected-but-cut", (full, text), (later, "CORRECTED OPINION " + short), ["200"]),
            ("revised", (full, text), (later, "REVISED OPINION " + text), ["200", "203"])):
        for order in ((first, second), (second, first)):
            root = tmp_path / name / order[0][0]["dateFiled"] / str(order[0][0]["cluster_id"])
            (root / "states").mkdir(parents=True)
            for res, body in order:
                fl_opinions.save_opinion(res, body, "fla", True, root=root)
            assert sorted(_saved(root)) == expected, name


def test_failed_download_is_retried_by_the_next_run(tmp_path, monkeypatch):
    import fl_opinions
    hits = [{"cluster_id": 1, "dateFiled": "2026-12-05", "opinions": [{"id": 1, "type": "lead-opinion"}, {"id": 2, "type": "dissent"}]},
            {"cluster_id": 3, "dateFiled": "2026-12-09", "opinions": [{"id": 3, "type": "combined-opinion"}]}]
    saved = []

    class FakeFetcher:
        def __init__(self, **kw):
            self.count = 0

        def get(self, url, headers=None):
            self.count += 1
            if "/opinions/2/" in url:
                raise common.FetchError("Read timed out.")
            first = "/search/" in url and "filed_after" in url and "Amendments" not in url and "court=fla&" in url
            return type("R", (), {"json": lambda self: {"plain_text": "PER CURIAM."} if "/opinions/" in url
                                  else {"results": hits if first else []}})()

    monkeypatch.setenv("COURTLISTENER_TOKEN", "x")
    monkeypatch.setattr(fl_opinions, "PoliteFetcher", FakeFetcher)
    monkeypatch.setattr(fl_opinions, "STATE_PATH", tmp_path / "_state.json")
    monkeypatch.setattr(fl_opinions, "save_opinion", lambda res, *a, **k: saved.append(res["cluster_id"]) or "added")
    (tmp_path / "_state.json").write_text('{"family": {"fla": {"newest": "2026-12-01", "oldest": "2020-01-01"}}}')
    result = fl_opinions.run(45)
    assert saved == [3] and result["counts"]["errors"] == 1  # never saved with the dissent missing
    assert '"newest": "2026-12-01"' in (tmp_path / "_state.json").read_text()


def test_court_opinion_comes_before_the_dissent():
    import fl_opinions
    texts = {1: "LABARGA, J., dissenting.", 2: "PER CURIAM. We amend.", 3: "PER CURIAM. All of it.", 4: "Addendum."}
    calls = []

    def fetch(ref):
        calls.append(ref["id"])
        return {"plain_text": texts[ref["id"]]}

    split = [{"id": 1, "type": "dissent"}, {"id": 4, "type": "addendum"}, {"id": 2, "type": "lead-opinion"}]
    assert fl_opinions.decision_text(split, fetch) == "PER CURIAM. We amend.\n\nLABARGA, J., dissenting."
    assert calls == [2, 1]
    calls.clear()
    whole = split + [{"id": 3, "type": "combined-opinion"}]
    assert fl_opinions.decision_text(whole, fetch) == "PER CURIAM. All of it."
    # "on-the-merits" is a ruling too, so it leads and the dissent does not hide it
    merits = [{"id": 1, "type": "dissent"}, {"id": 2, "type": "on-the-merits"}]
    text = {1: "LABARGA, J., dissenting.", 2: "PER CURIAM. We affirm."}
    assert fl_opinions.decision_text(merits, lambda ref: {"plain_text": text[ref["id"]]}) == (
        "PER CURIAM. We affirm.\n\nLABARGA, J., dissenting.")
    assert calls == [3]  # no request spent on parts already in the combined text


def test_saved_opinions_are_not_downloaded_again(tmp_path, monkeypatch):
    import fl_opinions
    calls = []
    saved = tmp_path / "fla/2026/500-x.md"
    saved.parent.mkdir(parents=True)
    saved.write_text("saved")
    hits = [{"cluster_id": 500, "dateFiled": "2026-12-09", "opinions": [{"id": 9}]},
            {"cluster_id": 501, "dateFiled": "2026-12-10", "opinions": [{"id": 10}]}]

    class FakeFetcher:
        def __init__(self, **kw):
            self.count = 0

        def get(self, url, headers=None):
            self.count += 1
            calls.append(url)
            results = hits if "/search/" in url and "Amendments" not in url else []  # family searches only
            return type("R", (), {"json": lambda self: {"results": results}})()

    monkeypatch.setenv("COURTLISTENER_TOKEN", "x")
    monkeypatch.setattr(fl_opinions, "PoliteFetcher", FakeFetcher)
    monkeypatch.setattr(fl_opinions, "STATE_PATH", tmp_path / "_state.json")
    (tmp_path / "_state.json").write_text(
        '{"family": {"fla": {"newest": "2026-12-01", "oldest": "2020-01-01"}}, "skip_clusters": [501]}')
    result = fl_opinions.run(45)
    assert not [u for u in calls if "/opinions/" in u]  # 500 is saved, 501 was ruled out
    assert result["counts"]["unchanged"] >= 1 and result["counts"]["skipped"] >= 1
    assert "dateFiled+asc" in calls[0]  # newer-than-cursor search goes oldest first


def _tiny_pdf(text: str) -> bytes:
    """A one-page PDF with one line of text, built by hand (no extra packages)."""
    stream = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out, offsets = bytearray(b"%PDF-1.4\n"), []
    for i, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % i + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1)
    out += b"".join(b"%010d 00000 n \n" % o for o in offsets)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, xref)
    return bytes(out)


def test_pdf_text_extraction_still_works(tmp_path):
    import fl_rules
    pdf = tmp_path / "rules.pdf"
    pdf.write_bytes(_tiny_pdf("RULE 1.010. SCOPE"))
    assert any("RULE 1.010" in ln for ln in fl_rules.pdf_lines(pdf))


def test_user_agent_has_no_hardcoded_email(monkeypatch):
    import importlib
    assert "@" not in common.USER_AGENT
    monkeypatch.setenv("OPEN_LAW_CONTACT_EMAIL", "ops@example.org")
    try:
        assert "contact: ops@example.org" in importlib.reload(common).USER_AGENT
    finally:
        monkeypatch.delenv("OPEN_LAW_CONTACT_EMAIL")
        importlib.reload(common)
