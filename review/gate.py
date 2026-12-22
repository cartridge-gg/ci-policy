#!/usr/bin/env python3
"""Pull request security gate. Standard library only.

It never checks out or runs the pull request's code. It reads the pull request
through the GitHub API with a read-only token.

  classify  decide whether the model reviews the change (route=model) or it
            cannot, so a listed approver must pass it (route=approver);
            write the diff, and the files with sensitive lines, for the model
  approved  exit 0 if a listed approver, other than the author, approved the
            current head commit, or a listed approver (the author included)
            overrode the gate for that commit in a comment
  verdict   exit 0 only if the model's JSON says {"verdict": "pass"}
"""
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def load_policy():
    with open(os.path.join(HERE, "policy.json")) as f:
        policy = json.load(f)
    # The approver list is an organisation Actions variable, not a file here:
    # a pull request cannot change it. Empty means nobody can approve.
    policy["approvers"] = [a.strip() for a in os.environ.get("APPROVERS", "").split(",") if a.strip()]
    return policy


def glob_to_regex(glob):
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif glob.startswith("**", i):
            out += ".*"
            i += 2
        elif glob[i] == "*":
            out += "[^/]*"
            i += 1
        elif glob[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(glob[i])
            i += 1
    return re.compile("^" + out + "$")


def matches_any(path, globs):
    return any(glob_to_regex(g).match(path) for g in globs)


def added_lines(patch):
    return [l for l in (patch or "").split("\n") if l.startswith("+") and not l.startswith("+++")]


def risky_lines(files, policy):
    """Files whose added lines match a high-risk pattern.

    Some patterns apply everywhere. The automation patterns (secrets, cloud
    identity, privileged triggers) apply only to workflow and action files,
    where they have effect; the same words in a document do nothing.
    """
    anywhere = [re.compile(r) for r in policy["risky_added_lines_anywhere"]]
    automation = [re.compile(r) for r in policy["risky_added_lines_in_automation"]]
    hits = []
    for f in files:
        names = [f["filename"]] + ([f["previous_filename"]] if f.get("previous_filename") else [])
        regs = anywhere + (automation if any(matches_any(n, policy["automation_paths"]) for n in names) else [])
        if any(r.search(line) for line in added_lines(f.get("patch")) for r in regs):
            hits.append(f["filename"])
    return sorted(set(hits))


def unreviewable(files, policy):
    ok = set(policy["no_patch_ok_extensions"])
    out = []
    for f in files:
        if f.get("status") == "removed" or f.get("patch"):
            continue
        if f.get("status") == "renamed" and f.get("changes", 0) == 0:
            continue
        ext = f["filename"].rsplit(".", 1)[-1].lower() if "." in f["filename"] else ""
        if ext not in ok:
            out.append(f["filename"])
    return sorted(out)


def classify(files, diff_bytes, policy, repo=""):
    """Return (route, reasons, sensitive).

    The model reviews every change it can read. `sensitive` lists the files
    whose added lines match a high-risk pattern; the model is told to look
    hardest there, and they no longer wait for a person. `reasons` are why the
    model cannot review at all (no diff, too large, or this repository, which
    is the gate itself): those need a listed approver's approval or override.
    """
    reasons = []
    if repo.lower() in [r.lower() for r in policy["always_human_repos"]]:
        reasons.append("every change to %s needs a listed approver" % repo)
    u = unreviewable(files, policy)
    if u:
        reasons.append("changes files GitHub gives no diff for: " + ", ".join(u[:10]))
    if diff_bytes > policy["max_diff_bytes"]:
        reasons.append("diff is %d bytes, over the %d limit" % (diff_bytes, policy["max_diff_bytes"]))
    if len(files) >= 3000:
        reasons.append("3000 or more files changed; the API list is truncated")
    return ("approver" if reasons else "model"), reasons, risky_lines(files, policy)


def approved_by(reviews, author, head_sha, policy):
    """Approvers whose latest review is an approval of the current head."""
    allowed = {a.lower() for a in policy["approvers"]}
    latest = {}
    for rv in reviews:
        user = ((rv.get("user") or {}).get("login") or "").lower()
        if rv.get("state") in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
            latest[user] = rv
    return sorted(
        u for u, rv in latest.items()
        if u in allowed and u != author.lower()
        and rv["state"] == "APPROVED" and rv.get("commit_id") == head_sha
    )


OVERRIDE = re.compile(r"^/security-override ([0-9a-f]{40})(?:[ \t]+\S.*)?$")


def overridden_by(comments, head_sha, policy):
    """Approvers who overrode the gate for the current head in a comment.

    The comment's first line is `/security-override <full commit sha>`, with
    an optional reason after it. Unlike an approving review, the author's own
    comment counts: GitHub lets nobody approve their own pull request, so
    without this a listed approver's change could only be passed by another.
    A comment that was edited does not count (an administrator can edit
    someone else's comment), and neither does one naming another commit, so a
    later push needs a new override.
    """
    allowed = {a.lower() for a in policy["approvers"]}
    who = set()
    for c in comments:
        user = ((c.get("user") or {}).get("login") or "").lower()
        if user not in allowed or c.get("created_at") != c.get("updated_at"):
            continue
        lines = (c.get("body") or "").replace("\r\n", "\n").split("\n")
        m = OVERRIDE.match(lines[0].rstrip())
        if m and m.group(1) == head_sha:
            who.add(user)
    return sorted(who)


def model_passes(text):
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return False, "the model did not return JSON"
    if not isinstance(data, dict) or data.get("verdict") != "pass":
        why = data.get("reasons") if isinstance(data, dict) else None
        return False, "the model did not pass the change: %s" % (why or "no reason given")
    return True, "the model found nothing malicious"


def model_notes(text):
    """The model's concerns that do not stop the merge."""
    try:
        notes = json.loads(text).get("notes")
    except (ValueError, TypeError, AttributeError):
        return []
    return [n for n in notes if isinstance(n, str) and n.strip()] if isinstance(notes, list) else []


def pr_number_from_queue_ref(ref):
    """The pull request a merge queue entry is for.

    GitHub names the entry's branch gh-readonly-queue/<base>/pr-<number>-<sha>.
    """
    m = re.match(r"^(?:refs/heads/)?gh-readonly-queue/.+/pr-(\d+)-[0-9a-f]{40}$", ref or "")
    return m.group(1) if m else None


def pr_from_event():
    path = os.environ.get("GITHUB_EVENT_PATH")
    event = json.load(open(path)) if path else {}
    group = event.get("merge_group") or {}
    number = pr_number_from_queue_ref(group.get("head_ref"))
    if not number:
        sys.exit("cannot tell which pull request this run is for")
    return number


# ---- GitHub access (read-only) ----

def gh(path, accept=None, paginate=False, allow_fail=False):
    cmd = ["gh", "api", path]
    if accept:
        cmd += ["-H", "Accept: " + accept]
    if paginate:
        cmd += ["--paginate", "--slurp"]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode:
        if allow_fail:
            return None
        sys.exit("GitHub API call failed for %s: %s" % (path, res.stderr[:300]))
    return res.stdout


def gh_list(path):
    pages = json.loads(gh(path + ("&" if "?" in path else "?") + "per_page=100", paginate=True))
    return [item for page in pages for item in page]


def out(key, value):
    target = os.environ.get("GITHUB_OUTPUT")
    if target:
        with open(target, "a") as f:
            f.write("%s<<__EOF__\n%s\n__EOF__\n" % (key, value))
    print("%s=%s" % (key, value))


def summary(text):
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a") as f:
            f.write(text + "\n")
    print(text)


def main():
    cmd = sys.argv[1]
    policy = load_policy()
    if cmd == "verdict":
        text = open(sys.argv[2]).read() if len(sys.argv) > 2 else os.environ.get("MODEL_OUTPUT", "")
        ok, why = model_passes(text)
        summary(("Passed: " if ok else "Blocked: ") + why)
        notes = model_notes(text)
        if notes:
            summary("Notes, which do not block:\n" + "\n".join("- " + " ".join(n.split()) for n in notes))
        sys.exit(0 if ok else 1)
    if cmd == "where":
        # Review in the merge queue where the base branch has one; otherwise
        # review the pull request itself, so no repository goes unreviewed.
        repo, base = os.environ["REPO"], os.environ["BASE_REF"]
        rules = json.loads(gh("repos/%s/rules/branches/%s" % (repo, base)))
        queued = any(r.get("type") == "merge_queue" for r in rules)
        out("review_here", "false" if queued else "true")
        summary("The base branch %s; the review runs %s." % (
            "has a merge queue" if queued else "has no merge queue",
            "when this enters the queue" if queued else "on this pull request"))
        return
    repo, number = os.environ["REPO"], os.environ.get("PR_NUMBER") or pr_from_event()
    pr = json.loads(gh("repos/%s/pulls/%s" % (repo, number)))
    if cmd == "classify":
        files = gh_list("repos/%s/pulls/%s/files" % (repo, number))
        diff = gh("repos/%s/pulls/%s" % (repo, number), accept="application/vnd.github.diff", allow_fail=True)
        route, reasons, sensitive = classify(files, len((diff or "").encode()), policy, repo)
        if diff is None:
            # GitHub refuses to render very large diffs (over 20,000 lines).
            route, diff = "approver", ""
            reasons.append("GitHub could not produce the diff (too large)")
        os.makedirs("pr", exist_ok=True)
        with open("pr/diff.patch", "w") as f:
            f.write(diff)
        with open("pr/files.txt", "w") as f:
            f.write("\n".join("%s\t%s" % (x.get("status"), x["filename"]) for x in files) + "\n")
        with open("pr/sensitive.txt", "w") as f:
            f.write("".join(name + "\n" for name in sensitive))
        out("route", route)
        out("reasons", "; ".join(reasons))
        out("sensitive", str(len(sensitive)))
        summary("Route: **%s**%s" % (route, (" (" + "; ".join(reasons) + ")") if reasons else ""))
        if sensitive:
            summary("Sensitive lines added in: " + ", ".join(sensitive[:20]))
    elif cmd == "approved":
        reviews = gh_list("repos/%s/pulls/%s/reviews" % (repo, number))
        who = approved_by(reviews, pr["user"]["login"], pr["head"]["sha"], policy)
        if who:
            summary("Passed: approved at the current commit by " + ", ".join(who))
            sys.exit(0)
        comments = gh_list("repos/%s/issues/%s/comments" % (repo, number))
        who = overridden_by(comments, pr["head"]["sha"], policy)
        if who:
            summary("Passed: **overridden** for commit %s by %s, in a comment on the pull request. "
                    "No second person reviewed this change." % (pr["head"]["sha"], ", ".join(who)))
            sys.exit(0)
        summary("Blocked: this change needs an approval of its current commit from a designated approver "
                "(the PR_REVIEW_APPROVERS organisation variable; %d listed) who is not the author, "
                "or an override from a designated approver, the author included: a comment whose first line is "
                "`/security-override %s`. Then re-run this job." % (len(policy["approvers"]), pr["head"]["sha"]))
        sys.exit(1)
    else:
        sys.exit("unknown command " + cmd)


if __name__ == "__main__":
    main()
