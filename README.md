# ci-policy

The pull request security gate for `cartridge-gg`. An organisation ruleset
requires `.github/workflows/pr-security-review.yml` to pass on every default
branch. Where the branch has a merge queue, the gate runs when a pull request
enters the queue, once per entry; where it has none, it runs on the pull
request at each push. It runs from this repository, so a pull request cannot change it, and
it never checks out or runs the pull request's code.

## What it does

1. `review/gate.py classify` reads the pull request through the GitHub API and
   routes it:
   - **human** when added lines match a high-risk pattern (in workflow and
     action files: secrets, cloud identity or login, environments, privileged
     triggers, cloud CLIs, publish commands; anywhere: download-and-run,
     install scripts, private keys), when GitHub gives no diff for a changed
     file, when the diff is too large, or when the change is to this
     repository;
   - **model** otherwise.
2. **human**: passes only if a listed approver who is not the author has
   approved the current commit. Approve, then add the pull request to the
   queue again.
3. **model**: Codex reads the diff with `review/prompt.md` in a read-only
   sandbox and answers pass or block. Anything but an explicit pass blocks. A
   listed approver's approval overrides a block.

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
