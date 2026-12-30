from logging import debug, info
from typing import Any
from urllib.parse import quote

from gitlab.v4.objects import Group

from gitlabform.gitlab import PythonGitlab
from gitlabform.processors.abstract_processor import AbstractProcessor


class GroupProtectedEnvironmentsProcessor(AbstractProcessor):
    def __init__(self, gitlab: PythonGitlab):
        # A separate section name is required because project config inherits group config:
        # reusing "protected_environments" would also apply it to every project in the group.
        super().__init__("group_protected_environments", gitlab)
        # deploy_access_levels and approval_rules are lists of dicts; compare them ignoring
        # order and keys that GitLab adds (id, description, ...) but the config doesn't set.
        self.custom_diff_analyzers["deploy_access_levels"] = self._access_entries_diff_analyzer
        self.custom_diff_analyzers["approval_rules"] = self._access_entries_diff_analyzer

    @staticmethod
    def _entry_identity(entry: dict[str, Any]):
        if not isinstance(entry, dict):
            return None
        if entry.get("user_id") is not None:
            return "user_id", entry["user_id"]
        if entry.get("group_id") is not None:
            return "group_id", entry["group_id"]
        if entry.get("access_level") is not None:
            return "access_level", entry["access_level"]
        return None

    @classmethod
    def _entry_matches_config(cls, from_gitlab: dict[str, Any], from_local_cfg: dict[str, Any]) -> bool:
        gitlab_identity = cls._entry_identity(from_gitlab)
        local_identity = cls._entry_identity(from_local_cfg)
        # An entry without any identity cannot be matched reliably; treat it as different
        # rather than letting two identity-less entries collapse into each other.
        if gitlab_identity is None or local_identity is None:
            return False
        if gitlab_identity != local_identity:
            return False
        # Compare every key configured locally. A key missing/null in GitLab is a real
        # difference, while keys only present in GitLab are API metadata and are ignored.
        return all(from_gitlab.get(key) == value for key, value in from_local_cfg.items())

    @classmethod
    def _access_entries_diff_analyzer(cls, cfg_key: str, cfg_in_gitlab: list, local_cfg: list) -> bool:
        cfg_in_gitlab = cfg_in_gitlab or []
        local_cfg = local_cfg or []
        if len(cfg_in_gitlab) != len(local_cfg):
            return True

        unmatched_in_gitlab = list(cfg_in_gitlab)
        for from_local_cfg in local_cfg:
            match_index = next(
                (
                    index
                    for index, from_gitlab in enumerate(unmatched_in_gitlab)
                    if cls._entry_matches_config(from_gitlab, from_local_cfg)
                ),
                None,
            )
            if match_index is None:
                debug(f"* An entry in [{cfg_key}] differs:\n" f" GitLab :: {cfg_in_gitlab} != Local :: {local_cfg}")
                return True
            unmatched_in_gitlab.pop(match_index)

        return False

    def _needs_update(self, entity_in_gitlab: dict, entity_in_configuration: dict) -> bool:
        # Unlike the base implementation, a matching custom analyzer must not return early:
        # the same environment can also change required_approval_count or approval_rules.
        keys_only_in_configuration = set(entity_in_configuration) - set(entity_in_gitlab)
        if keys_only_in_configuration:
            return True

        for key in set(entity_in_configuration) & set(entity_in_gitlab):
            if key in self.custom_diff_analyzers:
                if self.custom_diff_analyzers[key](key, entity_in_gitlab[key], entity_in_configuration[key]):
                    return True
            elif entity_in_gitlab[key] != entity_in_configuration[key]:
                debug(
                    f"entity_in_gitlab[{key}] -> {entity_in_gitlab[key]}"
                    f" != entity_in_configuration[{key}] -> {entity_in_configuration[key]}"
                )
                return True

        return False

    def _process_configuration(self, group_name: str, configuration: dict):
        # copy, so that popping "enforce" does not mutate the shared configuration,
        # which is reused when this method is retried
        configured_envs: dict = dict(configuration.get("group_protected_environments") or {})
        enforce = configured_envs.pop("enforce", False)

        group: Group = self.gl.get_group_by_path_cached(group_name)
        existing_envs: list[dict[str, Any]] = self._list_protected_environments(group) or []

        processed_names: set = set()

        for entity_name, env_config in configured_envs.items():
            if not isinstance(env_config, dict):
                continue
            name = env_config.get("name")
            if name is None:
                continue
            matching = next(
                (env for env in existing_envs if isinstance(env, dict) and env.get("name") == name),
                None,
            )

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
                    info(f" * Updating {entity_name} of {self.configuration_name} in {group_name}")
                    self._update_protected_environment(group, name, matching, env_config)
                else:
                    info(f" * {entity_name} of {self.configuration_name} in {group_name}" f" doesn't need an update.")
            else:
                info(f" * Adding {entity_name} of {self.configuration_name} in {group_name}")
                self._create_protected_environment(group, env_config)
            processed_names.add(name)

        if enforce:
            for existing in existing_envs:
                if not isinstance(existing, dict):
                    continue
                existing_name = existing.get("name")
                if existing_name is not None and existing_name not in processed_names:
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

    def _list_protected_environments(self, group: Group) -> list[dict[str, Any]]:
        result = self.gl.http_list(self._api_path(group), get_all=True)
        return list(result) if result is not None else []

    @classmethod
    def _reconcile_access_entries(
        cls, existing_entries: list[dict[str, Any]], desired_entries: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Build the nested-attributes payload for the update endpoint.

        GitLab's update endpoint adds entries without an ``id`` and keeps entries omitted from
        the request, so existing entries that should be replaced or removed must be explicitly
        updated (with their ``id``) or destroyed (with ``id`` and ``_destroy``).
        """
        existing_entries = existing_entries or []
        desired_entries = desired_entries or []
        remaining = {index: entry for index, entry in enumerate(existing_entries) if isinstance(entry, dict)}
        payload: list[dict[str, Any]] = []

        for desired in desired_entries:
            if not isinstance(desired, dict):
                continue
            desired_identity = cls._entry_identity(desired)
            match_index = None
            if desired_identity is not None:
                match_index = next(
                    (index for index, entry in remaining.items() if cls._entry_identity(entry) == desired_identity),
                    None,
                )
            if match_index is None:
                payload.append(dict(desired))
                continue

            existing = remaining.pop(match_index)
            if not cls._entry_matches_config(existing, desired):
                entry = dict(desired)
                if existing.get("id") is not None:
                    entry["id"] = existing["id"]
                payload.append(entry)

        for existing in remaining.values():
            if isinstance(existing, dict) and existing.get("id") is not None:
                payload.append({"id": existing["id"], "_destroy": True})

        return payload

    def _update_protected_environment(
        self, group: Group, name: str, existing: dict[str, Any], env_config: dict
    ) -> None:
        # "name" is part of the URL path and is not an update attribute
        payload = {key: value for key, value in env_config.items() if key != "name"}
        for key in ("deploy_access_levels", "approval_rules"):
            if key in payload:
                reconciled = self._reconcile_access_entries(existing.get(key) or [], payload[key])
                if reconciled:
                    payload[key] = reconciled
                else:
                    del payload[key]
        self.gl.http_put(self._api_path(group, name), post_data=payload)

    def _create_protected_environment(self, group: Group, env_config: dict) -> None:
        self.gl.http_post(self._api_path(group), post_data=env_config)

    def _delete_protected_environment(self, group: Group, name: str) -> None:
        self.gl.http_delete(self._api_path(group, name))
