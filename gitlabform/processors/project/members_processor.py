import sys
from logging import critical, debug, info, warning, error
from gitlab import GitlabDeleteError
from gitlab.v4.objects import Project, User

from gitlabform.constants import EXIT_INVALID_INPUT
from gitlabform.gitlab import PythonGitlab
from gitlabform.processors.abstract_processor import AbstractProcessor
from gitlabform.util import format_expires_at


class MembersProcessor(AbstractProcessor):
    def __init__(self, gitlab: PythonGitlab):
        super().__init__("members", gitlab)

    def _process_configuration(self, project_and_group: str, configuration: dict):
        keep_bots = configuration.get("members|keep_bots", False)

        enforce_members = configuration.get("members|enforce", False)

        groups = configuration.get("members|groups", {})

        users = configuration.get("members|users", {})

        if not groups and not users and not enforce_members:
            critical(
                "Project members configuration section has to contain"
                " either 'users' or 'groups' non-empty keys"
                " (unless you want to enforce no direct members)."
            )
            sys.exit(EXIT_INVALID_INPUT)

        self._process_groups(project_and_group, groups, enforce_members)
        self._process_users(project_and_group, users, enforce_members, keep_bots)

    def _process_groups(self, project_and_group: str, groups: dict, enforce_members: bool):
        project: Project = self.gl.get_project_by_path_cached(project_and_group)

        if groups:
            info("Processing groups as members...")

            current_groups = self._get_shared_with_groups(project)
            for group in groups:
                info(f"Processing group {group}...")
                expires_at = format_expires_at(groups[group].get("expires_at"))
                access_level = groups[group]["group_access"] if "group_access" in groups[group] else None

                # we only add the group if it doesn't have the correct settings
                common_group_name = group.lower()
                if (
                    common_group_name in current_groups
                    and expires_at == current_groups[common_group_name]["expires_at"]
                    and access_level == current_groups[common_group_name]["group_access_level"]
                ):
                    info(f"Ignoring group '{common_group_name}' as it is already a member")
                    info(f"Current settings for '{common_group_name}' are: {current_groups[common_group_name]}")
                else:
                    info(f"Setting group '{common_group_name}' as a member")

                    # we will remove group access first and then re-add them,
                    # to ensure that the groups have the expected access level
                    if common_group_name in current_groups:
                        group_id = current_groups[common_group_name]["group_id"]
                        self._unshare(project, group_id)
                    else:
                        group_id = self.gl.get_group_id(common_group_name)
                    # access_level can be None when it's not in the config; the API will then reject
                    # the request, like it did with the previous implementation
                    project.share(group_id, access_level, expires_at)  # type: ignore[arg-type]
                    # update the snapshot, so that a second config entry for the same
                    # group spelled with a different case is not shared again
                    snapshot = current_groups.setdefault(
                        common_group_name, {"group_id": group_id, "group_full_path": group}
                    )
                    snapshot.update({"group_access_level": access_level, "expires_at": expires_at})

        if enforce_members:
            current_groups = self._get_shared_with_groups(project)

            groups_in_config = [group_name.lower() for group_name in groups.keys()]
            groups_in_gitlab = current_groups.keys()
            groups_not_in_config = set(groups_in_gitlab) - set(groups_in_config)

            for group_not_in_config in groups_not_in_config:
                info(f"Removing group '{group_not_in_config}' that is not configured to be a member.")
                # the id comes from the shared_with_groups data, so this also works
                # when the token cannot see the group itself
                self._unshare(project, current_groups[group_not_in_config]["group_id"])
        else:
            info("Not enforcing group members.")

    def _get_shared_with_groups(self, project: Project) -> dict:
        # fetch the project fresh instead of using the cached object,
        # because the shared groups are changed within this processor's run.
        # The keys are lowercased because the group names in the config are
        # compared in lowercase too.
        project_info = self.gl.projects.get(project.id)
        return {group["group_full_path"].lower(): group for group in project_info.shared_with_groups}

    def _unshare(self, project: Project, group_id: int) -> None:
        try:
            project.unshare(group_id)
        except GitlabDeleteError as e:
            # 404 means the group is no longer shared with the project, which can
            # happen when it was removed between listing and unsharing
            if e.response_code != 404:
                raise
            debug(f"Group with id {group_id} was not unshared, it was not shared to begin with")

    def _process_users(
        self,
        project_and_group: str,
        users: dict,
        enforce_members: bool,
        keep_bots: bool,
    ):
        project: Project = self.gl.get_project_by_path_cached(project_and_group)

        current_members = self._get_members_from_project(project)

        if users:
            info("Processing users as members...")

            for user in users:
                info(f"Processing user '{user}'...")

                gitlab_user = self.gl.get_user_by_username_cached(user)
                if gitlab_user is None:
                    warning(f"Could not find user '{user}' in Gitlab, skipping...")
                    continue
                user_id = gitlab_user.id

                expires_at = format_expires_at(users[user].get("expires_at"))
                access_level = users[user]["access_level"] if "access_level" in users[user] else None
                member_role_id_or_name = users[user]["member_role"] if "member_role" in users[user] else None
                if member_role_id_or_name:
                    group_name_and_path = project.namespace["full_path"]
                    member_role_id = self.gl.get_member_role_id_cached(member_role_id_or_name, group_name_and_path)
                else:
                    member_role_id = None

                # we only add the user if it doesn't have the correct settings.
                # To make sure that the user hasn't been added in a different
                # case, we enforce that the username is always in lowercase for
                # checks.
                common_username = user.lower()

                if common_username in current_members:
                    current_member = current_members[common_username]
                    if hasattr(current_member, "member_role"):
                        member_role_id_before = current_member.member_role["id"]
                    else:
                        member_role_id_before = None
                    if (
                        expires_at == current_member.expires_at
                        and access_level == current_member.access_level
                        and member_role_id == member_role_id_before
                    ):
                        info(f"Nothing to change for user '{common_username}' - same config now as to set.")
                        info(f"Current settings for '{common_username}' are: {current_members[common_username]}")
                    else:
                        info(
                            f"Editing user '{common_username}' membership to change their access level or expires at",
                        )

                        project_member = project.members.get(id=user_id)
                        project_member.access_level = access_level
                        project_member.member_role_id = member_role_id_before
                        if expires_at:
                            project_member.expires_at = expires_at
                        project_member.save()

                else:
                    info(
                        f"Adding user '{common_username}' who previously was not a member.",
                    )
                    create_data = {
                        "user_id": user_id,
                        "access_level": access_level,
                    }

                    if expires_at:
                        create_data["expires_at"] = expires_at

                    if member_role_id:
                        create_data["member_role_id"] = member_role_id

                    project.members.create(data=create_data)

        if enforce_members:
            info("Enforcing Project members")
            # Enforce that all usernames are lowercase for comparisons.
            users_in_config = [username.lower() for username in users.keys()]
            users_in_gitlab = current_members.keys()
            users_not_in_config = set(users_in_gitlab) - set(users_in_config)
            for user_not_in_config in users_not_in_config:
                info(f"Removing user '{user_not_in_config}' that is not configured to be a member.")
                gl_user: User | None = self.gl.get_user_by_username_cached(user_not_in_config)

                if gl_user is None:
                    # User does not exist an instance level but is for whatever reason present on a Group/Project
                    # We should raise error into Logs but not prevent the rest of GitLabForm from executing
                    # This error is more likely to be prevalent in Dedicated instances; it is unlikely for a User to
                    # be completely deleted from gitlab.com
                    error(
                        f"Could not find User '{user_not_in_config}' on the Instance so can not remove User from "
                        f"Project '{project_and_group}'"
                    )
                    continue

                if keep_bots and gl_user.bot:
                    info(f"Will not remove bot user '{user_not_in_config}' as the 'keep_bots' option is true.")
                    continue

                try:
                    project.members.delete(id=gl_user.id)
                except GitlabDeleteError as delete_error:
                    error(f"Member '{user_not_in_config}' could not be deleted: {delete_error}")
                    raise delete_error
        else:
            info("Not enforcing user members.")

    @staticmethod
    def _get_members_from_project(project):
        # Only get direct members from Python Gitlab (matches previous implementation)
        # https://python-gitlab.readthedocs.io/en/stable/gl_objects/projects.html#id14
        project_members = project.members.list(iterator=True)
        existing_user_names_lower = dict()

        for member in project_members:
            # To make sure that the user hasn't been added in a different
            # case, we enforce that the username is always in lowercase for
            # checks.
            existing_user_names_lower[member.username.lower()] = member

        info(f"Existing project members {existing_user_names_lower}")
        return existing_user_names_lower
