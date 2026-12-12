from unittest.mock import MagicMock

import pytest
from gitlab import GitlabGetError

from gitlabform.configuration import Configuration
from gitlabform.configuration.transform import (
    GroupTransformer,
)
from gitlabform.gitlab import PythonGitlab


def test__transform_for_merge_request_approvals() -> None:
    config_yaml = f"""
    projects_and_groups:
      "foo/bar":
        merge_requests_approval_rules:
          dev-uat:
            approvals_required: 1
            name: "Dev Code Review - UAT"
            groups: # this comment is needed...
              - a_group
    """
    configuration = Configuration(config_string=config_yaml)

    gitlab_mock = MagicMock(PythonGitlab)
    gitlab_mock.get_group_id = MagicMock(side_effect=[123])

    transformer = GroupTransformer(gitlab_mock)
    transformer.transform(configuration, last=True)

    assert gitlab_mock.get_group_id.call_count == 1

    expected_transformed_config_yaml = f"""
    projects_and_groups:
      "foo/bar":
        merge_requests_approval_rules:
          dev-uat:
            approvals_required: 1
            name: "Dev Code Review - UAT"
            group_ids: # this comment is needed...
              - 123
    """

    expected_transformed_config = Configuration(config_string=expected_transformed_config_yaml)

    assert configuration.config == expected_transformed_config.config


def test__missing_group_is_reported_by_name() -> None:
    config_yaml = f"""
    projects_and_groups:
      "foo/bar":
        merge_requests_approval_rules:
          dev-uat:
            approvals_required: 1
            groups:
              - my/typo-group
    """
    configuration = Configuration(config_string=config_yaml)

    gitlab_mock = MagicMock(PythonGitlab)
    gitlab_mock.get_group_id = MagicMock(side_effect=GitlabGetError("404 Group Not Found", 404))

    transformer = GroupTransformer(gitlab_mock)
    with pytest.raises(GitlabGetError) as e:
        transformer.transform(configuration, last=True)

    assert e.value.response_code == 404
    assert "my/typo-group" in e.value.error_message


def test__other_lookup_errors_are_not_reported_as_missing() -> None:
    config_yaml = f"""
    projects_and_groups:
      "foo/bar":
        merge_requests_approval_rules:
          dev-uat:
            approvals_required: 1
            groups:
              - a_group
    """
    configuration = Configuration(config_string=config_yaml)

    gitlab_mock = MagicMock(PythonGitlab)
    gitlab_mock.get_group_id = MagicMock(side_effect=GitlabGetError("403 Forbidden", 403))

    transformer = GroupTransformer(gitlab_mock)
    with pytest.raises(GitlabGetError) as e:
        transformer.transform(configuration, last=True)

    assert e.value.response_code == 403
