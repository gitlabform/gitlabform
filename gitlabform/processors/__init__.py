from abc import ABC

from logging import info

from typing import List

from gitlabform.configuration import Configuration
from gitlabform.gitlab import PythonGitlab
from gitlabform.output import EffectiveConfigurationFile
from gitlabform.processors.abstract_processor import AbstractProcessor


class AbstractProcessors(ABC):
    def __init__(self, gitlab: PythonGitlab, config: Configuration, strict: bool):
        self.processors: List[AbstractProcessor] = []

    def get_configuration_names(self):
        return [processor.configuration_name for processor in self.processors]

    def process_entity(
        self,
        entity_reference: str,
        configuration: dict,
        dry_run: bool,
        diff_only_changed: bool,
        effective_configuration: EffectiveConfigurationFile,
        only_sections: List[str] | str,
        exclude_sections: List[str],
    ) -> int:
        """
        :return: number of sections that were processed
        """
        processed = 0
        for processor in self.processors:
            if processor.configuration_name not in exclude_sections:
                if only_sections == "all" or processor.configuration_name in only_sections:
                    if processor.process(
                        entity_reference,
                        configuration,
                        dry_run,
                        diff_only_changed,
                        effective_configuration,
                    ):
                        processed += 1
                else:
                    info(f"Skipping section '{processor.configuration_name}' - not in --only-sections list.")
            else:
                info(f"Excluding section '{processor.configuration_name}'.")
        return processed
