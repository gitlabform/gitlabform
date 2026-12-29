from typing import Any, cast

import pytest

from gitlabform.gitlab import AccessLevel
from tests.acceptance import gl, run_gitlabform

pytestmark = pytest.mark.requires_license


def get_group_protected_environments(group) -> list[dict[str, Any]]:
    # python-gitlab does not support group protected environments yet
    return cast(list[dict[str, Any]], gl.http_get(f"/groups/{group.id}/protected_environments"))


def get_deploy_access_levels(environment: dict[str, Any]) -> list[dict[str, Any]]:
    return cast(list[dict[str, Any]], environment["deploy_access_levels"])


class TestGroupProtectedEnvironments:
    def test__create_group_protected_environment(self, group):
        config = f"""
        projects_and_groups:
          {group.full_path}/*:
            group_protected_environments:
              enforce: true
              production:
                deploy_access_levels:
                  - access_level: {AccessLevel.MAINTAINER.value}
        """

        run_gitlabform(config, group)

        environments = get_group_protected_environments(group)
        assert [environment["name"] for environment in environments] == ["production"]

        deploy_access_levels = get_deploy_access_levels(environments[0])
        assert any(
            level.get("access_level") == AccessLevel.MAINTAINER.value
            and level.get("user_id") is None
            and level.get("group_id") is None
            for level in deploy_access_levels
        )

    def test__update_group_protected_environment(self, group):
        config = f"""
        projects_and_groups:
          {group.full_path}/*:
            group_protected_environments:
              enforce: true
              production:
                deploy_access_levels:
                  - access_level: {AccessLevel.MAINTAINER.value}
        """
        run_gitlabform(config, group)

        config = f"""
        projects_and_groups:
          {group.full_path}/*:
            group_protected_environments:
              enforce: true
              production:
                deploy_access_levels:
                  - access_level: {AccessLevel.DEVELOPER.value}
        """
        run_gitlabform(config, group)

        environments = get_group_protected_environments(group)
        assert [environment["name"] for environment in environments] == ["production"]

        deploy_access_levels = get_deploy_access_levels(environments[0])
        assert len(deploy_access_levels) == 1
        assert deploy_access_levels[0].get("access_level") == AccessLevel.DEVELOPER.value

    def test__enforce_removes_unmanaged_group_protected_environments(self, group):
        config = f"""
        projects_and_groups:
          {group.full_path}/*:
            group_protected_environments:
              enforce: true
              production:
                deploy_access_levels:
                  - access_level: {AccessLevel.MAINTAINER.value}
              staging:
                deploy_access_levels:
                  - access_level: {AccessLevel.MAINTAINER.value}
        """
        run_gitlabform(config, group)

        config = f"""
        projects_and_groups:
          {group.full_path}/*:
            group_protected_environments:
              enforce: true
              production:
                deploy_access_levels:
                  - access_level: {AccessLevel.MAINTAINER.value}
        """
        run_gitlabform(config, group)

        environments = get_group_protected_environments(group)
        assert [environment["name"] for environment in environments] == ["production"]

    def test__group_protected_environments_does_not_apply_to_projects(self, group, project):
        project.protected_environments.create(
            {
                "name": "project-env",
                "deploy_access_levels": [{"access_level": AccessLevel.MAINTAINER.value}],
            }
        )

        config = f"""
        projects_and_groups:
          {group.full_path}/*:
            group_protected_environments:
              enforce: true
              production:
                deploy_access_levels:
                  - access_level: {AccessLevel.MAINTAINER.value}
        """

        run_gitlabform(config, project)

        names = [env.name for env in project.protected_environments.list()]
        assert names == ["project-env"]
