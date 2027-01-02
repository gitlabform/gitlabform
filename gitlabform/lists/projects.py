import sys
from typing import Optional, Tuple
from logging import debug
from logging import critical

from gitlabform.constants import EXIT_INVALID_INPUT
from gitlabform.lists import OmissionReason, Groups, Projects
from gitlabform.lists.groups import GroupsProvider

from gitlab import GitlabGetError
from gitlab.v4.objects import Project

from gitlabform.gitlab import PythonGitlab


class ProjectsProvider(GroupsProvider):
    """
    For a query like "project/group", "group", "group/subgroup", ALL or ALL_DEFINED this
    class gets the effective lists of projects, taking into account skipped projects,
    even when the group and project paths in the config are spelled with a different case.

    Because the projects depend on groups requested, this class inherits GroupsProvider.
    """

    def __init__(
        self,
        gl: PythonGitlab,
        configuration,
        include_archived_projects,
        include_projects_scheduled_for_deletion,
        recurse_subgroups,
    ):
        super().__init__(gl, configuration, recurse_subgroups)
        self.include_archived_projects = include_archived_projects
        self.include_projects_scheduled_for_deletion = include_projects_scheduled_for_deletion

    def get_projects(self, target: str) -> Projects:
        """
        :param target: "project/group", "group", "group/subgroup", ALL or ALL_DEFINED
        :return: Projects
        """

        groups = self.get_groups(target)

        if target not in ["ALL", "ALL_DEFINED"] and not groups.requested:
            # the target is not a group, so it may be a single project
            return self._get_single_project(target)

        return self._get_projects(target, groups)

    def _get_single_project(self, target: str) -> Projects:
        projects = Projects()

        # it may be a single project
        try:
            # GitLab resolves project paths case-insensitively and returns the canonical path
            maybe_project = self.gl.get_project_by_path_cached(target)
            projects.add_requested([maybe_project.path_with_namespace])

        except GitlabGetError as e:
            if e.response_code != 404:
                raise
            debug("Could not find '%s'", target)
            if project_transfer_source := self._get_project_transfer_source_from_config(target):
                if self._find_project_transfer_source_in_gitlab(project_transfer_source):
                    projects.add_requested([target])
                else:
                    critical(
                        f"""Configuration contains project {target} to be transferred from {project_transfer_source}
                            but the source project cannot be found in GitLab!"""
                    )
                    sys.exit(EXIT_INVALID_INPUT)

        return projects

    def _get_projects(self, target: str, groups: Groups) -> Projects:
        projects = Projects()

        # the source of projects are the *effective* requested groups
        (
            projects_from_groups,
            archived_projects_from_groups,
            scheduled_for_deletion_projects_from_groups,
        ) = self._get_all_and_omitted_projects_from_groups(groups.get_effective())
        projects.add_requested(projects_from_groups)
        projects.add_omitted(OmissionReason.ARCHIVED, archived_projects_from_groups)
        projects.add_omitted(OmissionReason.SCHEDULED_FOR_DELETION, scheduled_for_deletion_projects_from_groups)

        projects_from_configuration = self.configuration.get_projects()

        # compare case-insensitively, as the requested projects hold the canonical paths
        # from GitLab while the config may spell them with a different case
        requested_lower = {project.lower() for project in projects.requested}
        projects_from_configuration_not_from_groups = [
            project for project in projects_from_configuration if project.lower() not in requested_lower
        ]

        if target == "ALL_DEFINED":
            # in this case we also need to get the list of projects explicitly
            # defined in the configuration, but we don't need to re-check for
            # being archived or scheduled for deletion projects that we already got from groups

            not_from_groups_lower = {project.lower() for project in projects_from_configuration_not_from_groups}
            for resolved_project in self._resolve_project_patterns(groups.get_effective()):
                if (
                    resolved_project.lower() not in requested_lower
                    and resolved_project.lower() not in not_from_groups_lower
                ):
                    projects_from_configuration_not_from_groups.append(resolved_project)
                    not_from_groups_lower.add(resolved_project.lower())

            (
                archived_projects_from_configuration_not_from_groups,
                scheduled_for_deletion_projects_from_configuration_not_from_groups,
            ) = self._verify_if_projects_exist_and_get_omitted_projects(projects_from_configuration_not_from_groups)

            projects.add_requested(projects_from_configuration_not_from_groups)
            projects.add_omitted(
                OmissionReason.ARCHIVED,
                archived_projects_from_configuration_not_from_groups,
            )
            projects.add_omitted(
                OmissionReason.SCHEDULED_FOR_DELETION,
                scheduled_for_deletion_projects_from_configuration_not_from_groups,
            )
        else:
            # in all other cases, we also need to look for projects in the config
            # that are being transferred to a different namespace
            effective_groups_lower = {group.lower() for group in groups.get_effective()}
            found_projects = []
            for project in projects_from_configuration_not_from_groups:
                # if the target is a group, and the project is not in one of the effective groups
                if target != "ALL" and project.rsplit("/", 1)[0].lower() not in effective_groups_lower:
                    debug(
                        "Ignore project '%s', since it's not in target group '%s",
                        project,
                        target,
                    )
                else:
                    if (maybe_projects := self._get_single_project(project)) and len(
                        maybe_projects.get_effective()
                    ) != 0:
                        found_projects.append(project)

            # these projects did not come from the groups, so they were not checked yet
            # for being archived or scheduled for deletion
            (
                archived_found_projects,
                scheduled_for_deletion_found_projects,
            ) = self._verify_if_projects_exist_and_get_omitted_projects(found_projects)

            projects.add_requested(found_projects)
            projects.add_omitted(OmissionReason.ARCHIVED, archived_found_projects)
            projects.add_omitted(OmissionReason.SCHEDULED_FOR_DELETION, scheduled_for_deletion_found_projects)

        # TODO: consider checking for skipped earlier to avoid making requests for projects that will be skipped anyway
        projects.add_omitted(OmissionReason.SKIPPED, self._get_skipped_projects(projects.get_effective()))

        return projects

    def _verify_if_projects_exist_and_get_omitted_projects(self, projects: list) -> Tuple[list, list]:
        archived = []
        scheduled_for_deletion = []
        for project in projects:
            try:
                project_object = self.gl.get_project_by_path_cached(project)
                # append the project as spelled in the config, not the canonical path,
                # as the requested projects to omit it from use the config spelling too
                if not self.include_archived_projects and project_object.archived:
                    archived.append(project)
                if not self.include_projects_scheduled_for_deletion and getattr(
                    project_object, "marked_for_deletion_on", None
                ):
                    scheduled_for_deletion.append(project)
            except GitlabGetError as e:
                if e.response_code != 404:
                    raise
                debug("Could not find '%s'", project)
                if project_transfer_source := self._get_project_transfer_source_from_config(project):
                    source_project = self._find_project_transfer_source_in_gitlab(project_transfer_source)
                    if source_project:
                        if not self.include_archived_projects and source_project.archived:
                            archived.append(project)
                        if not self.include_projects_scheduled_for_deletion and getattr(
                            source_project, "marked_for_deletion_on", None
                        ):
                            scheduled_for_deletion.append(project)
                    else:
                        critical(
                            f"""Configuration contains project {project} to be transferred from {project_transfer_source}
                                but the source project cannot be found in GitLab!"""
                        )
                        sys.exit(EXIT_INVALID_INPUT)
                else:
                    critical(
                        f"Configuration contains project {project} but it cannot be found in GitLab and it's not a project that is configured to be transferred from elsewhere."
                    )
                    sys.exit(EXIT_INVALID_INPUT)

        return archived, scheduled_for_deletion

    def _get_all_and_omitted_projects_from_groups(self, groups: list) -> Tuple[list, list, list]:
        all = []
        archived = []
        scheduled_for_deletion = []
        for group in groups:
            if self.include_archived_projects and self.include_projects_scheduled_for_deletion:
                all += self.gl.get_projects(group, include_archived=True)
            else:
                project_objects = self.gl.get_projects(group, include_archived=True, only_names=False)
                for project_object in project_objects:
                    project = project_object["path_with_namespace"]
                    all.append(project)
                    if not self.include_archived_projects and project_object["archived"]:
                        archived.append(project)
                    if not self.include_projects_scheduled_for_deletion and project_object.get(
                        "marked_for_deletion_on"
                    ):
                        scheduled_for_deletion.append(project)

        # deduplicate as we may have a group X and its subgroup X/Y in the groups list so the effective projects
        # may occur more than once
        return list(set(all)), list(set(archived)), list(set(scheduled_for_deletion))

    def _get_skipped_projects(self, projects: list) -> list:
        skipped = []
        for project in projects:
            if self.configuration.is_project_skipped(project):
                skipped.append(project)

        return skipped

    def _resolve_project_patterns(self, effective_groups: list) -> list:
        """
        Resolve project patterns from config to concrete project paths.
        Only resolves patterns whose parent group is not already in the effective groups list
        to avoid redundant API calls.
        """
        pattern_projects = []
        effective_groups_lower = {group.lower() for group in effective_groups}
        for pattern in self.configuration.get_projects("project_pattern"):
            pattern_group = pattern.rsplit("/", 1)[0]
            if pattern_group.lower() in effective_groups_lower:
                # projects from this group already fetched through normal means
                continue

            try:
                maybe_group = self.gl.get_group_by_path_cached(pattern_group)
                group_path = maybe_group.full_path
            except GitlabGetError as e:
                if e.response_code != 404:
                    raise
                debug(
                    "Group '%s' for pattern '%s' not found in GitLab, skipping",
                    pattern_group,
                    pattern,
                )
                continue

            # get_projects itself returns an empty list for a non-existent group
            all_project_objects = self.gl.get_projects(group_path, include_archived=True, only_names=False)

            for project_object in all_project_objects:
                path = project_object["path_with_namespace"]
                if self.configuration._match_pattern(pattern, path) and path not in pattern_projects:
                    pattern_projects.append(path)

        return pattern_projects

    def _get_project_transfer_source_from_config(self, project: str) -> Optional[str]:
        try:
            debug(
                "Checking if project '%s' needs to be transferred from elsewhere",
                project,
            )
            project_transfer_source = self.configuration.config["projects_and_groups"][project]["project"][
                "transfer_from"
            ]
            debug(
                "Project '%s' needs to be transferred from '%s'",
                project,
                project_transfer_source,
            )
        except KeyError:
            debug("'%s' is not a project needing to be transferred", project)
            return None

        return project_transfer_source

    def _find_project_transfer_source_in_gitlab(self, project_transfer_source: str) -> Optional[Project]:
        try:
            debug(
                "Checking if project transfer source ('%s') exists in GitLab",
                project_transfer_source,
            )
            maybe_project = self.gl.get_project_by_path_cached(project_transfer_source)
            debug(
                "Project transfer source ('%s') exists",
                project_transfer_source,
            )
        except GitlabGetError as e:
            if e.response_code != 404:
                raise
            debug(
                "Project transfer source ('%s') does not exist",
                project_transfer_source,
            )
            return None

        return maybe_project
