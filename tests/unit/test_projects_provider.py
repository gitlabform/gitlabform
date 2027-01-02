from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from gitlab import GitlabGetError
from gitlabform.configuration import Configuration
from gitlabform.lists import OmissionReason, Groups
from gitlabform.lists.projects import ProjectsProvider


@pytest.fixture
def gitlab_mock():
    return MagicMock()


@pytest.fixture
def configuration_mock():
    return MagicMock()


def project_object(path_with_namespace, archived=False, marked_for_deletion_on=None):
    return SimpleNamespace(
        path_with_namespace=path_with_namespace,
        archived=archived,
        marked_for_deletion_on=marked_for_deletion_on,
    )


def make_provider(gitlab_mock, configuration_mock, include_archived=True, include_scheduled_for_deletion=True):
    return ProjectsProvider(
        gitlab_mock,
        configuration_mock,
        include_archived,
        include_scheduled_for_deletion,
        recurse_subgroups=True,
    )


class TestGetAllAndOmittedProjectsFromGroups:
    def test__both_flags_true__returns_only_names(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = ["group/project1", "group/project2"]

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=True, include_scheduled_for_deletion=True
        )
        all_projects, archived, scheduled = provider._get_all_and_omitted_projects_from_groups(["group"])

        gitlab_mock.get_projects.assert_called_once_with("group", include_archived=True)
        assert sorted(all_projects) == ["group/project1", "group/project2"]
        assert archived == []
        assert scheduled == []

    def test__exclude_archived__returns_archived_separately(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = [
            {"path_with_namespace": "group/project1", "archived": False, "marked_for_deletion_on": None},
            {"path_with_namespace": "group/project2", "archived": True, "marked_for_deletion_on": None},
        ]

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=False, include_scheduled_for_deletion=True
        )
        all_projects, archived, scheduled = provider._get_all_and_omitted_projects_from_groups(["group"])

        gitlab_mock.get_projects.assert_called_once_with("group", include_archived=True, only_names=False)
        assert sorted(all_projects) == ["group/project1", "group/project2"]
        assert archived == ["group/project2"]
        assert scheduled == []

    def test__exclude_scheduled_for_deletion__returns_scheduled_separately(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = [
            {"path_with_namespace": "group/project1", "archived": False, "marked_for_deletion_on": None},
            {"path_with_namespace": "group/project2", "archived": False, "marked_for_deletion_on": "2026-04-15"},
        ]

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=True, include_scheduled_for_deletion=False
        )
        all_projects, archived, scheduled = provider._get_all_and_omitted_projects_from_groups(["group"])

        gitlab_mock.get_projects.assert_called_once_with("group", include_archived=True, only_names=False)
        assert sorted(all_projects) == ["group/project1", "group/project2"]
        assert archived == []
        assert scheduled == ["group/project2"]

    def test__exclude_both__returns_both_separately(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = [
            {"path_with_namespace": "group/project1", "archived": False, "marked_for_deletion_on": None},
            {"path_with_namespace": "group/project2", "archived": True, "marked_for_deletion_on": None},
            {"path_with_namespace": "group/project3", "archived": False, "marked_for_deletion_on": "2026-04-15"},
        ]

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=False, include_scheduled_for_deletion=False
        )
        all_projects, archived, scheduled = provider._get_all_and_omitted_projects_from_groups(["group"])

        assert sorted(all_projects) == ["group/project1", "group/project2", "group/project3"]
        assert archived == ["group/project2"]
        assert scheduled == ["group/project3"]

    def test__project_both_archived_and_scheduled__appears_in_both_lists(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = [
            {"path_with_namespace": "group/project1", "archived": True, "marked_for_deletion_on": "2026-04-15"},
        ]

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=False, include_scheduled_for_deletion=False
        )
        all_projects, archived, scheduled = provider._get_all_and_omitted_projects_from_groups(["group"])

        assert all_projects == ["group/project1"]
        assert archived == ["group/project1"]
        assert scheduled == ["group/project1"]

    def test__marked_for_deletion_on_null__not_scheduled(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = [
            {"path_with_namespace": "group/project1", "archived": False, "marked_for_deletion_on": None},
        ]

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=True, include_scheduled_for_deletion=False
        )
        all_projects, archived, scheduled = provider._get_all_and_omitted_projects_from_groups(["group"])

        assert all_projects == ["group/project1"]
        assert scheduled == []

    def test__deduplicates_across_groups(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.side_effect = [
            [
                {"path_with_namespace": "group/project1", "archived": False, "marked_for_deletion_on": "2026-04-15"},
            ],
            [
                {"path_with_namespace": "group/project1", "archived": False, "marked_for_deletion_on": "2026-04-15"},
            ],
        ]

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=True, include_scheduled_for_deletion=False
        )
        all_projects, archived, scheduled = provider._get_all_and_omitted_projects_from_groups(
            ["group", "group/subgroup"]
        )

        assert all_projects == ["group/project1"]
        assert scheduled == ["group/project1"]


