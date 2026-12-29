from review.decide import Facts, decide, diff_lines, find_secrets, validate

HEAD = "a" * 40
DIFF = """diff --git a/src/app.py b/src/app.py
--- a/src/app.py
+++ b/src/app.py
@@ -1,3 +1,4 @@
 import os
-x = 1
+x = 2
+y = 3
 print(x)
"""


def facts(**kw):
    base = dict(head_sha=HEAD, base="main", default_branch="main", guarded=[], lines_changed=3,
                files_changed=1, diff_available=True, skipped=[], long_lines=False)
    return Facts(**{**base, **kw})


def verdict(v="approve", findings=None, complete=True, summary="Looks correct."):
    return {"verdict": v, "summary": summary, "complete": complete, "findings": findings or []}


def finding(severity="suggestion", line=2, path="src/app.py", body="Consider a constant."):
    return {"path": path, "line": line, "severity": severity, "body": body}


def run(v=None, f=None, mode="approve", ok=True, head=HEAD, base="main", diff=DIFF, repo="homelab"):
    return decide(verdict() if v is None else v, f or facts(), mode, ok, head, base, diff, repo)


def test_approves_a_clean_pr_against_the_default_branch():
    assert run().event == "APPROVE"
    assert run(f=facts(base="trunk", default_branch="trunk"), base="trunk").event == "APPROVE"


def test_never_approves_a_pr_reviewed_against_another_branch():
    r = run(f=facts(base="feature"), base="feature")
    assert r.event == "COMMENT" and "targets `feature`, not `main`" in r.body


def test_never_approves_when_the_base_changed_during_the_review():
    # Retargeted to main after prep fetched the diff against feature; the head is the same.
    r = run(f=facts(base="feature"), base="main")
    assert r.event == "COMMENT" and "from `feature` to `main` during the review" in r.body
    assert run(base="feature").event == "COMMENT"


def test_blocking_findings_still_block_when_the_base_changed():
    r = run(verdict("request_changes", [finding("blocking")]), facts(base="feature"), base="main")
    assert r.event == "REQUEST_CHANGES"


def test_diff_lines_maps_new_side_lines():
    assert diff_lines(DIFF) == {"src/app.py": {1, 2, 3, 4}}


def test_diff_lines_empty():
    assert diff_lines("") == {}


def test_validate_accepts_good_and_rejects_bad():
    assert validate(verdict()) == []
    assert validate({"verdict": "lgtm"}) != []


def test_find_secrets():
    assert find_secrets("token ghp_" + "A" * 36) != []
    assert find_secrets("-----BEGIN RSA PRIVATE KEY-----") != []
    assert find_secrets("sk-ant-oat01-" + "x" * 20) != []
    assert find_secrets("no secrets here") == []


def test_find_secrets_wider():
    samples = [
        "-----BEGIN OPENSSH PRIVATE KEY-----",
        "-----BEGIN CERTIFICATE-----",
        "aws_secret_access_key = " + "A" * 40,
        "xoxb-" + "1" * 20,
        "AIza" + "B" * 35,
        "eyJ" + "a" * 12 + ".eyJ" + "b" * 12,
        "sk-" + "c" * 24,
        "password: hunter2hunter2",
    ]
    for sample in samples:
        assert find_secrets(sample) != [], sample
    assert find_secrets("the summary mentions tokens and passwords") == []


def test_secret_in_finding_path_withheld():
    r = run(verdict("comment", [finding(path="ghp_" + "C" * 36 + ".py", line=1)]))
    assert r.event == "COMMENT" and "withheld" in r.body and r.comments == []


def test_non_approve_verdict_without_blocking_comments():
    r = run(verdict("comment"))
    assert r.event == "COMMENT" and "Claude's verdict is `comment`" in r.body


def test_unknown_mode_never_approves():
    assert run(mode="yolo").event == "COMMENT"


def test_approves_clean_small_review():
    r = run()
    assert r.event == "APPROVE"
    assert "Looks correct." in r.body


def test_blocking_finding_requests_changes_with_inline_comment():
    r = run(verdict("request_changes", [finding("blocking")]))
    assert r.event == "REQUEST_CHANGES"
    assert r.comments == [{"path": "src/app.py", "line": 2, "side": "RIGHT", "body": "**blocking**: Consider a constant."}]


