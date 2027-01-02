from unittest.mock import MagicMock

from gitlabform import GitLabForm
from gitlabform.configuration import Configuration
from gitlabform.lists import Groups, Projects

CONFIG = """
projects_and_groups:
  group/*:
    group_settings:
      description: a group
  group/project:
    project_settings:
      visibility: internal
"""


def make_gitlabform(groups: list, projects: list) -> GitLabForm:
    """
    Creates a GitLabForm instance without running its constructor, which needs a GitLab connection.
    """
    gf = GitLabForm.__new__(GitLabForm)
    gf.target = "ALL_DEFINED"
    gf.noop = False
    gf.diff_only_changed = False
    gf.output_file = None
    gf.only_sections = "all"
    gf.exclude_sections = []
    gf.start_from = 1
    gf.start_from_group = 1
    gf.terminate_after_error = True
    gf.configuration = Configuration(config_string=CONFIG)
    gf.gl = MagicMock()
    gf.application_processors = MagicMock()
    gf.group_processors = MagicMock()
    gf.project_processors = MagicMock()
    requested_groups = Groups()
    requested_groups.add_requested(groups)
    requested_projects = Projects()
    requested_projects.add_requested(projects)
    gf.groups_provider = MagicMock()
    gf.groups_provider.get_groups.return_value = requested_groups
    gf.projects_provider = MagicMock()
    gf.projects_provider.get_projects.return_value = requested_projects
    gf.groups_and_projects_filters = MagicMock()
    return gf


def test__entity_caches_are_cleared_before_each_group_and_project():
    # the cached objects are fetched when building the lists of groups and projects,
    # so each entity has to be processed with fresh ones
    gf = make_gitlabform(groups=["group"], projects=["group/project"])
    calls = MagicMock()
    calls.attach_mock(gf.gl.clear_entity_caches, "clear")
    calls.attach_mock(gf.group_processors.process_entity, "process_group")
    calls.attach_mock(gf.project_processors.process_entity, "process_project")

    gf.run()

    assert [name for name, args, kwargs in calls.mock_calls] == [
        "clear",
        "process_group",
        "clear",
        "process_project",
    ]
