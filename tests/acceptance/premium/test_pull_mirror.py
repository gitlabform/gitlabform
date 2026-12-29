import logging
import os
from typing import Generator

import pytest
from gitlab.exceptions import GitlabGetError
from gitlab.v4.objects import Group, Project

from gitlabform.processors.util.mirrors import (
    mask_mirror_url_credentials,
    normalize_mirror_url_for_comparison as _normalize_url_for_comparison,
)
from tests.acceptance import run_gitlabform, get_random_name, create_project

pytestmark = pytest.mark.requires_license


@pytest.fixture(scope="class")
def mirror_source_project(other_group: Group) -> Generator[Project, None, None]:
    """Create a source project in another group to pull from."""
    project = create_project(other_group, get_random_name("pull_mirror_source"))
    yield project
    project.delete()


@pytest.fixture(scope="class")
def mirror_source_url(mirror_source_project: Project, root_username: str, root_access_token: str) -> str:
    """HTTP URL with embedded credentials pointing to the source project."""
    gitlab_url = os.getenv("GITLAB_URL", "http://localhost").rstrip("/")
    base_url = gitlab_url.replace("http://", f"http://{root_username}:{root_access_token}@")
    return f"{base_url}/{mirror_source_project.path_with_namespace}.git"


class TestProjectPullMirrorProcessor:
    def test_pull_mirror_create(self, project: Project, mirror_source_url: str) -> None:
        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
              enabled: true
              mirror_trigger_builds: false
        """

        run_gitlabform(config, project.path_with_namespace)

        mirror = project.pull_mirror.get()
        assert mirror.enabled is True
        assert mirror.mirror_trigger_builds is False
        assert _normalize_url_for_comparison(mirror.url) == _normalize_url_for_comparison(mirror_source_url)

    def test_pull_mirror_unchanged(self, project: Project, mirror_source_url: str, caplog) -> None:
        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
              enabled: true
              mirror_trigger_builds: false
        """

        # First run to ensure the mirror exists with this config
        run_gitlabform(config, project.path_with_namespace)

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        assert "Pull mirror remains unchanged" in caplog.text

    def test_pull_mirror_update(self, project: Project, mirror_source_url: str, caplog) -> None:
        # Ensure the mirror exists
        self.test_pull_mirror_create(project, mirror_source_url)

        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
              enabled: true
              mirror_trigger_builds: true
        """

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        assert "Updated pull mirror" in caplog.text

        mirror = project.pull_mirror.get()
        assert mirror.enabled is True
        assert mirror.mirror_trigger_builds is True

    def test_pull_mirror_print_details(self, project: Project, mirror_source_url: str, caplog) -> None:
        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
              enabled: true
              print_details: true
        """

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        assert f"Final Pull Mirror Report for '{project.path_with_namespace}'" in caplog.text
        assert "- update_status:" in caplog.text
        assert f"- url: {mask_mirror_url_credentials(mirror_source_url)}" in caplog.text

    def test_pull_mirror_disable(self, project: Project, mirror_source_url: str) -> None:
        # Ensure the mirror exists
        self.test_pull_mirror_create(project, mirror_source_url)

        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              enabled: false
        """

        run_gitlabform(config, project.path_with_namespace)

        # after disabling, GitLab reports the project as not mirrored
        with pytest.raises(GitlabGetError) as e:
            project.pull_mirror.get()
        assert "not mirrored" in str(e.value)

    def test_pull_mirror_delete(self, project: Project, mirror_source_url: str, caplog) -> None:
        # Ensure the mirror exists
        self.test_pull_mirror_create(project, mirror_source_url)

        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              delete: true
        """

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        assert "Deleted pull mirror" in caplog.text
        with pytest.raises(GitlabGetError) as e:
            project.pull_mirror.get()
        assert "not mirrored" in str(e.value)

        # a second run is idempotent, as the mirror no longer exists
        caplog.clear()
        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)
        assert "Skip deleting pull mirror, because it doesn't exist" in caplog.text

    def test_pull_mirror_force_pull(self, project_for_function: Project, mirror_source_url: str, caplog) -> None:
        config = f"""
        projects_and_groups:
          {project_for_function.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
              enabled: true
              force_pull: true
        """

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project_for_function.path_with_namespace)

        assert "Triggered pull mirror sync" in caplog.text

    def test_pull_mirror_create_error(self, project_for_function: Project, caplog) -> None:
        config = f"""
        projects_and_groups:
          {project_for_function.path_with_namespace}:
            pull_mirror:
              url: invalid-scheme://invalid-url.com/repo.git
              enabled: true
        """

        with caplog.at_level(logging.WARNING):
            run_gitlabform(config, project_for_function.path_with_namespace)

        assert "Failed to create pull mirror" in caplog.text

        with pytest.raises(GitlabGetError):
            project_for_function.pull_mirror.get()

    def test_pull_mirror_false_setting_is_unchanged(
        self, project_for_function: Project, mirror_source_url: str, caplog
    ) -> None:
        # GitLab returns null for boolean settings that were never set
        project = project_for_function
        project.pull_mirror.create({"url": mirror_source_url, "enabled": True})

        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
              enabled: true
              only_mirror_protected_branches: false
              mirror_overwrites_diverged_branches: false
        """

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        assert "Pull mirror remains unchanged" in caplog.text

    def test_pull_mirror_disabled_with_url_is_left_to_gitlab(
        self, project_for_function: Project, mirror_source_url: str, caplog
    ) -> None:
        project = project_for_function
        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
              enabled: false
        """

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        # the config is passed on, and GitLab reports a disabled mirror as not mirrored
        assert "Creating pull mirror" in caplog.text
        with pytest.raises(GitlabGetError) as e:
            project.pull_mirror.get()
        assert "not mirrored" in str(e.value)

    def test_pull_mirror_url_without_enabled_is_left_to_gitlab(
        self, project_for_function: Project, mirror_source_url: str, caplog
    ) -> None:
        project = project_for_function
        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {mirror_source_url}
        """

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        # GitLab only enables a new pull mirror when 'enabled: true' is set
        assert "Creating pull mirror" in caplog.text
        with pytest.raises(GitlabGetError) as e:
            project.pull_mirror.get()
        assert "not mirrored" in str(e.value)

    def test_pull_mirror_separate_auth_attributes_are_unchanged(
        self,
        project_for_function: Project,
        mirror_source_project: Project,
        root_username: str,
        root_access_token: str,
        caplog,
    ) -> None:
        project = project_for_function
        gitlab_url = os.getenv("GITLAB_URL", "http://localhost").rstrip("/")
        config = f"""
        projects_and_groups:
          {project.path_with_namespace}:
            pull_mirror:
              url: {gitlab_url}/{mirror_source_project.path_with_namespace}.git
              auth_user: {root_username}
              auth_password: {root_access_token}
              enabled: true
        """

        run_gitlabform(config, project.path_with_namespace)

        with caplog.at_level(logging.INFO):
            run_gitlabform(config, project.path_with_namespace)

        assert "Pull mirror remains unchanged" in caplog.text

    def test_pull_mirror_url_masking_matches_gitlab(
        self, project_for_function: Project, mirror_source_project: Project, mirror_source_url: str
    ) -> None:
        project = project_for_function

        mirror = project.pull_mirror.create({"url": mirror_source_url, "enabled": True})
        assert mirror.url == mask_mirror_url_credentials(mirror_source_url)

        gitlab_url = os.getenv("GITLAB_URL", "http://localhost").rstrip("/")
        scheme, _, host = gitlab_url.partition("://")
        username_only_url = f"{scheme}://some-user@{host}/{mirror_source_project.path_with_namespace}.git"

        mirror = project.pull_mirror.create({"url": username_only_url, "enabled": True})
        assert mirror.url == mask_mirror_url_credentials(username_only_url)
