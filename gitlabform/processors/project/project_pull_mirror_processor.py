from typing import Any, Dict, Optional
from logging import info, warning

from gitlab.exceptions import GitlabCreateError, GitlabGetError, GitlabUpdateError
from gitlab.v4.objects import Project, ProjectPullMirror
from gitlabform.gitlab import PythonGitlab
from gitlabform.processors.abstract_processor import AbstractProcessor
from gitlabform.processors.util.difference_logger import DifferenceLogger
from gitlabform.processors.util.mirrors import (
    MASK,
    mask_mirror_url_credentials,
    normalize_mirror_url_for_comparison,
    report_mirror_details,
)

GITLABFORM_KEYS = ("delete", "force_update", "force_pull", "print_details")


class ProjectPullMirrorProcessor(AbstractProcessor):
    """
    A processor for the "pull_mirror" configuration section.

    Manages pull mirroring of a project using the dedicated Pull Mirroring API
    (GitLab Premium, 17.6+), which replaces the deprecated way of configuring
    pull mirroring through the project edit API.
    See: https://docs.gitlab.com/api/project_pull_mirroring/

    A project can have only one pull mirror, so the section is a flat map of
    settings. GitLabForm follows the "raw parameter passing" pattern, so any
    parameter supported by the GitLab API can be used here, e.g.:
    url, enabled, auth_user, auth_password, mirror_trigger_builds,
    only_mirror_protected_branches, mirror_overwrites_diverged_branches,
    mirror_branch_regex.

    Additionally, the following GitLabForm-specific keys are supported:
    * delete: (boolean) If true, removes the pull mirror. GitLab has no
      separate state for a removed pull mirror, so this sends "enabled: false",
      but only when the project has a pull mirror.
    * force_update: (boolean) If true, forces an update call even if the config
      looks unchanged (useful for updating credentials, which GitLab masks).
    * force_pull: (boolean) If true, triggers an immediate pull sync.
    * print_details: (boolean) If true, prints the full details of the pull
      mirror found in GitLab after the configuration is applied.

    Configuration example:

    pull_mirror:
      url: "https://username:token@example.com/some/repo.git"
      enabled: true
      only_mirror_protected_branches: false
    """

    def __init__(self, gitlab: PythonGitlab):
        super().__init__("pull_mirror", gitlab)

    def _process_configuration(self, project_and_group: str, configuration: Dict[str, Any]) -> None:
        project: Project = self.gl.get_project_by_path_cached(project_and_group)

        mirror_payload: Dict[str, Any] = (configuration.get("pull_mirror") or {}).copy()

        delete: bool = mirror_payload.pop("delete", False)
        force_update: bool = mirror_payload.pop("force_update", False)
        force_pull: bool = mirror_payload.pop("force_pull", False)
        print_details: bool = mirror_payload.pop("print_details", False)

        if delete:
            self._delete_pull_mirror(project)
        else:
            self._apply_pull_mirror(project, mirror_payload, force_update, force_pull)

        if print_details:
            self._print_details(project, project_and_group)

    def _apply_pull_mirror(
        self,
        project: Project,
        mirror_payload: Dict[str, Any],
        force_update: bool,
        force_pull: bool,
    ) -> None:
        # nothing to apply and no sync requested, e.g. only print_details is set
        if not mirror_payload and not force_pull:
            return

        mirror_in_gitlab: Optional[ProjectPullMirror] = self._get_pull_mirror(project)

        failed_action: Optional[str] = None
        if mirror_payload:
            if mirror_in_gitlab:
                if not self._update_existing_mirror(project, mirror_in_gitlab, mirror_payload, force_update):
                    failed_action = "update"
            else:
                mirror_in_gitlab = self._create_new_mirror(project, mirror_payload)
                if not mirror_in_gitlab:
                    failed_action = "creation"

        if force_pull:
            if failed_action:
                info(f"Skip triggering pull mirror sync, because the pull mirror {failed_action} failed")
            elif not mirror_in_gitlab:
                info("Skip triggering pull mirror sync, because the project has no pull mirror")
            else:
                self._sync_pull_mirror(project)

    def _get_pull_mirror(self, project: Project) -> Optional[ProjectPullMirror]:
        try:
            return project.pull_mirror.get()
        except GitlabGetError as e:
            # GitLab returns 400 "The project is not mirrored" when no pull
            # mirror is configured
            if e.response_code == 404 or (e.response_code == 400 and "not mirrored" in str(e.error_message)):
                return None
            raise

    def _needs_update(self, existing_mirror: Dict[str, Any], config_payload: Dict[str, Any]) -> bool:
        """
        Overrides the base comparison to handle GitLab's URL credential masking
        and the auth attributes, which GitLab never returns and so cannot be
        compared (use force_update to change credentials).
        """
        comparison_payload: Dict[str, Any] = config_payload.copy()
        comparison_payload.pop("auth_user", None)
        comparison_payload.pop("auth_password", None)
        if "url" in comparison_payload:
            comparison_payload["url"] = normalize_mirror_url_for_comparison(comparison_payload["url"])

        existing_mirror_dict = existing_mirror.copy()
        existing_mirror_dict["url"] = normalize_mirror_url_for_comparison(existing_mirror_dict.get("url") or "")

        existing_mirror_dict = self._null_as_false(existing_mirror_dict, comparison_payload)

        return super()._needs_update(existing_mirror_dict, comparison_payload)

    @staticmethod
    def _null_as_false(existing_mirror: Dict[str, Any], config_payload: Dict[str, Any]) -> Dict[str, Any]:
        # GitLab returns null for boolean settings that were never set
        mirror_config_in_gitlab = existing_mirror.copy()
        for key in mirror_config_in_gitlab:
            if mirror_config_in_gitlab[key] is None and config_payload.get(key) is False:
                mirror_config_in_gitlab[key] = False
        return mirror_config_in_gitlab

    def _update_existing_mirror(
        self,
        project: Project,
        mirror_in_gitlab: ProjectPullMirror,
        payload: Dict[str, Any],
        force_update: bool,
    ) -> bool:
        """Returns whether the mirror matches the config: True after a successful
        or unnecessary update, False when the update failed."""
        should_update: bool = force_update or self._needs_update(mirror_in_gitlab.asdict(), payload)

        if should_update:
            if force_update:
                info("Pull mirror settings update is being forced via 'force_update' flag.")

            info("Updating pull mirror with latest config")
            try:
                project.pull_mirror.update(new_data=payload)
                info("Updated pull mirror settings")

                if force_update:
                    info(
                        "!!! REMINDER: 'force_update' was used for the pull mirror. "
                        "Please remove this flag from your configuration to avoid unnecessary API calls in future runs."
                    )
            except GitlabUpdateError as e:
                warning(f"Failed to update pull mirror: {e}")
                return False
        else:
            info("Pull mirror remains unchanged")

        return True

    def _create_new_mirror(self, project: Project, payload: Dict[str, Any]) -> Optional[ProjectPullMirror]:
        info("Creating pull mirror")
        try:
            mirror = project.pull_mirror.create(payload)
            info("Created pull mirror")
            return mirror
        except GitlabCreateError as e:
            warning(f"Failed to create pull mirror: {e}")
            return None

    def _delete_pull_mirror(self, project: Project) -> None:
        if not self._get_pull_mirror(project):
            info("Skip deleting pull mirror, because it doesn't exist")
            return

        info("Deleting pull mirror")
        try:
            # the API has no delete, disabling is how GitLab removes a pull mirror
            project.pull_mirror.update(new_data={"enabled": False})
            info("Deleted pull mirror")
        except GitlabUpdateError as e:
            warning(f"Failed to delete pull mirror: {e}")

    def _sync_pull_mirror(self, project: Project) -> None:
        info("Triggering pull mirror sync")
        try:
            project.pull_mirror.start()
            info("Triggered pull mirror sync")
        except GitlabCreateError as e:
            warning(f"Failed to trigger pull mirror sync: {e}")

    def _print_details(self, project: Project, project_and_group: str) -> None:
        # fetched again to show the final state after all changes
        mirror = self._get_pull_mirror(project)
        if not mirror:
            info("🔍 No pull mirror found for this project.")
            return

        info(f"📋 Final Pull Mirror Report for '{project_and_group}':")
        info("  " + "─" * 30)
        report_mirror_details(mirror)
        info("  " + "─" * 30)

    def _print_diff(self, project_or_project_and_group: str, entity_config, diff_only_changed: bool):
        """Overrides the base diff so that it shows what a real run would do."""
        current = self._get_current_state(project_or_project_and_group)
        desired = self._get_desired_state(entity_config)

        if (entity_config or {}).get("delete"):
            desired = {"enabled": False} if current else {}
        elif current:
            if not (entity_config or {}).get("force_update"):
                desired.pop("auth_user", None)
                desired.pop("auth_password", None)
            current = self._null_as_false(current, desired)
            config_url = (entity_config or {}).get("url")
            if config_url and normalize_mirror_url_for_comparison(config_url) == normalize_mirror_url_for_comparison(
                current.get("url") or ""
            ):
                desired["url"] = current["url"]

        DifferenceLogger.log_diff(
            f"{self.configuration_name} changes",
            current,
            desired,
            only_changed=diff_only_changed,
        )

    def _get_current_state(self, project_and_group: str) -> dict:
        project: Project = self.gl.get_project_by_path_cached(project_and_group)
        mirror = self._get_pull_mirror(project)
        return mirror.asdict() if mirror else {}

    def _get_desired_state(self, entity_config: dict) -> dict:
        # mask the secrets, as the diff is printed; GitLab masks them the same
        # way in the current state
        desired = dict(entity_config or {})
        for key in GITLABFORM_KEYS:
            desired.pop(key, None)
        if desired.get("auth_password"):
            desired["auth_password"] = MASK
        if desired.get("url"):
            desired["url"] = mask_mirror_url_credentials(desired["url"])
        return desired
