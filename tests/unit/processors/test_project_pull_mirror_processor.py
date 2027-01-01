from unittest.mock import MagicMock, call, patch

import pytest
import requests
from gitlab.exceptions import GitlabCreateError, GitlabGetError, GitlabUpdateError

from gitlabform.processors.project.project_pull_mirror_processor import (
    ProjectPullMirrorProcessor,
)
from gitlabform.processors.util.difference_logger import DifferenceLogger

MIRROR_URL = "https://user:token@example.com/some/repo.git"
MASKED_MIRROR_URL = "https://*****:*****@example.com/some/repo.git"
CLEAN_MIRROR_URL = "https://example.com/some/repo.git"
# this is what GitLab actually returns when no pull mirror is configured
NOT_MIRRORED = GitlabGetError("The project is not mirrored", response_code=400)


class TestProjectPullMirrorProcessor:
    def setup_method(self):
        self.processor = ProjectPullMirrorProcessor(MagicMock())
        self.gl = MagicMock()
        self.processor.gl = self.gl

    def _project(self, existing_mirror: dict | None) -> MagicMock:
        project = MagicMock()
        if existing_mirror is None:
            project.pull_mirror.get.side_effect = NOT_MIRRORED
        else:
            mirror = MagicMock()
            mirror.asdict.return_value = existing_mirror
            project.pull_mirror.get.return_value = mirror
        self.gl.get_project_by_path_cached.return_value = project
        return project

    def _process(self, pull_mirror: dict | None) -> None:
        self.processor._process_configuration("test/project", {"pull_mirror": pull_mirror})

    @staticmethod
    def _existing_mirror(**overrides) -> dict:
        mirror = {
            "id": 101486,
            "url": MASKED_MIRROR_URL,
            "enabled": True,
            "update_status": "finished",
            "last_error": None,
            "mirror_trigger_builds": False,
            "only_mirror_protected_branches": None,
            "mirror_overwrites_diverged_branches": None,
            "mirror_branch_regex": None,
        }
        mirror.update(overrides)
        return mirror

    # ------------------------------------------------------------------ create

    def test_creates_mirror_when_none_configured(self):
        project = self._project(None)
        config = {"url": MIRROR_URL, "enabled": True}

        self._process(config)

        project.pull_mirror.create.assert_called_once_with(config)
        project.pull_mirror.update.assert_not_called()

    def test_create_error_is_logged_and_not_raised(self, caplog):
        project = self._project(None)
        project.pull_mirror.create.side_effect = GitlabCreateError(
            "400: only_mirror_protected_branches and mirror_branch_regex cannot be used together",
            response_code=400,
        )

        with caplog.at_level("WARNING"):
            self._process({"url": MIRROR_URL, "enabled": True})

        assert "Failed to create pull mirror" in caplog.text

    def test_null_section_is_a_noop(self):
        # "pull_mirror:" without sub-keys parses to None
        project = self._project(None)

        self._process(None)

        project.pull_mirror.get.assert_not_called()
        project.pull_mirror.create.assert_not_called()
        project.pull_mirror.update.assert_not_called()
        project.pull_mirror.start.assert_not_called()

    def test_creates_without_url_when_mirror_does_not_exist(self):
        # whether such a config is valid is left to GitLab
        project = self._project(None)
        config = {"only_mirror_protected_branches": True}

        self._process(config)

        project.pull_mirror.create.assert_called_once_with(config)

    def test_creates_when_disabled_and_mirror_does_not_exist(self):
        project = self._project(None)
        config = {"url": MIRROR_URL, "enabled": False}

        self._process(config)

        project.pull_mirror.create.assert_called_once_with(config)

    def test_creates_without_enabled_when_mirror_does_not_exist(self):
        project = self._project(None)
        config = {"url": MIRROR_URL}

        self._process(config)

        project.pull_mirror.create.assert_called_once_with(config)

    def test_update_without_enabled_when_mirror_exists(self):
        project = self._project(self._existing_mirror(mirror_trigger_builds=False))
        config = {"url": MIRROR_URL, "mirror_trigger_builds": True}

        self._process(config)

        project.pull_mirror.update.assert_called_once_with(new_data=config)

    def test_get_404_is_treated_as_no_mirror(self):
        project = self._project(None)
        project.pull_mirror.get.side_effect = GitlabGetError("404 Not Found", response_code=404)
        config = {"url": MIRROR_URL, "enabled": True}

        self._process(config)

        project.pull_mirror.create.assert_called_once_with(config)

    def test_get_error_other_than_no_mirror_is_raised(self):
        project = self._project(None)
        project.pull_mirror.get.side_effect = GitlabGetError("403 Forbidden", response_code=403)

        with pytest.raises(GitlabGetError):
            self._process({"url": MIRROR_URL, "enabled": True})

        project.pull_mirror.create.assert_not_called()

    def test_get_other_400_error_is_raised(self):
        project = self._project(None)
        project.pull_mirror.get.side_effect = GitlabGetError("400 Bad Request", response_code=400)

        with pytest.raises(GitlabGetError):
            self._process({"url": MIRROR_URL, "enabled": True})

        project.pull_mirror.create.assert_not_called()

    # ------------------------------------------------------------------ update

    def test_updates_mirror_when_settings_differ(self):
        project = self._project(self._existing_mirror(mirror_trigger_builds=False))
        config = {"url": MIRROR_URL, "enabled": True, "mirror_trigger_builds": True}

        self._process(config)

        project.pull_mirror.update.assert_called_once_with(new_data=config)
        project.pull_mirror.create.assert_not_called()

    def test_no_churn_when_config_matches_existing(self, caplog):
        project = self._project(self._existing_mirror())

        with caplog.at_level("INFO"):
            self._process({"url": MIRROR_URL, "enabled": True, "mirror_trigger_builds": False})

        project.pull_mirror.update.assert_not_called()
        project.pull_mirror.create.assert_not_called()
        assert "Pull mirror remains unchanged" in caplog.text

    def test_no_churn_when_config_is_false_and_existing_is_null(self):
        # GitLab returns null for boolean settings that were never set
        project = self._project(self._existing_mirror(only_mirror_protected_branches=None))

        self._process({"url": MIRROR_URL, "enabled": True, "only_mirror_protected_branches": False})

        project.pull_mirror.update.assert_not_called()

    def test_updates_when_config_is_true_and_existing_is_null(self):
        project = self._project(self._existing_mirror(only_mirror_protected_branches=None))
        config = {"url": MIRROR_URL, "enabled": True, "only_mirror_protected_branches": True}

        self._process(config)

        project.pull_mirror.update.assert_called_once_with(new_data=config)

    def test_empty_url_is_left_to_gitlab(self):
        # "url:" without a value parses to None
        project = self._project(self._existing_mirror())
        config = {"url": None, "enabled": True}

        self._process(config)

        project.pull_mirror.update.assert_called_once_with(new_data=config)

    def test_auth_attributes_are_excluded_from_comparison(self):
        # GitLab never returns auth_user/auth_password, so they must not
        # cause an update on every run
        project = self._project(self._existing_mirror())

        self._process(
            {
                "url": MIRROR_URL,
                "enabled": True,
                "auth_user": "user",
                "auth_password": "token",
            }
        )

        project.pull_mirror.update.assert_not_called()

    def test_force_update_updates_even_when_unchanged(self, caplog):
        project = self._project(self._existing_mirror())
        config = {"url": MIRROR_URL, "enabled": True, "auth_password": "new-token"}

        with caplog.at_level("INFO"):
            self._process({**config, "force_update": True})

        project.pull_mirror.update.assert_called_once_with(new_data=config)
        assert "REMINDER: 'force_update' was used" in caplog.text

    def test_update_error_is_logged_and_not_raised(self, caplog):
        project = self._project(self._existing_mirror())
        project.pull_mirror.update.side_effect = GitlabUpdateError("400: bad request", response_code=400)

        with caplog.at_level("WARNING"):
            self._process({"url": MIRROR_URL, "enabled": False})

        assert "Failed to update pull mirror" in caplog.text

    # ------------------------------------------------------------------ sync

    def test_force_pull_triggers_sync(self):
        project = self._project(self._existing_mirror())

        self._process(
            {
                "url": MIRROR_URL,
                "enabled": True,
                "mirror_trigger_builds": False,
                "force_pull": True,
            }
        )

        project.pull_mirror.start.assert_called_once()
        project.pull_mirror.update.assert_not_called()

    def test_force_pull_alone_only_triggers_sync(self):
        project = self._project(self._existing_mirror())

        self._process({"force_pull": True})

        project.pull_mirror.start.assert_called_once()
        project.pull_mirror.create.assert_not_called()
        project.pull_mirror.update.assert_not_called()

    def test_force_pull_skipped_when_update_fails(self, caplog):
        # syncing after a failed update would pull with the old settings
        project = self._project(self._existing_mirror())
        project.pull_mirror.update.side_effect = GitlabUpdateError("400: bad request", response_code=400)

        with caplog.at_level("INFO"):
            self._process({"url": MIRROR_URL, "enabled": False, "force_pull": True})

        project.pull_mirror.start.assert_not_called()
        assert "Skip triggering pull mirror sync, because the pull mirror update failed" in caplog.text

    def test_force_pull_skipped_when_mirror_is_being_disabled(self, caplog):
        mirror = MagicMock()
        mirror.asdict.return_value = self._existing_mirror()
        project = self._project(None)
        # GitLab reports the project as not mirrored once the mirror is disabled
        project.pull_mirror.get.side_effect = [mirror, NOT_MIRRORED]
        config = {"enabled": False}

        with caplog.at_level("INFO"):
            self._process({**config, "force_pull": True})

        project.pull_mirror.update.assert_called_once_with(new_data=config)
        project.pull_mirror.start.assert_not_called()
        assert "Skip triggering pull mirror sync, because the project has no enabled pull mirror" in caplog.text

    def test_force_pull_skipped_when_mirror_is_created_without_enabled(self, caplog):
        # GitLab leaves such a mirror disabled and keeps reporting the project as not mirrored
        project = self._project(None)
        config = {"url": MIRROR_URL}

        with caplog.at_level("INFO"):
            self._process({**config, "force_pull": True})

        project.pull_mirror.create.assert_called_once_with(config)
        project.pull_mirror.start.assert_not_called()
        assert "Skip triggering pull mirror sync, because the project has no enabled pull mirror" in caplog.text

    def test_force_pull_checks_the_mirror_after_the_changes(self):
        project = self._project(self._existing_mirror(mirror_trigger_builds=False))

        self._process({"mirror_trigger_builds": True, "force_pull": True})

        assert project.pull_mirror.method_calls == [
            call.get(),
            call.update(new_data={"mirror_trigger_builds": True}),
            call.get(),
            call.start(),
        ]

    def test_force_pull_alone_fetches_the_mirror_once(self):
        project = self._project(self._existing_mirror())

        self._process({"force_pull": True})

        assert project.pull_mirror.method_calls == [call.get(), call.start()]

    def test_sync_error_is_logged_and_not_raised(self, caplog):
        project = self._project(self._existing_mirror())
        project.pull_mirror.start.side_effect = GitlabCreateError("403: forbidden", response_code=403)

        with caplog.at_level("WARNING"):
            self._process({"force_pull": True})

        assert "Failed to trigger pull mirror sync" in caplog.text

    def test_sync_connection_error_is_raised(self):
        # must reach the processor-level retry logic instead of being swallowed
        project = self._project(self._existing_mirror())
        project.pull_mirror.start.side_effect = requests.exceptions.ConnectionError("Remote end closed connection")

        with pytest.raises(requests.exceptions.ConnectionError):
            self._process({"force_pull": True})

    def test_force_pull_skipped_when_create_fails(self, caplog):
        project = self._project(None)
        project.pull_mirror.create.side_effect = GitlabCreateError("400: bad request", response_code=400)

        with caplog.at_level("INFO"):
            self._process({"url": MIRROR_URL, "enabled": True, "force_pull": True})

        project.pull_mirror.start.assert_not_called()
        assert "Skip triggering pull mirror sync, because the pull mirror creation failed" in caplog.text

    def test_force_pull_without_mirror_skips_sync(self, caplog):
        project = self._project(None)

        with caplog.at_level("INFO"):
            self._process({"force_pull": True})

        project.pull_mirror.start.assert_not_called()
        assert "Skip triggering pull mirror sync, because the project has no enabled pull mirror" in caplog.text

    # ------------------------------------------------------------------ delete

    def test_delete_disables_existing_mirror(self, caplog):
        project = self._project(self._existing_mirror())

        with caplog.at_level("INFO"):
            self._process({"delete": True})

        project.pull_mirror.update.assert_called_once_with(new_data={"enabled": False})
        project.pull_mirror.create.assert_not_called()
        assert "Deleted pull mirror" in caplog.text

    def test_delete_is_skipped_when_mirror_does_not_exist(self, caplog):
        project = self._project(None)

        with caplog.at_level("INFO"):
            self._process({"delete": True})

        project.pull_mirror.update.assert_not_called()
        project.pull_mirror.create.assert_not_called()
        assert "Skip deleting pull mirror, because it doesn't exist" in caplog.text

    def test_delete_wins_over_other_keys(self):
        project = self._project(self._existing_mirror())

        self._process({"url": MIRROR_URL, "enabled": True, "force_update": True, "force_pull": True, "delete": True})

        project.pull_mirror.update.assert_called_once_with(new_data={"enabled": False})
        project.pull_mirror.create.assert_not_called()
        project.pull_mirror.start.assert_not_called()

    def test_delete_false_is_not_sent_to_gitlab(self):
        project = self._project(None)
        config = {"url": MIRROR_URL, "enabled": True}

        self._process({**config, "delete": False})

        project.pull_mirror.create.assert_called_once_with(config)

    def test_delete_error_is_logged_and_not_raised(self, caplog):
        project = self._project(self._existing_mirror())
        project.pull_mirror.update.side_effect = GitlabUpdateError("403: forbidden", response_code=403)

        with caplog.at_level("WARNING"):
            self._process({"delete": True})

        assert "Failed to delete pull mirror" in caplog.text

    # ------------------------------------------------------------------ print_details

    def test_print_details_reports_final_state(self, caplog):
        project = self._project(
            self._existing_mirror(
                update_status="failed", last_error="Authentication failed", mirror_trigger_builds=True
            )
        )
        config = {"url": MIRROR_URL, "enabled": True, "mirror_trigger_builds": True}

        with caplog.at_level("INFO"):
            self._process({**config, "print_details": True})

        # the key is not sent to GitLab
        project.pull_mirror.update.assert_not_called()
        assert "Final Pull Mirror Report for 'test/project'" in caplog.text
        assert "- update_status: ❌ failed" in caplog.text
        assert "- last_error: ⚠️ Authentication failed" in caplog.text
        assert f"- url: {MASKED_MIRROR_URL}" in caplog.text

    def test_print_details_fetches_the_mirror_again_after_changes(self):
        project = self._project(self._existing_mirror(mirror_trigger_builds=False))

        self._process({"mirror_trigger_builds": True, "print_details": True})

        assert project.pull_mirror.method_calls == [
            call.get(),
            call.update(new_data={"mirror_trigger_builds": True}),
            call.get(),
        ]

    def test_print_details_alone_changes_nothing(self, caplog):
        project = self._project(self._existing_mirror())

        with caplog.at_level("INFO"):
            self._process({"print_details": True})

        project.pull_mirror.create.assert_not_called()
        project.pull_mirror.update.assert_not_called()
        project.pull_mirror.start.assert_not_called()
        assert "- update_status: ✅ finished" in caplog.text

    def test_print_details_without_mirror(self, caplog):
        project = self._project(None)

        with caplog.at_level("INFO"):
            self._process({"print_details": True})

        project.pull_mirror.create.assert_not_called()
        assert "No pull mirror found for this project" in caplog.text

    def test_print_details_after_delete(self, caplog):
        mirror = MagicMock()
        mirror.asdict.return_value = self._existing_mirror()
        project = self._project(None)
        # GitLab reports the project as not mirrored once the mirror is disabled
        project.pull_mirror.get.side_effect = [mirror, NOT_MIRRORED]

        with caplog.at_level("INFO"):
            self._process({"delete": True, "print_details": True})

        project.pull_mirror.update.assert_called_once_with(new_data={"enabled": False})
        assert "No pull mirror found for this project" in caplog.text

    # ------------------------------------------------------------------ diffing

    def test_get_current_state_without_mirror_is_empty(self):
        self._project(None)

        assert self.processor._get_current_state("test/project") == {}

    def test_get_current_state_strips_masked_credentials_from_url(self):
        self._project(self._existing_mirror())

        current = self.processor._get_current_state("test/project")

        assert current["url"] == CLEAN_MIRROR_URL
        assert current["enabled"] is True

    def test_get_desired_state_strips_gitlabform_specific_keys_and_credentials(self):
        desired = self.processor._get_desired_state(
            {
                "url": MIRROR_URL,
                "enabled": True,
                "auth_user": "user",
                "auth_password": "token",
                "force_update": True,
                "force_pull": True,
                "print_details": True,
                "delete": False,
            }
        )

        # the diff is printed, so credentials must not appear in it
        assert desired == {"url": CLEAN_MIRROR_URL, "enabled": True}

    def test_get_desired_state_strips_credentials_with_unencoded_reserved_characters(self):
        for password in ("pa#ss", "pa/ss", "pa?ss", "pa[ss"):
            desired = self.processor._get_desired_state({"url": f"https://user:{password}@example.com/some/repo.git"})

            assert desired == {"url": CLEAN_MIRROR_URL}

    def test_get_desired_state_for_delete_is_disabling_the_mirror(self):
        assert self.processor._get_desired_state({"url": MIRROR_URL, "delete": True}) == {"enabled": False}

    def test_get_desired_state_handles_null_section(self):
        assert self.processor._get_desired_state(None) == {}

    def _diff(self, pull_mirror: dict | None) -> str:
        with patch("gitlabform.processors.abstract_processor.DifferenceLogger.log_diff") as log_diff:
            self.processor._print_diff("test/project", pull_mirror, diff_only_changed=True)
        _, current, desired = log_diff.call_args.args
        return DifferenceLogger.log_diff("changes", current, desired, only_changed=True, test=True)

    def test_diff_is_empty_when_config_matches_existing(self):
        self._project(self._existing_mirror())

        assert self._diff({"url": MIRROR_URL, "enabled": True, "auth_user": "user", "auth_password": "token"}) == ""

    def test_diff_shows_no_url_change_with_separate_auth_attributes(self):
        self._project(self._existing_mirror())

        assert self._diff({"url": CLEAN_MIRROR_URL, "auth_user": "user", "auth_password": "token"}) == ""

    def test_diff_shows_no_url_change_with_at_sign_in_path(self):
        url = "https://example.com/user@name/repo.git"
        self._project(self._existing_mirror(url=url))

        assert self._diff({"url": url}) == ""

    def test_diff_shows_url_change_without_credentials(self):
        self._project(self._existing_mirror())

        diff = self._diff({"url": "https://user:token@example.com/other/repo.git"})

        assert '"https://example.com/some/repo.git" => "https://example.com/other/repo.git"' in diff
        assert "token" not in diff

    def test_diff_shows_changed_setting(self):
        self._project(self._existing_mirror(mirror_trigger_builds=False))

        assert "mirror_trigger_builds: false => true" in self._diff({"url": MIRROR_URL, "mirror_trigger_builds": True})

    def test_diff_shows_delete_as_disabling_the_mirror(self):
        self._project(self._existing_mirror())

        assert "enabled: true => false" in self._diff({"url": MIRROR_URL, "delete": True})

    def test_diff_shows_config_without_credentials_when_mirror_does_not_exist(self):
        self._project(None)

        diff = self._diff({"url": MIRROR_URL, "enabled": True, "auth_password": "token"})

        assert '"https://example.com/some/repo.git"' in diff
        assert "enabled" in diff
        assert "token" not in diff
