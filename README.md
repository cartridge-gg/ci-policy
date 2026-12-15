# ci-policy

The pull request security gate for `cartridge-gg`. An organisation ruleset
requires `.github/workflows/pr-security-review.yml` to pass on the default
branch of each covered repository. Where the branch has a merge queue, the gate runs when a pull request
enters the queue, once per entry; where it has none, it runs on the pull
request at each push. It runs from this repository, so a pull request cannot change it, and
it never checks out or runs the pull request's code.

The workflow loads the review files through the composite action on protected
`main`. GitHub Actions sharing must allow access from covered repositories.
The calling repository's token cannot check out a nonpublic policy repository.
The runner resolves the action separately from the workflow, so keep policy
changes compatible with the previous workflow while runs are in flight.

## What it does

1. `review/gate.py classify` reads the pull request through the GitHub API and
   routes it:
   - **model** for every change the model can read. Files whose added lines
     match a high-risk pattern (in workflow and action files: secrets, cloud
     identity or login, environments, privileged triggers, cloud CLIs, publish
     commands; anywhere: download-and-run, install scripts, private keys) are
     listed for the model as sensitive, and it is told that nobody else
     reviews them;
   - **approver** when the model cannot review: GitHub gives no diff for a
     changed file, the diff is over `max_diff_bytes` (2 MB), or the change is
     to this repository, which is the gate itself.
2. **model**: Codex reads the diff with `review/prompt.md` in a read-only
   sandbox and answers pass or block. Anything but an explicit pass blocks,
   including a run that fails to start. A listed approver can pass a blocked
   change (below).
3. **approver**: passes if a listed approver who is not the author has
   approved the current commit, or a listed approver has overridden the gate
   for it (below). Then run the check again (add the pull request to the
   queue again where there is one).

No change waits for a second person: a sensitive change is reviewed by the
model alone, and where the model cannot review or blocks, a listed approver
can pass their own change with an override.

### Override

GitHub lets nobody approve their own pull request, so a listed approver's own
change could otherwise only be passed by another approver. A listed approver,
the author included, can pass the gate for one commit with a comment on the
pull request whose first line is

    /security-override <full 40-character commit sha> [reason]

It counts only for the commit it names, so a later push needs a new one, and
an edited comment does not count. The run's summary says the change was
overridden, by whom, and that no second person reviewed it. An override is a
waiver, not a review: it is as trustworthy as the approver's account, and
anything that can act as that account can post one.

The rules are in `review/policy.json`. The approver list is the organisation
Actions variable `PR_REVIEW_APPROVERS` (comma-separated logins); if it is
empty, nobody can approve.

## Limits

The diff is written by the pull request's author and may try to talk the
model into passing. The deterministic rules run first for that reason, and
the model is told to treat such text as a reason to block. This raises the
bar; it is not a guarantee.

## Tests

    python3 tests/test_gate.py

A change to this repository always needs a human approval, whatever it touches.