class TestVerifyIfProjectsExistAndGetOmittedProjects:
    def test__normal_project__not_omitted(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.return_value = project_object("group/project1")

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=False, include_scheduled_for_deletion=False
        )
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["group/project1"])

        assert archived == []
        assert scheduled == []

    def test__archived_project__omitted_when_flag_false(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.return_value = project_object("group/project1", archived=True)

        provider = make_provider(gitlab_mock, configuration_mock, include_archived=False)
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["group/project1"])

        assert archived == ["group/project1"]
        assert scheduled == []

    def test__archived_project__not_omitted_when_flag_true(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.return_value = project_object("group/project1", archived=True)

        provider = make_provider(gitlab_mock, configuration_mock, include_archived=True)
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["group/project1"])

        assert archived == []
        assert scheduled == []

    def test__scheduled_for_deletion_project__omitted_when_flag_false(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.return_value = project_object(
            "group/project1", marked_for_deletion_on="2026-04-15"
        )

        provider = make_provider(gitlab_mock, configuration_mock, include_scheduled_for_deletion=False)
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["group/project1"])

        assert archived == []
        assert scheduled == ["group/project1"]

    def test__scheduled_for_deletion_project__not_omitted_when_flag_true(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.return_value = project_object(
            "group/project1", marked_for_deletion_on="2026-04-15"
        )

        provider = make_provider(gitlab_mock, configuration_mock, include_scheduled_for_deletion=True)
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["group/project1"])

        assert archived == []
        assert scheduled == []

    def test__both_archived_and_scheduled__in_both_lists_when_flags_false(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.return_value = project_object(
            "group/project1", archived=True, marked_for_deletion_on="2026-04-15"
        )

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=False, include_scheduled_for_deletion=False
        )
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["group/project1"])

        assert archived == ["group/project1"]
        assert scheduled == ["group/project1"]

    def test__archived_project__omitted_under_config_spelling_when_case_differs(self, gitlab_mock, configuration_mock):
        # the omitted list must use the config spelling, as the requested list does too,
        # and omitted entries are subtracted from requested ones by exact string
        gitlab_mock.get_project_by_path_cached.return_value = project_object("group/project1", archived=True)

        provider = make_provider(gitlab_mock, configuration_mock, include_archived=False)
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["Group/Project1"])

        assert archived == ["Group/Project1"]
        assert scheduled == []

    def test__transfer_source_scheduled_for_deletion__omitted_when_flag_false(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.side_effect = [
            GitlabGetError("not found at target path", response_code=404),
            project_object("old_group/project1", marked_for_deletion_on="2026-04-15"),
        ]
        configuration_mock.config = {
            "projects_and_groups": {
                "new_group/project1": {"project": {"transfer_from": "old_group/project1"}},
            }
        }

        provider = make_provider(gitlab_mock, configuration_mock, include_scheduled_for_deletion=False)
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["new_group/project1"])

        assert archived == []
        assert scheduled == ["new_group/project1"]

    def test__transfer_source_scheduled_for_deletion__not_omitted_when_flag_true(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_project_by_path_cached.side_effect = [
            GitlabGetError("not found at target path", response_code=404),
            project_object("old_group/project1", marked_for_deletion_on="2026-04-15"),
        ]
        configuration_mock.config = {
            "projects_and_groups": {
                "new_group/project1": {"project": {"transfer_from": "old_group/project1"}},
            }
        }

        provider = make_provider(gitlab_mock, configuration_mock, include_scheduled_for_deletion=True)
        archived, scheduled = provider._verify_if_projects_exist_and_get_omitted_projects(["new_group/project1"])

        assert archived == []
        assert scheduled == []


class TestResolveProjectPatterns:
    def test__group_already_effective_with_different_case__is_not_fetched_again(self, gitlab_mock, configuration_mock):
        configuration_mock.get_projects.return_value = ["MyGroup/web-*"]

        provider = make_provider(gitlab_mock, configuration_mock)

        assert provider._resolve_project_patterns(["mygroup"]) == []
        gitlab_mock.get_group_by_path_cached.assert_not_called()
        gitlab_mock.get_projects.assert_not_called()


class TestGetProjects:
    def _make_groups(self, effective):
        groups = Groups()
        groups.add_requested(effective)
        return groups

    def test__scheduled_for_deletion_added_to_omitted_from_groups(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = [
            {"path_with_namespace": "group/project1", "archived": False, "marked_for_deletion_on": None},
            {"path_with_namespace": "group/project2", "archived": False, "marked_for_deletion_on": "2026-04-15"},
        ]
        configuration_mock.get_projects.return_value = []
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=True, include_scheduled_for_deletion=False
        )
        groups = self._make_groups(["group"])

        projects = provider._get_projects("ALL", groups)

        assert "group/project1" in projects.get_effective()
        assert "group/project2" not in projects.get_effective()
        assert projects.get_omitted(OmissionReason.SCHEDULED_FOR_DELETION) == ["group/project2"]

    def test__group_target__config_project_whose_group_differs_in_case_is_not_ignored(
        self, gitlab_mock, configuration_mock
    ):
        gitlab_mock.get_projects.return_value = []
        gitlab_mock.get_project_by_path_cached.return_value = project_object("mygroup/project")
        configuration_mock.get_projects.return_value = ["mygroup/project"]
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(gitlab_mock, configuration_mock)
        groups = self._make_groups(["mygroup"])

        projects = provider._get_projects("MyGroup", groups)

        assert projects.get_effective() == ["mygroup/project"]

    def test__all_defined__config_spelling_differing_in_case_is_not_processed_twice(
        self, gitlab_mock, configuration_mock
    ):
        gitlab_mock.get_projects.return_value = ["group/project1"]
        configuration_mock.get_projects.side_effect = lambda *args: [] if args else ["Group/Project1"]
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(gitlab_mock, configuration_mock)
        groups = self._make_groups(["group"])

        projects = provider._get_projects("ALL_DEFINED", groups)

        assert projects.get_effective() == ["group/project1"]
        gitlab_mock.get_project_by_path_cached.assert_not_called()

    def test__all_defined__pattern_resolving_to_config_project_with_different_case_is_requested_once(
        self, gitlab_mock, configuration_mock
    ):
        gitlab_mock.get_projects.return_value = [
            {"path_with_namespace": "group/web-api", "archived": False, "marked_for_deletion_on": None}
        ]
        gitlab_mock.get_group_by_path_cached.return_value = SimpleNamespace(full_path="group")
        gitlab_mock.get_project_by_path_cached.return_value = project_object("group/web-api")
        configuration_mock.get_projects.side_effect = lambda *args: ["Group/web-*"] if args else ["Group/web-api"]
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(gitlab_mock, configuration_mock)
        groups = self._make_groups([])

        projects = provider._get_projects("ALL_DEFINED", groups)

        assert projects.get_effective() == ["Group/web-api"]

    def test__all_defined__scheduled_for_deletion_from_configuration(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_projects.return_value = []
        gitlab_mock.get_project_by_path_cached.return_value = project_object(
            "group/project1", marked_for_deletion_on="2026-04-15"
        )
        configuration_mock.get_projects.return_value = ["group/project1"]
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(
            gitlab_mock, configuration_mock, include_archived=True, include_scheduled_for_deletion=False
        )
        groups = self._make_groups([])

        projects = provider._get_projects("ALL_DEFINED", groups)

        assert projects.get_omitted(OmissionReason.SCHEDULED_FOR_DELETION) == ["group/project1"]
        assert "group/project1" not in projects.get_effective()

    def test__group_target_with_subgroups_and_recursion__gets_projects_from_the_groups(
        self, gitlab_mock, configuration_mock
    ):
        gitlab_mock.get_group_by_path_cached.return_value = SimpleNamespace(full_path="group")
        gitlab_mock.get_group_descendants.return_value = [{"full_path": "group/sub"}]
        gitlab_mock.get_projects.side_effect = lambda group, **kwargs: {
            "group": ["group/project1", "group/sub/project2"],
            "group/sub": ["group/sub/project2"],
        }[group]
        configuration_mock.is_group_skipped.return_value = False
        configuration_mock.get_projects.return_value = []
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(gitlab_mock, configuration_mock)

        projects = provider.get_projects("group")

        assert projects.get_effective() == ["group/project1", "group/sub/project2"]
        gitlab_mock.get_project_by_path_cached.assert_not_called()

    def test__group_target_with_recursion__config_project_outside_the_groups_is_ignored(
        self, gitlab_mock, configuration_mock
    ):
        gitlab_mock.get_group_by_path_cached.return_value = SimpleNamespace(full_path="group")
        gitlab_mock.get_group_descendants.return_value = [{"full_path": "group/sub"}]
        gitlab_mock.get_projects.return_value = []
        gitlab_mock.get_project_by_path_cached.side_effect = lambda path: project_object(path)
        configuration_mock.is_group_skipped.return_value = False
        configuration_mock.get_projects.return_value = ["group/sub/new_project", "other_group/project"]
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(gitlab_mock, configuration_mock)

        projects = provider.get_projects("group")

        assert projects.get_effective() == ["group/sub/new_project"]

    def test__skipped_group_target__gets_no_projects(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_group_by_path_cached.return_value = SimpleNamespace(full_path="group")
        gitlab_mock.get_group_descendants.return_value = []
        configuration_mock.is_group_skipped.return_value = True
        configuration_mock.get_projects.return_value = ["group/project1"]
        configuration_mock.is_project_skipped.return_value = False

        provider = make_provider(gitlab_mock, configuration_mock)

        projects = provider.get_projects("group")

        assert projects.get_effective() == []
        gitlab_mock.get_projects.assert_not_called()
        gitlab_mock.get_project_by_path_cached.assert_not_called()

    def test__project_target__gets_the_single_project(self, gitlab_mock, configuration_mock):
        gitlab_mock.get_group_by_path_cached.side_effect = GitlabGetError("not found", response_code=404)
        gitlab_mock.get_project_by_path_cached.return_value = project_object("group/project1")

        provider = make_provider(gitlab_mock, configuration_mock)

        projects = provider.get_projects("Group/Project1")

        assert projects.get_effective() == ["group/project1"]
        gitlab_mock.get_projects.assert_not_called()

    @pytest.mark.parametrize("target", ["new_group", "ALL"])
    def test__transfer_destination_with_archived_source__is_omitted(self, gitlab_mock, configuration_mock, target):
        gitlab_mock.get_projects.return_value = []
        gitlab_mock.get_project_by_path_cached.side_effect = lambda path: self._transfer_lookup(
            path, project_object("old_group/project1", archived=True)
        )
        self._configure_transfer(configuration_mock)

        provider = make_provider(gitlab_mock, configuration_mock, include_archived=False)

        projects = provider._get_projects(target, self._make_groups(["new_group"]))

        assert projects.get_effective() == []
        assert projects.get_omitted(OmissionReason.ARCHIVED) == ["new_group/project1"]

    def test__transfer_destination_with_source_scheduled_for_deletion__is_omitted(
        self, gitlab_mock, configuration_mock
    ):
        gitlab_mock.get_projects.return_value = []
        gitlab_mock.get_project_by_path_cached.side_effect = lambda path: self._transfer_lookup(
            path, project_object("old_group/project1", marked_for_deletion_on="2026-04-15")
        )
        self._configure_transfer(configuration_mock)

        provider = make_provider(gitlab_mock, configuration_mock, include_scheduled_for_deletion=False)

        projects = provider._get_projects("new_group", self._make_groups(["new_group"]))

        assert projects.get_effective() == []
        assert projects.get_omitted(OmissionReason.SCHEDULED_FOR_DELETION) == ["new_group/project1"]

    def test__transfer_destination_with_archived_source__is_kept_when_archived_are_included(
        self, gitlab_mock, configuration_mock
    ):
        gitlab_mock.get_projects.return_value = []
        gitlab_mock.get_project_by_path_cached.side_effect = lambda path: self._transfer_lookup(
            path, project_object("old_group/project1", archived=True)
        )
        self._configure_transfer(configuration_mock)

        provider = make_provider(gitlab_mock, configuration_mock, include_archived=True)

        projects = provider._get_projects("new_group", self._make_groups(["new_group"]))

        assert projects.get_effective() == ["new_group/project1"]

    @staticmethod
    def _transfer_lookup(path, source):
        if path == "new_group/project1":
            raise GitlabGetError("not found at target path", response_code=404)
        return source

    @staticmethod
    def _configure_transfer(configuration_mock):
        configuration_mock.get_projects.return_value = ["new_group/project1"]
        configuration_mock.is_project_skipped.return_value = False
        configuration_mock.config = {
            "projects_and_groups": {
                "new_group/project1": {"project": {"transfer_from": "old_group/project1"}},
            }
        }


class TestGetProjectTransferSourceFromConfig:
    def test__empty_projects_and_groups__returns_none(self, gitlab_mock):
        configuration = Configuration(config_string="""
            application:
              settings:
                require_two_factor_authentication: true
            projects_and_groups:
            """)
        provider = make_provider(gitlab_mock, configuration)

        assert provider._get_project_transfer_source_from_config("group/project") is None
