# Pull Request: Support group-level protected environments (#1268 / PR #1555)

## Summary

This PR adds support for group-level protected environments in gitlabform. Previously, only project-level protected environments were supported. This PR introduces a new processor `GroupProtectedEnvironmentsProcessor` that manages protected environments at the group level using GitLab's Group Protected Environments API.

The implementation includes:
- A new processor class `GroupProtectedEnvironmentsProcessor` in `gitlabform/processors/group/group_protected_environments_processor.py`
- Integration into the group processors pipeline in `gitlabform/processors/group/__init__.py`
- Documentation updates in `docs/reference/protected_environments.md`
- Pytest discovery configuration in `pyproject.toml` (`testpaths = ["tests/unit"]`, so bare `pytest` runs the unit suite)
- Unit tests in `tests/unit/processors/test_group_protected_environments_processor.py`

## Rationale

Group-level protected environments are useful for managing environments across multiple projects within a group, as opposed to managing them individually per project. This feature resolves issue #1268 and aligns with GitLab's Group Protected Environments API ([docs](https://docs.gitlab.com/api/group_protected_environments/))

Key capabilities:
- Create, update, and delete protected environments at the group level
- `enforce` mode to remove unmanaged environments
- Support for `delete` control key to prevent unwanted updates
- Recursive diff analysis for `deploy_access_levels` (comparing positionally, ignoring GitLab-added keys)

## Testing

All unit tests pass. The acceptance tests require a GitLab instance (and licenses for premium/ultimate tiers) and were not run locally.

Targeted unit tests:
```
uv run --no-sync pytest tests/unit/processors/test_group_protected_environments_processor.py -v
```

**Results:** 11 passed in 1.86s

Full unit test suite (pytest discovery is configured with `testpaths = ["tests/unit"]`, so this runs the unit tests only, not `tests/acceptance/`):
```
uv run --no-sync pytest -q --tb=short
```

**Results:** 449 passed in 2.65s

Other checks:
- `uv run --no-sync ruff check gitlabform/processors/group/group_protected_environments_processor.py`: Found 15 **new** Ruff findings in this PR's newly added processor file (not pre-existing issues): 7 `UP006` and 2 `UP035` (built-in generic annotations instead of `typing.Dict`/`typing.List`) plus 6 `LOG015` (`info()` calls on the root logger). Ruff is not part of this repository's CI lint gate (which runs Black, mypy, and bandit), so these are reported here as new findings for reviewers to assess.
- `uv run --no-sync mypy .`: Success, no issues found in 183 source files
- `uv run --no-sync black --check .`: All 183 files would be left unchanged
- `uv run --no-sync bandit -r gitlabform/processors/group/group_protected_environments_processor.py`: 0 issues (63 lines scanned). Note: running Bandit on `.` without `-r` skips the directory, and a repo-wide `-r .` scan is not clean due to existing findings across the repository, so the targeted scan above is what was verified for this PR.
- `uv build`: Successfully built source distribution and wheel
- `uv run --no-sync gitlabform -V`: exits 0; logs `Checking latest version failed: HTTP Error 404: Not Found` during the optional PyPI version lookup (non-fatal)

The `test_enforce_skips_malformed_existing_entry_without_name` test specifically verifies that the `enforce` logic skips existing environments with `name: None` to prevent crashes.

## Limitations / AI disclosure

- Group-level protected environments require GitLab Premium or Ultimate tier
- The `enforce` mode deletes environments not defined in the configuration - use with caution
- No update endpoint support; environment recreation uses delete + create (consistent with project-level processor)
- AI assistance was used in implementing this feature; the `acec245` follow-up commit addressed code quality issues identified during CI review, and a later follow-up corrected the PR description and CI reply wording

## Issue Reference

This PR implements issue #1268 (support group-level protected environments) and is tracked as PR #1555.