def test_guarded_path_blocks_approval_and_says_why():
    r = run(f=facts(guarded=[".github/workflows/x.yml"]))
    assert r.event == "COMMENT"
    assert "`.github/workflows/x.yml`" in r.body and "needs the owner" in r.body


def test_size_cap_blocks_approval():
    assert run(f=facts(lines_changed=1001)).event == "COMMENT"
    assert run(f=facts(files_changed=16)).event == "COMMENT"
    assert run(f=facts(lines_changed=1000, files_changed=15)).event == "APPROVE"


def test_ledgar_allows_more_files_but_not_more_lines():
    assert run(f=facts(lines_changed=1000, files_changed=40), repo="ledgar").event == "APPROVE"
    r = run(f=facts(files_changed=41), repo="ledgar")
    assert r.event == "COMMENT" and "limit 1000 lines, 40 files" in r.body
    assert run(f=facts(lines_changed=1001), repo="ledgar").event == "COMMENT"
    assert run(f=facts(files_changed=20, guarded=["Dockerfile"]), repo="ledgar").event == "COMMENT"
    assert run(f=facts(files_changed=16), repo="planner").event == "COMMENT"


def test_unavailable_diff_blocks_approval():
    r = run(f=facts(diff_available=False), diff="")
    assert r.event == "COMMENT" and "diff couldn't be fetched" in r.body


def test_incomplete_or_failed_review_never_approves():
    assert run(verdict(complete=False)).event == "COMMENT"
    r = run(ok=False)
    assert r.event == "COMMENT" and "didn't finish" in r.body
    r = decide(None, facts(), "approve", True, HEAD, "main", DIFF, "homelab")
    assert r.event == "COMMENT" and "didn't finish" in r.body


def test_invalid_output_comments_only():
    r = run({"verdict": "approve"})
    assert r.event == "COMMENT" and "invalid" in r.body


def test_secret_in_summary_withholds_review():
    r = run(verdict(summary="env: ghp_" + "B" * 36))
    assert r.event == "COMMENT" and "withheld" in r.body
    assert "ghp_" not in r.body and r.comments == []


def test_secret_in_a_finding_withholds_review():
    r = run(verdict("comment", [finding(body="key -----BEGIN OPENSSH PRIVATE KEY-----")]))
    assert r.event == "COMMENT" and "withheld" in r.body and r.comments == []


def test_comment_mode_never_approves_or_requests_changes():
    assert run(mode="comment").event == "COMMENT"
    assert run(verdict("request_changes", [finding("blocking")]), mode="comment").event == "COMMENT"


def test_off_mode_and_moved_head_post_nothing():
    assert run(mode="off") is None
    assert run(head="b" * 40) is None


def test_findings_outside_diff_go_to_body():
    r = run(verdict("comment", [finding(line=99), finding(path="gone.py", line=1)]))
    assert r.comments == []
    assert "`src/app.py:99`" in r.body and "`gone.py:1`" in r.body


def test_skipped_files_block_approval():
    r = run(f=facts(skipped=["img.png", "big.txt"]))
    assert r.event == "COMMENT"
    assert "2 file(s) not shown to Claude (binary, too large or unavailable): `img.png`, `big.txt`" in r.body


def test_long_lines_block_approval():
    r = run(f=facts(long_lines=True))
    assert r.event == "COMMENT"
    assert "a changed line is longer than 2000 characters" in r.body


def test_approval_puts_suggestions_in_the_body_not_in_threads():
    # protect-main requires every review thread resolved, so inline nits on an
    # approved PR would block the merge the approval is meant to allow (homelab#14).
    r = run(verdict("approve", [finding("nit", line=2, body="Name the constant.")]))
    assert r.event == "APPROVE"
    assert r.comments == []
    assert "### Suggestions" in r.body and "`src/app.py:2` **nit**: Name the constant." in r.body


def test_non_approving_reviews_keep_inline_comments():
    r = run(verdict("comment", [finding("suggestion", line=2)]))
    assert r.event == "COMMENT" and len(r.comments) == 1
