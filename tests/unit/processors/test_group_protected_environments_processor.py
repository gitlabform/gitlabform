from unittest.mock import MagicMock

import pytest

from gitlabform.configuration import Configuration
from gitlabform.processors.group.group_protected_environments_processor import (
    GroupProtectedEnvironmentsProcessor,
)

MAINTAINER_ACCESS = [{"access_level": 40}]
DEVELOPER_ACCESS = [{"access_level": 30}]


class TestGroupProtectedEnvironmentsProcessor:
    def setup_method(self):
        self.processor = GroupProtectedEnvironmentsProcessor(MagicMock())
        self.gl = MagicMock()
        self.processor.gl = self.gl

    @staticmethod
    def _env(name: str = "production", deploy_access_levels: list = MAINTAINER_ACCESS, **extra) -> dict:
        return {"id": 1, "name": name, "deploy_access_levels": deploy_access_levels, **extra}

    def _group(self, *envs: dict) -> MagicMock:
        group = MagicMock()
        group.id = 123
        self.gl.get_group_by_path_cached.return_value = group
        self.gl.http_list.return_value = list(envs)
        return group

    def _process(self, protected_environments: dict) -> None:
        self.processor._process_configuration("test/group", {"group_protected_environments": protected_environments})

    # ------------------------------------------------------------------ add

    def test_creates_environment_when_missing(self):
        self._group()
        env_config = {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}

        self._process({"prod": env_config})

        self.gl.http_post.assert_called_once_with("/groups/123/protected_environments", post_data=env_config)
        self.gl.http_delete.assert_not_called()
        self.gl.http_put.assert_not_called()

    # --------------------------------------------------------------- update

    def test_updates_environment_when_access_levels_changed(self):
        existing = self._env("production", [{"id": 10, "access_level": 40}])
        self._group(existing)
        env_config = {"name": "production", "deploy_access_levels": DEVELOPER_ACCESS}

        self._process({"prod": env_config})

        self.gl.http_put.assert_called_once_with(
            "/groups/123/protected_environments/production",
            post_data={
                "deploy_access_levels": [
                    {"access_level": 30},
                    {"id": 10, "_destroy": True},
                ]
            },
        )
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_update_reuses_existing_entry_id_when_access_level_changes(self):
        existing = self._env("production", [{"id": 10, "user_id": 7, "access_level": 30, "group_id": None}])
        self._group(existing)
        env_config = {"name": "production", "deploy_access_levels": [{"user_id": 7, "access_level": 40}]}

        self._process({"prod": env_config})

        self.gl.http_put.assert_called_once_with(
            "/groups/123/protected_environments/production",
            post_data={"deploy_access_levels": [{"user_id": 7, "access_level": 40, "id": 10}]},
        )
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_update_removes_unmanaged_access_entries(self):
        existing = self._env(
            "production",
            [{"id": 10, "user_id": 1}, {"id": 11, "user_id": 2}],
        )
        self._group(existing)
        env_config = {
            "name": "production",
            "deploy_access_levels": [{"user_id": 1}, {"user_id": 3}],
        }

        self._process({"prod": env_config})

        self.gl.http_put.assert_called_once_with(
            "/groups/123/protected_environments/production",
            post_data={
                "deploy_access_levels": [
                    {"user_id": 3},
                    {"id": 11, "_destroy": True},
                ]
            },
        )
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_no_churn_when_configured_environment_matches_existing(self):
        existing = self._env("production", MAINTAINER_ACCESS)
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()
        self.gl.http_put.assert_not_called()

    def test_no_churn_when_gitlab_adds_extra_access_level_keys(self):
        # GitLab returns keys the config doesn't set (id, user_id, group_id) with None values
        existing = self._env(
            "production",
            [
                {
                    "id": 10,
                    "access_level": 40,
                    "access_level_description": "Maintainers",
                    "user_id": None,
                    "group_id": None,
                }
            ],
        )
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()
        self.gl.http_put.assert_not_called()

    def test_updates_when_configured_access_identity_is_null_in_gitlab(self):
        # GitLab returns null for unused identity keys; a configured user_id must not be
        # considered equal just because the existing entry has no configured keys in common.
        existing = self._env(
            "production",
            [{"id": 10, "access_level": 40, "user_id": None, "group_id": None}],
        )
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": [{"user_id": 123}]}})

        self.gl.http_put.assert_called_once_with(
            "/groups/123/protected_environments/production",
            post_data={
                "deploy_access_levels": [
                    {"user_id": 123},
                    {"id": 10, "_destroy": True},
                ]
            },
        )
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_updates_when_existing_user_entry_differs_from_configured_role_entry(self):
        existing = self._env(
            "production",
            [{"id": 10, "access_level": 40, "user_id": 123, "group_id": None}],
        )
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}})

        self.gl.http_put.assert_called_once()
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_no_churn_for_user_entry_with_gitlab_derived_access_level(self):
        existing = self._env(
            "production",
            [{"id": 10, "access_level": 40, "user_id": 123, "group_id": None}],
        )
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": [{"user_id": 123}]}})

        self.gl.http_put.assert_not_called()
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_no_churn_when_access_entries_are_in_a_different_order(self):
        existing = self._env(
            "production",
            [{"id": 10, "user_id": 1}, {"id": 11, "user_id": 2}],
        )
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": [{"user_id": 2}, {"user_id": 1}]}})

        self.gl.http_put.assert_not_called()
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_updates_when_only_approval_requirement_changes(self):
        existing = self._env(
            "production",
            [{"id": 10, "access_level": 40}],
            required_approval_count=0,
        )
        self._group(existing)
        env_config = {
            "name": "production",
            "deploy_access_levels": MAINTAINER_ACCESS,
            "required_approval_count": 1,
        }

        self._process({"prod": env_config})

        self.gl.http_put.assert_called_once_with(
            "/groups/123/protected_environments/production",
            post_data={"required_approval_count": 1},
        )
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_updates_approval_rules_when_changed(self):
        existing = self._env(
            "production",
            [{"id": 10, "access_level": 40}],
            approval_rules=[{"id": 20, "user_id": 5, "required_approvals": 1}],
        )
        self._group(existing)
        env_config = {
            "name": "production",
            "deploy_access_levels": MAINTAINER_ACCESS,
            "approval_rules": [{"user_id": 5, "required_approvals": 2}],
        }

        self._process({"prod": env_config})

        self.gl.http_put.assert_called_once_with(
            "/groups/123/protected_environments/production",
            post_data={"approval_rules": [{"user_id": 5, "required_approvals": 2, "id": 20}]},
        )
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_rejected_update_keeps_existing_protection(self):
        existing = self._env("production", [{"id": 10, "access_level": 40}])
        self._group(existing)
        self.gl.http_put.side_effect = RuntimeError("update rejected")

        with pytest.raises(RuntimeError, match="update rejected"):
            self._process({"prod": {"name": "production", "deploy_access_levels": DEVELOPER_ACCESS}})

        self.gl.http_put.assert_called_once()
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()
        assert existing["deploy_access_levels"] == [{"id": 10, "access_level": 40}]

    def test_updates_when_gitlab_returns_null_access_level_list(self):
        existing = self._env("production", None)
        self._group(existing)
        env_config = {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}

        self._process({"prod": env_config})

        self.gl.http_put.assert_called_once_with(
            "/groups/123/protected_environments/production",
            post_data={"deploy_access_levels": MAINTAINER_ACCESS},
        )
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_identity_less_entries_are_not_matched(self):
        existing = self._env("production", [{}])
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}})

        self.gl.http_put.assert_called_once()
        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_delete_false_is_ignored_and_not_sent_to_the_api(self):
        # "delete" is a gitlabform control key: an explicit "delete: false" must not
        # trigger an update on every run, nor end up in the API payload
        existing = self._env("production", MAINTAINER_ACCESS)
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS, "delete": False}})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()
        self.gl.http_put.assert_not_called()

    # --------------------------------------------------------------- delete

    def test_delete_true_removes_matching_environment(self):
        existing = self._env("production")
        self._group(existing)

        self._process({"prod": {"name": "production", "delete": True}})

        self.gl.http_delete.assert_called_once_with("/groups/123/protected_environments/production")
        self.gl.http_post.assert_not_called()

    def test_delete_true_on_non_existent_is_logged_and_skipped(self, caplog):
        self._group()

        with caplog.at_level("INFO"):
            self._process({"prod": {"name": "production", "delete": True}})

        matching = [r for r in caplog.records if "Not deleting prod of group_protected_environments" in r.message]
        assert len(matching) == 1
        self.gl.http_post.assert_not_called()
        self.gl.http_delete.assert_not_called()

    # -------------------------------------------------------------- enforce

    def test_enforce_deletes_unmanaged_environments(self):
        managed = self._env("production", MAINTAINER_ACCESS)
        stray = self._env("staging")
        self._group(managed, stray)

        self._process(
            {
                "enforce": True,
                "prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS},
            }
        )

        self.gl.http_delete.assert_called_once_with("/groups/123/protected_environments/staging")
        self.gl.http_post.assert_not_called()

    def test_without_enforce_unmanaged_environments_are_left_alone(self):
        stray = self._env("staging")
        self._group(stray)

        self._process({})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_enforce_is_not_removed_from_the_shared_configuration(self):
        # the configuration dict is reused when processing is retried, so a run must not mutate it
        stray = self._env("staging")
        self._group(stray)
        configuration = {"group_protected_environments": {"enforce": True}}

        self.processor._process_configuration("test/group", configuration)

        self.gl.http_delete.assert_called_once_with("/groups/123/protected_environments/staging")
        assert configuration["group_protected_environments"] == {"enforce": True}

    def test_enforce_skips_malformed_existing_entry_without_name(self):
        managed = self._env("production", MAINTAINER_ACCESS)
        malformed = {"name": None, "deploy_access_levels": MAINTAINER_ACCESS}
        self._group(managed, malformed)

        self._process(
            {
                "enforce": True,
                "prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS},
            }
        )

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_list_returning_none_does_not_crash(self):
        group = self._group()
        self.gl.http_list.return_value = None

        self._process({})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()
        self.gl.http_put.assert_not_called()

    def test_none_configured_environments_does_not_crash(self):
        self._group()

        self.processor._process_configuration("test/group", {"group_protected_environments": None})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()
        self.gl.http_put.assert_not_called()


def test_group_section_does_not_leak_into_project_protected_environments():
    configuration = Configuration(config_string="""
        projects_and_groups:
          group/*:
            group_protected_environments:
              production:
                deploy_access_levels:
                  - access_level: 40
        """)

    group_config = configuration.get_effective_config_for_group("group")
    project_config = configuration.get_effective_config_for_project("group/project")

    assert "group_protected_environments" in group_config
    assert "group_protected_environments" in project_config
    assert "protected_environments" not in project_config
    assert GroupProtectedEnvironmentsProcessor(MagicMock()).configuration_name == "group_protected_environments"
