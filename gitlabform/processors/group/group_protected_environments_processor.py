from logging import info
from typing import Any, Dict, List
from urllib.parse import quote

from gitlab.v4.objects import Group

from gitlabform.gitlab import PythonGitlab
from gitlabform.processors.abstract_processor import AbstractProcessor


class GroupProtectedEnvironmentsProcessor(AbstractProcessor):
    def __init__(self, gitlab: PythonGitlab):
        super().__init__("protected_environments", gitlab)
        # deploy_access_levels is a list of dicts; compare positionally, ignoring keys
        # that GitLab adds (id, description) but the config doesn't set.
        self.custom_diff_analyzers["deploy_access_levels"] = self.recursive_diff_analyzer

    def _process_configuration(self, group_name: str, configuration: Dict):
        # copy, so that popping "enforce" does not mutate the shared configuration,
        # which is reused when this method is retried
        configured_envs: Dict = dict(configuration.get("protected_environments", {}))
        enforce = configured_envs.pop("enforce", False)

        group: Group = self.gl.get_group_by_path_cached(group_name)
        existing_envs: List[Dict[str, Any]] = self._list_protected_environments(group)

        processed_names: set = set()

        for entity_name, env_config in configured_envs.items():
            name = env_config["name"]
            matching = next((env for env in existing_envs if env.get("name") == name), None)

            if env_config.get("delete", False):
                if matching:
                    info(f"Deleting {entity_name} of {self.configuration_name} in {group_name}")
                    self._delete_protected_environment(group, name)
                else:
                    info(
                        f"Not deleting {entity_name} of {self.configuration_name} in {group_name},"
                        f" because it doesn't exist"
                    )
                processed_names.add(name)
                continue

            # "delete" is a gitlabform control key, not an environment attribute: it must not
            # trigger an update on every run, nor be sent to the API
            env_config = {k: v for k, v in env_config.items() if k != "delete"}

            if matching:
                if self._needs_update(matching, env_config):
                    # GitLab has an update endpoint, but we recreate for consistency with the
                    # project-level processor (and because python-gitlab lacks update support).
                    info(f" * Recreating {entity_name} of {self.configuration_name} in {group_name}")
                    self._delete_protected_environment(group, name)
                    self._create_protected_environment(group, env_config)
                else:
                    info(
                        f" * {entity_name} of {self.configuration_name} in {group_name}"
                        f" doesn't need an update."
                    )
            else:
                info(f" * Adding {entity_name} of {self.configuration_name} in {group_name}")
                self._create_protected_environment(group, env_config)
            processed_names.add(name)

        if enforce:
            for existing in existing_envs:
                existing_name = existing.get("name")
                if existing_name not in processed_names:
                    info(
                        f"Deleting protected environment '{existing_name}' of {self.configuration_name}"
                        f" in {group_name} as it's not in config and enforce is set to true."
                    )
                    self._delete_protected_environment(group, existing_name)

    @staticmethod
    def _api_path(group: Group, name: str | None = None) -> str:
        base = f"/groups/{group.id}/protected_environments"
        if name is None:
            return base
        return f"{base}/{quote(str(name), safe='')}"

    def _list_protected_environments(self, group: Group) -> List[Dict[str, Any]]:
        return list(self.gl.http_list(self._api_path(group), get_all=True))

    def _create_protected_environment(self, group: Group, env_config: Dict) -> None:
        self.gl.http_post(self._api_path(group), post_data=env_config)

    def _delete_protected_environment(self, group: Group, name: str) -> None:
        self.gl.http_delete(self._api_path(group, name))
