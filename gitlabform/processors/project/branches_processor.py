import sys
from copy import deepcopy
from typing import Optional, Any

from logging import info, warning, error, critical
from gitlab import (
    GitlabGetError,
    GitlabDeleteError,
    GitlabOperationError,
)
from gitlab.v4.objects import Project, ProjectProtectedBranch

from gitlabform.constants import EXIT_INVALID_INPUT, EXIT_PROCESSING_ERROR
from gitlabform.gitlab import PythonGitlab
from gitlabform.processors.abstract_processor import AbstractProcessor
from gitlabform.processors.util.branch_protection import BranchProtection
from gitlabform.processors.util.difference_logger import DifferenceLogger


class BranchesProcessor(AbstractProcessor):
    """
    Processor for branch protection settings.

    This processor is complex because GitLab's Protected Branches API uses different
    data structures for Create (POST), Get (GET), and Update (PATCH) operations.

    It implements 'Additive Design' (existing rules are preserved) and
    'Raw Parameter Passing' (arbitrary keys in config are sent to the API).
    """

    def __init__(self, gitlab: PythonGitlab, strict: bool):
        super().__init__("branches", gitlab)
        self.strict = strict

        # Protected Branch API: https://docs.gitlab.com/api/protected_branches/#update-a-protected-branch
        # Behind the scenes gitlab will map "allowed_to_merge" and "merge_access_level" to "merge_access_levels"
        # and the same for unprotect and push access, so we need some custom diff analyzers to validate if the config
        # has actually changed
        self.custom_diff_analyzers["merge_access_levels"] = BranchProtection.naive_access_level_diff_analyzer
        self.custom_diff_analyzers["push_access_levels"] = BranchProtection.naive_access_level_diff_analyzer
        self.custom_diff_analyzers["unprotect_access_levels"] = BranchProtection.naive_access_level_diff_analyzer

    def _print_diff(self, project_and_group: str, entity_config: dict, diff_only_changed: bool):
        """
        Dry-run diff with one row per setting (e.g. 'main.allow_force_push'), comparing GitLab to the config.
        Extra access rules in GitLab are not shown as changes, because applying never removes them.
        """
        project = self.gl.get_project_by_path_cached(project_and_group)
        protected = {branch.name: branch.attributes for branch in project.protectedbranches.list(all=True)}

        branches_config = dict(entity_config)
        branches_config.pop("skip_missing_branch", None)

        current: dict = {}
        desired: dict = {}
        for branch_name, branch_config in branches_config.items():
            is_protected = bool(branch_config.get("protected"))
            wanted: dict = {"protected": is_protected}
            if is_protected:
                config = self.convert_user_and_group_names_to_ids(deepcopy(branch_config))
                wanted.update(BranchProtection.map_config_to_protected_branch_get_data(config))

            existing = {"protected": branch_name in protected, **protected.get(branch_name, {})}
            for key, value in wanted.items():
                row = f"{branch_name}.{key}"
                desired[row] = self._simplify_access_levels(value)
                # Applying is additive, so _needs_update decides if GitLab already satisfies the config.
                if key in existing and not self._needs_update({key: existing[key]}, {key: value}):
                    current[row] = desired[row]
                elif key in existing:
                    current[row] = self._simplify_access_levels(existing[key])

        DifferenceLogger.log_diff(
            f"{self.configuration_name} changes", current, desired, only_changed=diff_only_changed
        )

    @staticmethod
    def _simplify_access_levels(value):
        """Display only: keep the identifying keys of access rules and drop nulls."""
        if not isinstance(value, list):
            return value
        identity_keys = ("access_level", "user_id", "group_id", "deploy_key_id")
        simplified = []
        for item in value:
            if isinstance(item, dict):
                item = {k: v for k, v in item.items() if k in identity_keys and v is not None}
            simplified.append(item)
        return simplified

    def _can_proceed(self, project_or_group: str, configuration: dict):
        branches_config = dict(configuration.get("branches", {}))
        branches_config.pop("skip_missing_branch", None)

        for branch in sorted(branches_config):
            branch_config = branches_config[branch]
            if branch_config.get("protected") is None:
                critical(f"The Protected key is mandatory in branches configuration, fix {branch} YAML config")
                sys.exit(EXIT_INVALID_INPUT)

        return True

    def _process_configuration(self, project_and_group: str, configuration: dict):
        """
        Called from process defined in abstract_processor.py after checking self._can_proceed
        Iterates through all branches defined in the configuration and applies protection rules.
        """

        project: Project = self.gl.get_project_by_path_cached(project_and_group)
        branches_config: dict = dict(configuration["branches"])
        skip_missing_branch_enabled: bool = branches_config.pop("skip_missing_branch", False)

        for branch in sorted(branches_config):
            self.process_branch_protection(project, branch, branches_config[branch], skip_missing_branch_enabled)

    def process_branch_protection(
        self, project: Project, branch_name: str, branch_configuration: dict, skip_if_missing: bool
    ):
        """
        High-level logic for processing branch protection.

        1. Validates branch existence (unless wildcard).
        2. Handles 'protected: false' (unprotecting).
        3. Handles 'protected: true':
            - If not currently protected: Create protection.
            - If protected: Update using PATCH (EE > 15.6) or Unprotect/Reprotect (CE/Old EE).
        4. Skips protection if the branch does not exist and 'skip_if_missing' is enabled.
            - This is only applicable for literal branch names, not wildcards.
        """
        protected_branch: Optional[ProjectProtectedBranch] = None

        # If protected branch name contains a supported wildcard do not try looking it up
        if not self.branch_name_contains_supported_wildcard(branch_name):
            # Check branch we are trying to protect actually exists first.
            # When explicitly requested, skip missing literal branches instead of creating
            # a protection rule for a branch that does not exist yet.
            try:
                project.branches.get(branch_name)
            except GitlabGetError as e:
                if e.response_code != 404:
                    raise

                message = f"Branch '{branch_name}' not found when processing it to be protected/unprotected!"
                if self.strict:
                    critical(message)
                    sys.exit(EXIT_INVALID_INPUT)
                else:
                    warning(message)
                    if skip_if_missing:
                        info(
                            f"Skipping branch protection for '{branch_name}' because the branch does not exist and "
                            "skip_missing_branch is enabled."
                        )
                        return

        try:
            protected_branch = project.protectedbranches.get(branch_name)
        except GitlabGetError:
            message = f"The branch '{branch_name}' is not protected!"
            info(message)

        branch_config: dict = self.convert_user_and_group_names_to_ids(branch_configuration)

        if branch_config.get("protected"):
            if not protected_branch:
                info(f"Creating branch protection for {branch_name}")
                self.protect_branch(project, branch_name, branch_config, False)
                return

            # https://docs.gitlab.com/api/protected_branches/#update-a-protected-branch was only introduced after 15.6
            # for user's on older versions of Gitlab or Community Edition (https://gitlab.com/rluna-gitlab/gitlab-ce/-/work_items/37)
            # We need to unprotect and then reprotect the branch to apply the
            # defined configuration
            if self.gl.is_version_less_than("15.6.0") or (self.gl.enterprise == False):
                self.process_branch_config_gitlab_under_15_6_0_or_ce(
                    branch_config, branch_name, project, protected_branch
                )
                return

            # For later Gitlab versions we dynamically generate the data to send to the update endpoint based on the
            # configured state and the current Gitlab state so do not need to check _needs_update first.

            # Gitlab returns the allowed_to_merge etc. data in a different format from GET endpoint than it takes in
            # the POST (create) or PATCH (update) endpoints
            # GET: https://docs.gitlab.com/api/protected_branches/#get-a-single-protected-branch-or-wildcard-protected-branch
            # POST: https://docs.gitlab.com/api/protected_branches/#protect-repository-branches
            # PATCH: https://docs.gitlab.com/api/protected_branches/#update-a-protected-branch
            # Therefore we first transform the configured YAML into a state matching the gitlab GET endpoint so we can
            # compare states easier to determine what PATCH request we need to send (if any)
            transformed_branch_config = BranchProtection.map_config_to_protected_branch_get_data(branch_config)

            protected_branch_api_patch_data: dict = {}

            # RAW PARAMETER PASSING (Top-Level):
            # Iterate through any top-level flags (e.g., allow_force_push, code_owner_approval_required)
            # and include them in the PATCH request if they differ from the current GitLab state.
            special_list_keys = [
                "merge_access_levels",
                "push_access_levels",
                "unprotect_access_levels",
            ]
            for key, value in transformed_branch_config.items():
                if key not in special_list_keys:
                    # Check if this attribute exists on the GitLab object and needs an update
                    existing_value = getattr(protected_branch, key, None)
                    if existing_value != value:
                        info(f"Creating data to update {key} as necessary")
                        protected_branch_api_patch_data[key] = value

            info("Creating data to update merge_access_levels as necessary")
            merge_access_items_patch_data = BranchProtection.build_patch_request_data(
                transformed_access_levels=transformed_branch_config.get("merge_access_levels"),
                existing_records=tuple(BranchProtection.get_list_attribute(protected_branch, "merge_access_levels")),
            )
            if len(merge_access_items_patch_data) > 0:
                protected_branch_api_patch_data["allowed_to_merge"] = merge_access_items_patch_data

            info("Creating data to update push_access_levels as necessary")
            push_access_items_patch_data = BranchProtection.build_patch_request_data(
                transformed_access_levels=transformed_branch_config.get("push_access_levels"),
                existing_records=tuple(BranchProtection.get_list_attribute(protected_branch, "push_access_levels")),
            )
            if len(push_access_items_patch_data) > 0:
                protected_branch_api_patch_data["allowed_to_push"] = push_access_items_patch_data

            info("Creating data to update unprotect_access_levels as necessary")

            unprotect_access_items_patch_data = BranchProtection.build_patch_request_data(
                transformed_access_levels=transformed_branch_config.get("unprotect_access_levels"),
                existing_records=tuple(
                    BranchProtection.get_list_attribute(protected_branch, "unprotect_access_levels")
                ),
            )

            if len(unprotect_access_items_patch_data) > 0:
                protected_branch_api_patch_data["allowed_to_unprotect"] = unprotect_access_items_patch_data

            if protected_branch_api_patch_data != {}:
                # We have some updates to make
                info(f"Updating protected branch {branch_name} with {protected_branch_api_patch_data}")
                self.protect_branch(project, branch_name, protected_branch_api_patch_data, True)

        elif protected_branch and not branch_config.get("protected"):
            info(f"Removing branch protection for {branch_name}")
            self.unprotect_branch(protected_branch)

    def process_branch_config_gitlab_under_15_6_0_or_ce(self, branch_config, branch_name, project, protected_branch):
        """
        Processes the branches configuration for gitlab version <=15.6.0 or Community Edition,
        where in-place updates (PATCH) are not supported or effective.
        If a change is detected, the branch is unprotected and then reprotected from scratch.
        """

        # Gitlab returns the allowed_to_merge etc data in a different format from GET endpoint than it takes in
        # the POST (create) endpoint
        # GET: https://docs.gitlab.com/api/protected_branches/#get-a-single-protected-branch-or-wildcard-protected-branch
        # POST: https://docs.gitlab.com/api/protected_branches/#protect-repository-branches
        # Therefore we first transform the configured YAML into a state matching the gitlab GET endpoint,
        # before checking if it needs_update
        if self._needs_update(
            protected_branch.attributes, BranchProtection.map_config_to_protected_branch_get_data(branch_config)
        ):
            info(
                f"Gitlab version is less than 15.6.0, so un-protecting and reprotecting branch {branch_name} to apply new config..."
            )
            self.unprotect_branch(protected_branch)

            # Send the untransformed config to the POST endpoint, as GitlabForm YAML structure conforms to the POST inputs
            self.protect_branch(project, branch_name, branch_config, False)

    def protect_branch(self, project: Project, branch_name: str, branch_config: dict, update_only: bool = False):
        """
        Create or update branch protection using given config.
        Raise exception if running in strict mode.

        args:
            project (Project): Gitlab project
            branch_name (str): Name of branch on the project to protect or update protection on
            branch_config (dict): Branch protection configuration to apply
            update_only (bool):
                If True, update branch protection of branch with branch_name,
                If False create a new protected branch with branch_name
        """
        try:
            if update_only:
                project.protectedbranches.update(branch_name, branch_config)
            else:
                project.protectedbranches.create({"name": branch_name, **branch_config})
        except GitlabOperationError as e:
            message = f"Protecting branch '{branch_name}' failed! Error '{e.error_message}"

            if self.strict:
                critical(message)
                sys.exit(EXIT_PROCESSING_ERROR)
            else:
                error(message)

    def unprotect_branch(self, protected_branch: ProjectProtectedBranch):
        """
        Unprotect a branch.
        Raise exception if running in strict mode.
        """
        try:
            # The delete method doesn't delete the actual branch.
            # It only unprotects the branch.
            protected_branch.delete()
        except GitlabDeleteError as e:
            message = f"Branch '{protected_branch.name}' could not be unprotected! Error '{e.error_message}'"
            if self.strict:
                critical(message)
                sys.exit(EXIT_PROCESSING_ERROR)
            else:
                warning(message)

    def convert_user_and_group_names_to_ids(self, branch_config: dict):
        """
        Pre-processor to resolve names to IDs.
        Translates 'user: username' or 'group: name' into 'user_id' or 'group_id' as
        config by replacing them with ids.
        """
        info("Transforming User and Group names in Branch configuration to Ids")

        for key in branch_config:
            if isinstance(branch_config[key], list):
                for item in branch_config[key]:
                    if isinstance(item, dict):
                        if "user" in item:
                            username = item.pop("user")
                            user_id = self.gl.get_user_id_cached(username)
                            if user_id is None:
                                raise GitlabGetError(
                                    f"transform_branch_config - No users found when searching for username {username}",
                                    404,
                                )
                            item["user_id"] = user_id
                        elif "group" in item:
                            item["group_id"] = self.gl.get_group_id(item.pop("group"))

        return branch_config

    @staticmethod
    def branch_name_contains_supported_wildcard(branch):
        """
        Gitlab supports "*" wildcards when protecting branches:
        https://docs.gitlab.com/user/project/repository/branches/protected/#use-wildcard-rules
        """
        return "*" in branch
