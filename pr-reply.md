## CI/build failure follow-up for PR #1555

### Investigation results

The check "Pipeline / Build / Smoke test - (macOS, Python 3.14)" was reported as cancelled. Local checks on this branch:

1. **Unit tests pass**: `uv run --no-sync pytest tests/unit/processors/test_group_protected_environments_processor.py -v` gave 11 passed; `uv run --no-sync pytest -q --tb=short` gave 449 passed. Pytest is configured with `testpaths = ["tests/unit"]`, so these are the unit tests only (acceptance tests are not included).
2. **Package builds successfully** with `uv build`.
3. **Black and mypy pass**; Bandit reports 0 issues on the newly added processor file (`bandit -r gitlabform/processors/group/group_protected_environments_processor.py`). A repo-wide Bandit scan is not clean due to existing findings across the repository. Ruff reports 15 new findings in the newly added processor file (see the PR description; they are not pre-existing).
4. **Local smoke test `uv run --no-sync gitlabform -V` exits with code 0.** It logs `Checking latest version failed: HTTP Error 404: Not Found` during the optional PyPI version lookup, but `_show_version` catches lookup exceptions and returns normally (`gitlabform/__init__.py`), so the lookup error does not fail the command by itself.
5. **The `acec245` follow-up commit is already applied**, fixing:
   - String concatenation in info messages (merged two lines into one with implicit concatenation)
   - `existing_name is not None` check to prevent crashes when existing environments have no name
   - Added `test_enforce_skips_malformed_existing_entry_without_name` test

### Root cause

Local verification does not establish why the macOS smoke-test job was cancelled. In particular, the handled PyPI lookup error cannot be claimed as the cause without the CI job logs: local `gitlabform -V` exits with code 0 even when that lookup returns HTTP 404, and the check was reported as cancelled rather than as a failed smoke-test command. The macOS job logs are needed to determine the actual cause. If the cancellation came from a newer workflow run superseding the older one, re-running the job should confirm it.

### Status

The code on branch `goodwill/issue-1268-support-group-level-protected-enviro` passes all 449 unit tests locally. The `acec245` commit addressed the earlier code follow-up issues, and this follow-up corrects the PR description and reply to avoid labeling new Ruff findings as pre-existing and to avoid asserting an unverified cause for the macOS CI cancellation. Please share the cancelled job's logs or re-run it if CI still fails.
