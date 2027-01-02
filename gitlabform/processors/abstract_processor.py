from abc import ABC, abstractmethod
from logging import debug
from typing import Callable, Optional, Union

import requests
from logging import info

from gitlabform.gitlab import PythonGitlab
from gitlabform.output import EffectiveConfigurationFile
from gitlabform.processors.util.decorators import configuration_to_safe_dict
from gitlabform.processors.util.difference_logger import DifferenceLogger


class AbstractProcessor(ABC):
    def __init__(self, configuration_name: str, gitlab: PythonGitlab):
        self.configuration_name = configuration_name
        self.gl: PythonGitlab = gitlab
        self.custom_diff_analyzers: dict[
            str,
            Callable[[str, list[dict[str, Union[str, int]]], list[dict[str, int]]], bool],
        ] = {}

    @configuration_to_safe_dict
    def process(
        self,
        project_or_project_and_group: str,
        configuration,
        dry_run: bool,
        diff_only_changed: bool,
        effective_configuration: EffectiveConfigurationFile,
    ) -> bool:
        """
        :return: True if the section was processed, False if it was skipped
        """
        if self._section_is_in_config(configuration):
            if configuration.get(f"{self.configuration_name}|skip"):
                info(f"Skipping section '{self.configuration_name}' - explicitly configured to do so.")
                return False
            elif configuration.get("project|archive") and self.configuration_name != "project":
                info(f"Skipping section '{self.configuration_name}' - it is configured to be archived.")
                return False

            if dry_run:
                info(f"Processing section '{self.configuration_name}' in dry-run mode.")
                project_transfer_source = ""
                try:
                    project_transfer_source = configuration["project"]["transfer_from"]
                    info(f"""Project {project_or_project_and_group} is configured to be transferred, 
                        diffing config from transfer source project {project_transfer_source}.""")
                except KeyError:
                    pass

                self._print_diff(
                    project_transfer_source or project_or_project_and_group,
                    configuration.get(self.configuration_name),
                    diff_only_changed=diff_only_changed,
                )
            else:
                info(f"Processing section '{self.configuration_name}'")
                if self._can_proceed(project_or_project_and_group, configuration):
                    self._process_configuration_with_retries(project_or_project_and_group, configuration)

            effective_configuration.add_configuration(
                project_or_project_and_group,
                self.configuration_name,
                configuration.get(self.configuration_name),
            )
            return True
        else:
            info(f"Skipping section '{self.configuration_name}' - not in config.")
            return False

    def _section_is_in_config(self, configuration: dict):
        return self.configuration_name in configuration

    def _process_configuration_with_retries(self, project_or_project_and_group: str, configuration: dict):
        retry = 1
        max_retries = 3

        while True:
            try:
                if retry > 1:
                    info(f"Retrying section '{self.configuration_name}' - {retry}/{max_retries}...")

                self._process_configuration(
                    project_or_project_and_group,
                    configuration,
                )

                return
            except Exception as e:
                if retry > max_retries:
                    raise MaxProcessorRetriesExceeded from e

                if self._should_retry_processor(e):
                    retry += 1
                    continue
                else:
                    raise e

    @staticmethod
    def _should_retry_processor(e: Exception) -> bool:
        # Most possible failures during processing are handled by the request retries in python-gitlab,
        # but in some cases we cannot do that on that level.

        # GitLab could not be reached, which python-gitlab already retried when retry_transient_errors
        # is enabled; when it is disabled, the user asked not to retry these, so don't retry either
        if "Max retries exceeded with url" in str(e):
            return False

        # One case is when a POST request is made and the request is sent, but we got no (or incomplete?) response.
        # Because we don't know if the particular POST request was done under the hood (f.e. an entity was created),
        # we cannot retry just the single request (f.e. if it was created then a retry would either create a duplicate
        # of the entity or fail with an error, if duplicates are not allowed in a given case).

        # Then we need to retry the whole section (f.e. files) for a given entity (f.e. project foo/bar), so the checks
        # for the initial state will re-run (f.e. checking if that entity already exists or not).

        # fmt: off
        if type(e) == requests.exceptions.ConnectionError \
                and "RemoteDisconnected('Remote end closed connection without response')" in str(e):
            return True
        # fmt: on

        return False

    @abstractmethod
    def _process_configuration(self, project_or_project_and_group: str, configuration: dict):
        pass

    def _get_current_state(self, project_or_project_and_group: str) -> Optional[dict]:
        """Fetch the current state from GitLab for the centralized dry-run diff.

        Override in subclasses to enable diffing for their section. Return None (the
        default) to opt out.
        """
        return None

    def _get_desired_state(self, entity_config: dict) -> dict:
        """Return the config side of the diff. Override only when the config needs
        slicing or normalizing so its keys line up with the current state.
        """
        return entity_config

    def _print_diff(self, project_or_project_and_group: str, entity_config, diff_only_changed: bool):
        current = self._get_current_state(project_or_project_and_group)
        if current is None:
            debug(f"Diffing for section '{self.configuration_name}' is not supported yet")
            return

        desired = self._get_desired_state(entity_config)
        DifferenceLogger.log_diff(
            f"{self.configuration_name} changes",
            current,
            desired,
            only_changed=diff_only_changed,
        )

    def _needs_update(
        self,
        entity_in_gitlab: dict,
        entity_in_configuration: dict,
    ):
        # in the configuration we often don't define every key value because we rely on the defaults.
        # that's why GitLab API often returns many more keys than we have in the configuration.

        # so to decide if the entity should be updated:
        # a) we look for ANY settings that are ONLY in configuration,
        # a) we compare the settings that are in both configuration and gitlab,

        keys_only_in_configuration = set(entity_in_configuration.keys()) - set(entity_in_gitlab.keys())
        if len(keys_only_in_configuration) > 0:
            return True

        keys_on_both_sides = set(entity_in_configuration.keys()) & set(entity_in_gitlab.keys())
        for key in keys_on_both_sides:
            if key in self.custom_diff_analyzers:
                if self.custom_diff_analyzers[key](key, entity_in_gitlab[key], entity_in_configuration[key]):
                    return True
                continue

            if entity_in_gitlab[key] != entity_in_configuration[key]:
                debug(
                    f"entity_in_gitlab[{key}] -> {entity_in_gitlab[key]} != entity_in_configuration[{key}] -> {entity_in_configuration[key]}"
                )
                return True

        return False

    @staticmethod
    def recursive_diff_analyzer(cfg_key: str, cfg_in_gitlab: list, local_cfg: list):
        """
        :return: True if the lists are NOT equal, False otherwise
        """
        if len(cfg_in_gitlab) != len(local_cfg):
            return True

        for index in range(len(cfg_in_gitlab)):
            from_gitlab = cfg_in_gitlab[index]
            from_local_cfg = local_cfg[index]

            missing_keys = {
                k for k in (set(from_local_cfg.keys()) - set(from_gitlab.keys())) if from_local_cfg[k] is not None
            }
            if missing_keys:
                debug(f"* Missing key(s) in [{cfg_key}]:\n GitLab :: {from_gitlab} != Local :: {from_local_cfg}")
                return True

            keys_on_both_sides = set(from_gitlab.keys()) & set(from_local_cfg.keys())

            for key in keys_on_both_sides:
                if isinstance(from_gitlab[key], list) and isinstance(from_local_cfg[key], list):
                    if AbstractProcessor.recursive_diff_analyzer(key, from_gitlab[key], from_local_cfg[key]):
                        return True
                    continue

                if from_gitlab[key] != from_local_cfg[key]:
                    debug(f"* A <{key}> in [{cfg_key}] differs:\n GitLab :: {from_gitlab} != Local :: {from_local_cfg}")
                    return True

        return False

    def _can_proceed(self, project_or_group: str, configuration: dict):
        return True


class MaxProcessorRetriesExceeded(Exception):
    pass
