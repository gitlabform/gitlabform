from unittest.mock import MagicMock

from gitlabform.configuration import Configuration
from gitlabform.configuration.transform import (
    GroupTransformer,
)
from gitlabform.gitlab import PythonGitlab


def test__transform_for_group_protected_environments() -> None:
    config_yaml = f"""
    projects_and_groups:
      "foo/*":
        group_protected_environments:
          production:
            deploy_access_levels:
              - group: a_group
              - group_id: 456
    """
    configuration = Configuration(config_string=config_yaml)

    gitlab_mock = MagicMock(PythonGitlab)
    gitlab_mock.get_group_id = MagicMock(side_effect=[123])

    transformer = GroupTransformer(gitlab_mock)
    transformer.transform(configuration, last=True)

    assert gitlab_mock.get_group_id.call_count == 1

    expected_transformed_config_yaml = f"""
    projects_and_groups:
      "foo/*":
        group_protected_environments:
          production:
            deploy_access_levels:
              - group_id: 123
              - group_id: 456
    """

    expected_transformed_config = Configuration(config_string=expected_transformed_config_yaml)
    assert configuration.config == expected_transformed_config.config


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


def test__transform_for_protected_environments_approval_rules_group() -> None:
    config_yaml = f"""
    projects_and_groups:
      "foo/bar":
        protected_environments:
          production:
            deploy_access_levels:
              - access_level: maintainer
            approval_rules:
              - group: a_group
                required_approvals: 1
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
        protected_environments:
          production:
            deploy_access_levels:
              - access_level: maintainer
            approval_rules:
              - group_id: 123
                required_approvals: 1
    """

    expected_transformed_config = Configuration(config_string=expected_transformed_config_yaml)
    assert configuration.config == expected_transformed_config.config


def test__transform_for_group_protected_environments_approval_rules_group() -> None:
    config_yaml = f"""
    projects_and_groups:
      "foo/*":
        group_protected_environments:
          production:
            deploy_access_levels:
              - access_level: maintainer
            approval_rules:
              - group: a_group
                required_approvals: 1
    """
    configuration = Configuration(config_string=config_yaml)

    gitlab_mock = MagicMock(PythonGitlab)
    gitlab_mock.get_group_id = MagicMock(side_effect=[123])

    transformer = GroupTransformer(gitlab_mock)
    transformer.transform(configuration)

    assert gitlab_mock.get_group_id.call_count == 1

    expected_transformed_config_yaml = f"""
    projects_and_groups:
      "foo/*":
        group_protected_environments:
          production:
            deploy_access_levels:
              - access_level: maintainer
            approval_rules:
              - group_id: 123
                required_approvals: 1
    """
    expected_transformed_config = Configuration(config_string=expected_transformed_config_yaml)
    assert configuration.config == expected_transformed_config.config
