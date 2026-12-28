from unittest.mock import MagicMock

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
    def _env(name: str = "production", deploy_access_levels: list = MAINTAINER_ACCESS) -> dict:
        return {"name": name, "deploy_access_levels": deploy_access_levels}

    def _group(self, *envs: dict) -> MagicMock:
        group = MagicMock()
        group.id = 123
        self.gl.get_group_by_path_cached.return_value = group
        self.gl.http_list.return_value = list(envs)
        return group

    def _process(self, protected_environments: dict) -> None:
        self.processor._process_configuration("test/group", {"protected_environments": protected_environments})

    # ------------------------------------------------------------------ add

    def test_creates_environment_when_missing(self):
        group = self._group()
        env_config = {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}

        self._process({"prod": env_config})

        self.gl.http_post.assert_called_once_with("/groups/123/protected_environments", post_data=env_config)
        self.gl.http_delete.assert_not_called()

    # --------------------------------------------------------------- update

    def test_recreates_environment_when_access_levels_changed(self):
        existing = self._env("production", MAINTAINER_ACCESS)
        self._group(existing)
        env_config = {"name": "production", "deploy_access_levels": DEVELOPER_ACCESS}

        self._process({"prod": env_config})

        # no update endpoint support is assumed; recreate via delete + create
        self.gl.http_delete.assert_called_once_with("/groups/123/protected_environments/production")
        self.gl.http_post.assert_called_once_with("/groups/123/protected_environments", post_data=env_config)

    def test_no_churn_when_configured_environment_matches_existing(self):
        existing = self._env("production", MAINTAINER_ACCESS)
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_no_churn_when_gitlab_adds_extra_access_level_keys(self):
        # GitLab returns keys the config doesn't set (id, user_id, group_id) with None values
        existing = self._env("production", [{"access_level": 40, "user_id": None, "group_id": None}])
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS}})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

    def test_delete_false_is_ignored_and_not_sent_to_the_api(self):
        # "delete" is a gitlabform control key: an explicit "delete: false" must not
        # trigger a recreate on every run, nor end up in the API payload
        existing = self._env("production", MAINTAINER_ACCESS)
        self._group(existing)

        self._process({"prod": {"name": "production", "deploy_access_levels": MAINTAINER_ACCESS, "delete": False}})

        self.gl.http_delete.assert_not_called()
        self.gl.http_post.assert_not_called()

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

        matching = [r for r in caplog.records if "Not deleting prod of protected_environments" in r.message]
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
        configuration = {"protected_environments": {"enforce": True}}

        self.processor._process_configuration("test/group", configuration)

        self.gl.http_delete.assert_called_once_with("/groups/123/protected_environments/staging")
        assert configuration["protected_environments"] == {"enforce": True}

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
