"""Fetch Florida family-law appellate opinions from the CourtListener API (v4).

Requires a free CourtListener API token in COURTLISTENER_TOKEN. Without one the
script records "skipped: token missing" and exits 0, so the weekly run still
finishes cleanly.

Free accounts are rate-limited (about 5 requests a minute, 50 an hour and 125 a
day), so requests are spaced 75 seconds apart and each run uses a fixed request
budget (default 45, under the hourly limit): newly filed opinions first, then a slice of the
backlog, going back in time. Progress is kept in states/fl/opinions/_state.json.

Only real family cases are kept from the family search (see is_family_case), a
corrected re-release of an opinion replaces the earlier version instead of being
saved next to it, and opinions already saved are not downloaded again.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlencode

from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import ROOT, FetchError, PoliteFetcher, read_doc, redact_emails, today, write_if_changed  # noqa: E402

API = "https://www.courtlistener.com/api/rest/v4"
COURTS = {"fla": "Supreme Court of Florida", "fladistctapp": "District Court of Appeal of Florida"}
QUERY = ('("dissolution of marriage" OR "parenting plan" OR "time-sharing" OR "timesharing" '
         'OR "child support" OR "alimony" OR "equitable distribution" OR "parental relocation" '
         'OR "61.13001" '
         'OR "paternity" OR "chapter 61")')
TOPICS = {
    "dissolution": r"dissolution of marriage",
    "parenting-plan": r"parenting plan",
    "time-sharing": r"time-?sharing",
    "child-support": r"child support",
    "alimony": r"\balimony\b",
    "equitable-distribution": r"equitable distribution",
    "relocation": r"\brelocat",
    "paternity": r"\bpaternity\b",
    "domestic-violence": r"domestic violence|injunction for protection",
}
# The family search also matches court-administration, public-records, Bar discipline
# and criminal opinions that mention "relocation" or "child support" in passing.
# A family-search hit is kept only if it passes is_family_case.
CORE_TOPICS = ("dissolution", "parenting-plan", "time-sharing", "child-support", "alimony",
               "equitable-distribution", "paternity")
# Family-court signals: a domestic-relations ("DR") lower-court case number, or the
# parties called former husband / former wife. Statute citations are not a signal:
# fee-dispute and utility-rate opinions cite chapter 61 or 88 by analogy.
FAMILY_COURT = re.compile(r"\d{2}[- ]?DR[- ]?\d|\bformer (husband|wife)\b", re.I)
NOT_FAMILY_CASE = re.compile(
    r"^(the\s+)?florida\s+bar\s+v\.|^in\s+re:?\s+certification\s+of\s+need"
    r"|\bv\.\s+state(\s+of\s+florida)?\b|^state(\s+of\s+florida)?\s+v\.", re.I)
SAME_OPINION = 0.8  # word-overlap share at which two same-docket texts are one opinion
RULE_QUERY = '(caseName:("In re: Amendments" OR "In re Amendments") AND (rule OR rules))'
# Each profile: (state key, courts, query, extra topic tag, share of the run's request budget)
PROFILES = [
    ("family", list(COURTS), QUERY, None, 0.6),
    ("rule-amendments", ["fla"], RULE_QUERY, "rule-amendment", 0.4),
]
STATE_PATH = ROOT / "states/fl/opinions/_state.json"
RULE_CASE = re.compile(r"\bin re:?\s+amendments?\b", re.I)
RULE_FOLDER = "rule-amendments"


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:60] or "opinion"


def opinion_text(op: dict) -> str:
    if op.get("plain_text"):
        return op["plain_text"]
    for field in ("html_with_citations", "html", "html_lawbox", "html_columbia", "xml_harvard"):
        if op.get(field):
            return BeautifulSoup(op[field], "html.parser").get_text("\n")
    return ""


def tags_for(text: str) -> list[str]:
    low = text.lower()
    return [t for t, pat in TOPICS.items() if re.search(pat, low)]


def cited_statutes(text: str) -> list[str]:
    found = re.findall(r"(?:§+|[Ss]ection)\s*(\d{1,4}\.\d{2,6})", text)
    return sorted(set(found), key=lambda s: [int(p) for p in s.split(".")])[:100]


def is_family_case(case: str, text: str) -> bool:
    """True for a family-law case: not a Bar, criminal or judges-certification case, and
    either the core family terms appear at least 3 times, or at least once in an opinion
    with a family-court signal (see FAMILY_COURT)."""
    if NOT_FAMILY_CASE.search(case):
        return False
    low = text.lower()
    core = sum(len(re.findall(TOPICS[t], low)) for t in CORE_TOPICS)
    return core >= 3 or (core >= 1 and bool(FAMILY_COURT.search(text)))


def docket_key(docket: str | None) -> str:
    """'SC2024-0072 CORRECTED (2)' and 'SC2024-0072' are the same case."""
    return re.sub(r"\s*corrected\b.*$", "", docket or "", flags=re.I).strip().upper()


def _shingles(text: str) -> set[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return {" ".join(words[i:i + 5]) for i in range(max(len(words) - 4, 1))}


def same_opinion(a: str, b: str) -> bool:
    """True when two texts are versions of one opinion (e.g. original and corrected)."""
    sa, sb = _shingles(a), _shingles(b)
    return bool(sa | sb) and len(sa & sb) / len(sa | sb) >= SAME_OPINION


def search_url(court: str, filed_after: str | None, filed_before: str | None, query: str = QUERY) -> str:
    # Newer-than-cursor searches go oldest first, so a page cut short by the request
    # budget leaves the cursor before the opinions it did not reach.
    order = "dateFiled asc" if filed_after else "dateFiled desc"
    params = {"type": "o", "court": court, "q": query, "order_by": order,
              "stat_Published": "on"}
    if filed_after:
        params["filed_after"] = filed_after
    if filed_before:
        params["filed_before"] = filed_before
    return f"{API}/search/?{urlencode(params)}"


def save_opinion(res: dict, text: str, court: str, rule_profile: bool, root: Path = ROOT,
                 skip: set | None = None, removed: list | None = None) -> str:
    """Write one opinion to exactly one file and return 'added'/'changed'/'unchanged'/'skipped'.

    'skipped' means it was not saved: a family-search hit that is not a family case, or
    an older version of an opinion already saved. Its cluster id goes into `skip` so it
    is never downloaded again. A newer version (e.g. a corrected opinion, same docket and
    nearly the same text) replaces the older file; replaced files are added to `removed`.

    The family search and the rule-amendment search can both return the same Florida
    Supreme Court opinion (e.g. probate-rule amendments that mention relocation). Every
    "In re: Amendments" opinion lives in rule-amendments/, and if a file for the same
    CourtListener cluster already exists anywhere, that one file is reused, so an
    opinion is never saved twice (validate.py fails duplicate ids).
    """
    filed = res.get("dateFiled") or ""
    year = filed[:4] or "undated"
    cid = int(res["cluster_id"])
    case = res.get("caseName") or "Unknown"
    is_rule = rule_profile or bool(RULE_CASE.search(case))
    skip = set() if skip is None else skip
    removed = [] if removed is None else removed
    if not is_rule and not is_family_case(case, text):
        skip.add(cid)
        return "skipped"
    # Service lists in opinions name private lawyers; keep only government emails.
    body = redact_emails(f"# {case}\n\n{text}")
    tags = set(tags_for(text)) | ({"rule-amendment"} if is_rule else set())
    path = root / f"states/fl/opinions/{RULE_FOLDER if is_rule else court}/{year}/{cid}-{slug(case)}.md"
    for other in sorted((root / "states/fl/opinions").glob(f"*/*/{cid}-*.md")):
        if other == path:
            continue
        old = read_doc(other)
        old_tags = set((old[0] if old else {}).get("topic_tags") or [])
        if is_rule and other.parent.parent.name != RULE_FOLDER:
            other.unlink()  # the rule-amendments copy replaces a court-folder copy
            tags |= old_tags
        else:
            path = other  # keep the file that already exists
            tags |= old_tags
    docket = res.get("docketNumber") or ""
    versions = []  # other saved versions of this opinion: (date_filed, cluster id, path)
    for other in sorted((root / "states/fl/opinions").glob("*/*/*.md")) if docket_key(docket) else []:
        old = read_doc(other)
        if (other != path and old and old[0].get("cl_cluster_id") != cid
                and docket_key(old[0].get("docket")) == docket_key(docket) and same_opinion(old[1], body)):
            versions.append((str(old[0].get("date_filed") or ""), int(old[0]["cl_cluster_id"]), other))
    if versions and max(versions)[:2] > (filed, cid):
        skip.add(cid)  # a newer version is already saved
        if path.exists():
            path.unlink()
            removed.append(path)
        return "skipped"
    for _, old_cid, other in versions:
        other.unlink()  # this opinion supersedes the older version
        skip.add(old_cid)
        removed.append(other)
    meta = {
        "id": f"fl/opinions/{cid}",
        "jurisdiction": "fl",
        "type": "opinion",
        "citation": "; ".join(res.get("citation") or []) or f"{case} ({filed})",
        "heading": case,
        "court_id": court,
        "court_name": res.get("court") or COURTS[court],
        "case_name": case,
        "docket": docket,
        "date_filed": filed,
        "cl_cluster_id": cid,
        "precedential_status": res.get("status") or "",
        "topic_tags": sorted(tags),
        "cites_statutes": cited_statutes(text),
        "source_url": "https://www.courtlistener.com" + res.get("absolute_url", f"/opinion/{cid}/"),
        "source_name": "CourtListener (Free Law Project)",
        "official": False,
        "retrieved_at": today(),
        "content_sha256": "",
        "status": "active",
    }
    return write_if_changed(path, meta, body)


def run(budget: int) -> dict:
    token = os.environ.get("COURTLISTENER_TOKEN", "").strip()
    if not token:
        return {"collection": "fl-opinions", "skipped": "token missing (add COURTLISTENER_TOKEN secret)",
                "counts": {"requests": 0, "errors": 0}}
    state = json.loads(STATE_PATH.read_text()) if STATE_PATH.exists() else {}
    fetcher = PoliteFetcher(delay=75.0, retries=4, timeout=120)
    headers = {"Authorization": f"Token {token}"}
    counts = {"added": 0, "changed": 0, "unchanged": 0, "removed": 0, "skipped": 0, "errors": 0, "requests": 0}
    errors: list[str] = []
    skip = set(state.get("skip_clusters", []))
    removed: list = []
    opinions_dir = STATE_PATH.parent

    def get_json(url: str):
        if fetcher.count >= budget:
            raise StopIteration
        return fetcher.get(url, headers=headers).json()

    try:
        for pname, courts, query, extra_tag, share in PROFILES:
            pstate = state.setdefault(pname, {})
            limit = fetcher.count + max(int(budget * share), 1)
            for court in courts:
                cstate = pstate.setdefault(court, {})
                passes = [("new", cstate.get("newest"), None), ("backlog", None, cstate.get("oldest"))]
                for kind, after, before in passes:
                    if kind == "backlog" and cstate.get("backlog_done"):
                        continue
                    if fetcher.count >= limit:
                        break
                    try:
                        page = get_json(search_url(court, after, before, query))
                    except FetchError as exc:
                        # One stuck search (CourtListener sometimes times out) skips only
                        # this pass; its cursor is unchanged, so next week picks it up.
                        counts["errors"] += 1
                        errors.append(f"search {pname}/{court}/{kind}: {exc}")
                        continue
                    results = page.get("results", [])
                    if kind == "backlog" and not results:
                        cstate["backlog_done"] = True
                    for res in results:
                        if fetcher.count >= limit:
                            break
                        cid = int(res["cluster_id"])
                        saved = list(opinions_dir.glob(f"*/*/{cid}-*.md"))
                        # A rule-amendment hit filed under a court folder is fetched again
                        # so save_opinion can move it into rule-amendments/.
                        misplaced = bool(extra_tag) and saved and all(
                            p.parent.parent.name != RULE_FOLDER for p in saved)
                        refs = res.get("opinions", [])
                        if cid in skip or (saved and not misplaced):
                            counts["unchanged" if saved else "skipped"] += 1
                            refs = []  # already saved or ruled out: no download
                        for op_ref in refs:
                            try:
                                op = get_json(f"{API}/opinions/{op_ref['id']}/")
                            except FetchError as exc:
                                counts["errors"] += 1
                                errors.append(f"opinion {op_ref.get('id')}: {exc}")
                                continue
                            text = opinion_text(op).strip()
                            if not text:
                                continue
                            counts[save_opinion(res, text, court, bool(extra_tag),
                                                skip=skip, removed=removed)] += 1
                            break  # lead opinion only
                        filed = res.get("dateFiled")
                        if filed:
                            if not cstate.get("newest") or filed > cstate["newest"]:
                                cstate["newest"] = filed
                            if not cstate.get("oldest") or filed < cstate["oldest"]:
                                cstate["oldest"] = filed
    except StopIteration:
        pass
    except FetchError as exc:
        counts["errors"] += 1
        errors.append(str(exc))
    counts["requests"] = fetcher.count
    counts["removed"] = len(removed)
    state["skip_clusters"] = sorted(skip)
    state["last_run"] = date.today().isoformat()
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, indent=2) + "\n")
    return {"collection": "fl-opinions", "counts": counts, "errors": errors[:50]}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=int, default=45, help="max API requests this run")
    ap.add_argument("--summary")
    args = ap.parse_args()
    result = run(args.budget)
    text = json.dumps(result, indent=2)
    print(text)
    if args.summary:
        Path(args.summary).write_text(text)


if __name__ == "__main__":
    main()
