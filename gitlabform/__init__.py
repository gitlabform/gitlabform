import sys
from logging import debug, critical, error, warning, info, log

# Use Rich to make logs have a colorized and formatted output
from rich.logging import RichHandler
from rich.console import Console
from rich.markup import escape

import argparse
import logging
import luddite
from importlib.metadata import version as package_version
import textwrap
import traceback

from packaging import version
from typing import Any, Tuple

from gitlabform.configuration import Configuration
from gitlabform.configuration.core import (
    ConfigFileNotFoundException,
    ConfigInvalidException,
)
from gitlabform.configuration.transform import ConfigurationTransformers
from gitlabform.constants import (
    EXIT_INVALID_INPUT,
    EXIT_PROCESSING_ERROR,
    DIFF_LOG_LEVEL,
    NOTICE_LOG_LEVEL,
)
from gitlab import GitlabError, GitlabGetError
from requests import RequestException

from gitlabform.gitlab import GitlabWrapper
from gitlabform.gitlab.python_gitlab import PythonGitlab
from gitlabform.lists import Entities
from gitlabform.lists.filter import GroupsAndProjectsFilters
from gitlabform.lists.groups import GroupsProvider
from gitlabform.lists.projects import ProjectsProvider
from gitlabform.output import EffectiveConfigurationFile
from gitlabform.processors.application import ApplicationProcessors
from gitlabform.processors.group import GroupProcessors
from gitlabform.processors.project import ProjectProcessors

# Setup rich console to output nicely formatted version information
console = Console()

logging.addLevelName(DIFF_LOG_LEVEL, "DIFF")
logging.addLevelName(NOTICE_LOG_LEVEL, "NOTICE")


class GitLabForm:
    def __init__(
        self,
        include_archived_projects=True,
        include_projects_scheduled_for_deletion=True,
        target=None,
        config_string=None,
        noop=False,
        output_file=None,
        recurse_subgroups=True,
        strict=True,
    ):
        if target and config_string:
            # this mode is basically only for testing

            self.target = target
            self.config_string = config_string
            self.verbose = True
            self.debug = True
            self.strict = strict
            self.start_from = 1
            self.start_from_group = 1
            self.noop = noop
            self.diff_only_changed = False
            self.output_file = output_file
            self.skip_version_check = True
            self.include_archived_projects = include_archived_projects
            self.include_projects_scheduled_for_deletion = include_projects_scheduled_for_deletion
            self.just_show_version = False
            self.terminate_after_error = True
            self.only_sections = "all"
            self.exclude_sections = []
            self.recurse_subgroups = recurse_subgroups
            self.log_level = logging.DEBUG

            self._configure_logging()
        else:
            # normal mode

            (
                self.target,
                self.config,
                self.verbose,
                self.debug,
                self.strict,
                self.start_from,
                self.start_from_group,
                self.noop,
                self.diff_only_changed,
                self.output_file,
                self.skip_version_check,
                self.include_archived_projects,
                self.include_projects_scheduled_for_deletion,
                self.just_show_version,
                self.terminate_after_error,
                self.only_sections,
                self.exclude_sections,
                self.recurse_subgroups,
            ) = self._parse_args()

            if self.debug:
                level = logging.DEBUG
            elif self.verbose:
                level = logging.INFO
            else:
                level = logging.WARNING

            self.log_level = level

            self._configure_logging()

            self._show_version(self.skip_version_check)
            if self.just_show_version:
                sys.exit(0)

            if not self.target:
                critical("target parameter is required.")
                sys.exit(EXIT_INVALID_INPUT)

        self.gl, self.configuration = self._initialize_configuration_and_gitlab()

        self.application_processors = ApplicationProcessors(self.gl, self.configuration, self.strict)
        self.group_processors = GroupProcessors(self.gl, self.configuration, self.strict)
        self.project_processors = ProjectProcessors(self.gl, self.configuration, self.strict, self.log_level)
        self.groups_provider = GroupsProvider(
            self.gl,
            self.configuration,
            self.recurse_subgroups,
        )
        self.projects_provider = ProjectsProvider(
            self.gl,
            self.configuration,
            self.include_archived_projects,
            self.include_projects_scheduled_for_deletion,
            self.recurse_subgroups,
        )

        self.groups_and_projects_filters = GroupsAndProjectsFilters(
            self.configuration, self.group_processors, self.project_processors
        )

    @staticmethod
    def _parse_args() -> Tuple:
        """
        Parses the input command-line arguments.

        :return: a tuple with all the arguments that have been parsed
        """
        parser = argparse.ArgumentParser(
            description=textwrap.dedent(f"""
            🏗 Specialized configuration as a code tool for GitLab projects, groups and more
            using hierarchical configuration written in YAML.

            Exits with code:
              * 0 - on success,
              * {EXIT_INVALID_INPUT} - on invalid input errors (f.e. bad syntax in the config file) ~ "it's your fault". 😅
              * {EXIT_PROCESSING_ERROR} - if there were backend processing errors (f.e. when requests to GitLab fail) ~ "it's not your fault". 😎
            """),
            formatter_class=Formatter,
        )

        parser.add_argument(
            "target",
            nargs="?",
            help='Project name in "group/project" format \n'
            "OR a single group name \n"
            'OR "ALL_DEFINED" to run for all groups and projects defined the config \n'
            'OR "ALL" to run for all projects that you have access to',
        )

        parser.add_argument(
            "-V",
            "--version",
            dest="just_show_version",
            action="store_true",
            help="show version and exit",
        )

        parser.add_argument(
            "-k",
            "--skip-version-check",
            dest="skip_version_check",
            action="store_true",
            help="Skips checking if the latest version is used",
        )

        parser.add_argument("-c", "--config", default="config.yml", help="config file path and filename")

        verbosity_args = parser.add_mutually_exclusive_group()

        verbosity_args.add_argument("-v", "--verbose", action="store_true", help="verbose output")

        verbosity_args.add_argument(
            "-d",
            "--debug",
            action="store_true",
            help="debug output (!!! WARNING !!!: sensitive data and secrets may"
            " be printed in this mode - all the data sent to GitLab API"
            " will be printed in plain-text.)",
        )

        parser.add_argument(
            "-s",
            "--strict",
            action="store_true",
            help="stop on missing branches and tags",
        )

        parser.add_argument(
            "-n",
            "--noop",
            dest="noop",
            action="store_true",
            help="run in no-op (dry run) mode",
        )

        parser.add_argument(
            "-doc",
            "--diff-only-changed",
            dest="diff_only_changed",
            action="store_true",
            help="only show items who's values are changing in the diff.",
        )

        parser.add_argument(
            "-o",
            "--output-file",
            dest="output_file",
            default=None,
            help="name/path of a file to write the effective configs to"
            " (!!! WARNING !!!: if your config contains sensitive data or secrets, then this file will also"
            " contain them.)",
        )

        parser.add_argument(
            "-a",
            "--include-archived-projects",
            dest="include_archived_projects",
            action="store_true",
            help="Includes processing projects that are archived",
        )

        parser.add_argument(
            "--include-projects-scheduled-for-deletion",
            dest="include_projects_scheduled_for_deletion",
            action="store_true",
            help="Includes processing projects that are scheduled for deletion",
        )

        parser.add_argument(
            "-t",
            "--terminate",
            dest="terminate_after_error",
            action="store_true",
            help=f"exit with {EXIT_PROCESSING_ERROR} after the first group/project processing error."
            f" (default: process all the requested groups/projects and skip the failing ones."
            f" At the end, if there were any groups/projects, exit with {EXIT_PROCESSING_ERROR}.)",
        )

        parser.add_argument(
            "-sf",
            "--start-from",
            dest="start_from",
            default=1,
            type=int,
            help="start processing projects from the given one"
            ' (as numbered by "x/y Processing group/project" messages)',
        )

        parser.add_argument(
            "-sfg",
            "--start-from-group",
            dest="start_from_group",
            default=1,
            type=int,
            help="start processing groups from the given one "
            '(as numbered by "x/y Processing group/project" messages)',
        )

        sections_group = parser.add_mutually_exclusive_group()

        sections_group.add_argument(
            "-os",
            "--only-sections",
            dest="only_sections",
            default="all",
            type=str,
            help="process only section with these names (comma-delimited)",
        )

        sections_group.add_argument(
            "-es",
            "--exclude-sections",
            dest="exclude_sections",
            default="none",
            type=str,
            help="exclude sections with these names (comma-delimited). Warning: may result in failure or odd functionality when excluding sections that are dependent on by other sections.",
        )

        parser.add_argument(
            "-r",
            "--recurse-subgroups",
            dest="recurse_subsgroups",
            action="store_true",
            help="include all subgroups recursively. Always true for ALL, ALL_DEFINED",
        )

        args = parser.parse_args()

        if args.only_sections != "all":
            args.only_sections = args.only_sections.split(",")

        if args.exclude_sections != "none":
            args.exclude_sections = args.exclude_sections.split(",")
        else:
            args.exclude_sections = []

        return (
            args.target,
            args.config,
            args.verbose,
            args.debug,
            args.strict,
            args.start_from,
            args.start_from_group,
            args.noop,
            args.diff_only_changed,
            args.output_file,
            args.skip_version_check,
            args.include_archived_projects,
            args.include_projects_scheduled_for_deletion,
            args.just_show_version,
            args.terminate_after_error,
            args.only_sections,
            args.exclude_sections,
            args.recurse_subsgroups,
        )

    def _configure_logging(self) -> None:
        """
        Configures the application output using logging, based on debug and verbose flags:

        * normal mode - logging only WARNING logs
        * verbose mode - logging INFO level and above
        * debug / tests mode - logging DEBUG level and above, along with rich exception tracebacks (may expose secrets)
        """
        rich_tracebacks = False

        if self.log_level == logging.DEBUG:
            rich_tracebacks = True

        logging.basicConfig(
            level=self.log_level,
            format="%(message)s",
            datefmt="[%X]",
            handlers=[RichHandler(rich_tracebacks=rich_tracebacks)],
        )

    def _initialize_configuration_and_gitlab(self) -> Tuple[PythonGitlab, Configuration]:
        """
        Creates the configuration object, which represents the YAML configuration,
        and the PythonGitlab object, which represents the connection to the GitLab API,
        and runs processing the configuration with configuration transformers.

        :return: tuple with PythonGitlab and Configuration objects
        """

        try:
            if hasattr(self, "config_string"):
                configuration = Configuration(config_string=self.config_string)
            else:
                configuration = Configuration(config_path=self.config)

            gl = GitlabWrapper(configuration).get_gitlab()
            gl.log_connection_details()

        except ConfigFileNotFoundException as e:
            critical(f"Config file not found at: {e}")
            sys.exit(EXIT_INVALID_INPUT)
        except ConfigInvalidException as e:
            critical(f"Invalid config:\n{e.underlying}")
            sys.exit(EXIT_INVALID_INPUT)
        except (GitlabError, RequestException) as e:
            critical(f"GitLab test request failed:\n{e}")
            sys.exit(EXIT_INVALID_INPUT)

        try:
            configuration_transformers = ConfigurationTransformers(gl, self.log_level)
            configuration_transformers.transform(configuration)
        except GitlabGetError as e:
            if e.response_code != 404:
                critical(f"Getting the users and groups defined in the config from GitLab failed:\n{e}")
                sys.exit(EXIT_PROCESSING_ERROR)
            # a user or group named in the config could not be found in GitLab
            critical(f"Invalid config:\n{e.error_message}")
            sys.exit(EXIT_INVALID_INPUT)
        except (GitlabError, RequestException) as e:
            critical(f"Getting the users and groups defined in the config from GitLab failed:\n{e}")
            sys.exit(EXIT_PROCESSING_ERROR)

        return gl, configuration

    def run(self) -> None:
        """
        The main method.
        """

        projects, groups = self._get_groups_and_projects(
            self.target,
        )

        group_number = 0
        successful_groups = 0
        failed_groups = {}

        effective_configuration = EffectiveConfigurationFile(self.output_file)

        application_processed = False
        application_configuration = self.configuration.get("application", {})
        if application_configuration:
            application_processed = (
                self.application_processors.process_entity(
                    "",
                    application_configuration,
                    dry_run=self.noop,
                    diff_only_changed=self.diff_only_changed,
                    effective_configuration=effective_configuration,
                    only_sections=self.only_sections,
                    exclude_sections=self.exclude_sections,
                )
                > 0
            )

        for group in groups:
            group_number += 1

            if group_number < self.start_from_group:
                self._info_group_count(
                    "@",
                    group_number,
                    len(groups),
                    "yellow",
                    f"Skipping group {group} as requested to start from {self.start_from_group}...",
                )
                continue

            self.gl.clear_entity_caches()
            group_configuration = self.configuration.get_effective_config_for_group(group)

            effective_configuration.add_placeholder(group)

            self._info_group_count(
                "@",
                group_number,
                len(groups),
                "black",
                f"Processing group: {group}",
            )

            try:
                self.group_processors.process_entity(
                    group,
                    group_configuration,
                    dry_run=self.noop,
                    diff_only_changed=self.diff_only_changed,
                    effective_configuration=effective_configuration,
                    only_sections=self.only_sections,
                    exclude_sections=self.exclude_sections,
                )

                successful_groups += 1

            except Exception as e:
                failed_groups[group_number] = group

                trace = traceback.format_exc()
                message = f"Error occurred while processing group {group}, exception:\n\n{e}"

                if self.terminate_after_error:
                    effective_configuration.write_to_file()
                    error(message)
                    debug(trace)
                    sys.exit(EXIT_PROCESSING_ERROR)
                else:
                    warning(message)
                    debug(trace)
            finally:
                debug(f"@ ({group_number}/{len(groups)}) FINISHED Processing group: {group}")

        project_number = 0
        successful_projects = 0
        failed_projects = {}

        for project_and_group in projects:
            project_number += 1

            if project_number < self.start_from:
                self._info_project_count(
                    "*",
                    project_number,
                    len(projects),
                    "yellow",
                    f"Skipping project {project_and_group} as requested to start from {self.start_from}...",
                )
                continue

            self.gl.clear_entity_caches()
            project_configuration = self.configuration.get_effective_config_for_project(project_and_group)

            effective_configuration.add_placeholder(project_and_group)

            self._info_project_count(
                "*",
                project_number,
                len(projects),
                "black",
                f"Processing project: {project_and_group}",
            )

            try:
                self.project_processors.process_entity(
                    project_and_group,
                    project_configuration,
                    dry_run=self.noop,
                    diff_only_changed=self.diff_only_changed,
                    effective_configuration=effective_configuration,
                    only_sections=self.only_sections,
                    exclude_sections=self.exclude_sections,
                )

                successful_projects += 1

            except Exception as e:
                if "Non GET methods are not allowed for moved projects" in str(e):
                    info("Project has been transferred, no need to process original location")
                    continue

                failed_projects[project_number] = project_and_group

                trace = traceback.format_exc()
                message = f"Error occurred while processing project {project_and_group}, exception:\n\n{e}"

                if self.terminate_after_error:
                    effective_configuration.write_to_file()
                    error(message)
                    debug(trace)
                    sys.exit(EXIT_PROCESSING_ERROR)
                else:
                    warning(message)
                    debug(trace)
            finally:
                debug(
                    f"* ({project_number}/{len(projects)})" f" FINISHED Processing project: {project_and_group}",
                )

        effective_configuration.write_to_file()

        self._show_summary(
            groups,
            projects,
            successful_groups,
            successful_projects,
            failed_groups,
            failed_projects,
            application_processed,
        )

    @classmethod
    def _show_version(cls, skip_version_check: bool) -> None:
        """
        Prints the app version and how it relates to the latest stable version
        available at PyPI.

        :param skip_version_check: if True then the comparison to the latest versions is skipped
        """

        local_version = package_version("gitlabform")

        version_text = ""
        # Legacy windows console  cannot support unicode emoji rendering via Rich
        if not console.legacy_windows:
            version_text = "🏗 "
        version_text += f"GitLabForm version: [bold blue]{local_version}[/]"

        if skip_version_check:
            # just print version in use
            console.print(version_text)
        else:
            try:
                latest_version = luddite.get_version_pypi("gitlabform")
            except Exception as e:
                # end the line with current version
                print()
                error(f"Checking latest version failed:\n{e}")
                return

            latest_stable_text = f"(the latest stable is {latest_version})"

            if local_version == latest_version:
                version_info = "= the latest stable"
                # Legacy windows console  cannot support unicode emoji rendering via Rich
                if not console.legacy_windows:
                    version_info = f"{version_info} ☺️"
            elif version.parse(local_version) < version.parse(latest_version):
                version_info = f"= outdated, please update"
                if not console.legacy_windows:
                    version_info = f"{version_info} 😔"
                version_info = f"{version_info}! {latest_stable_text}"
            else:
                version_info = f"= pre-release: "
                if not console.legacy_windows:
                    version_info = f"{version_info} 🤩"
                version_info = f"{version_info} {latest_stable_text}"

            # complete the line with a line ending
            console.print(f"{version_text} {version_info}")

    def _get_groups_and_projects(
        self,
        target: str,
    ) -> Tuple[list, list]:
        """
        Gets the list of groups and projects to apply the configuration to, based on the provided 'target' parameter
        and prints out the output header based on that.

        :param target: what the configuration should be applied to
        :return: a tuple of lists of effective projects and effective groups
        """

        if self.noop:
            info("Running in dry-run mode...")

        if target == "ALL":
            info(">>> Getting ALL groups and projects that I have permission to modify...")
        elif target == "ALL_DEFINED":
            info(">>> Getting ALL groups and projects DEFINED in the configuration...")
        else:
            info(">>> Getting requested groups or projects...")

        groups = self.groups_provider.get_groups(target)
        projects = self.projects_provider.get_projects(target)

        no_groups_or_projects = len(groups.get_effective()) == 0 and len(projects.get_effective()) == 0
        has_application_config = target in ["ALL", "ALL_DEFINED"] and bool(self.configuration.get("application", {}))
        if no_groups_or_projects and not has_application_config:
            if target == "ALL":
                error_message = "GitLab has no projects and groups!"
            elif target == "ALL_DEFINED":
                error_message = "Configuration does not have any groups or projects defined!"
            else:
                error_message = f"Project or group {target} cannot be found in GitLab!"
            critical(error_message)
            sys.exit(EXIT_INVALID_INPUT)

        self.groups_and_projects_filters.filter(groups, projects)

        self._show_input_entities(groups)
        self._show_input_entities(projects)

        return projects.get_effective(), groups.get_effective()

    @classmethod
    def _show_input_entities(cls, entities: Entities) -> None:
        """
        Prints out the groups or projects that will be processed.

        :param entities: groups or projects
        """
        log(NOTICE_LOG_LEVEL, f"# of {entities.name} to process: {len(entities.get_effective())}")

        entities_omitted = ""
        entities_verbose = f"{entities.name}: {entities.get_effective()}"
        if entities.any_omitted():
            entities_omitted += f"(# of omitted {entities.name} -"
            first = True
            for reason in entities.omitted:
                if len(entities.omitted[reason]) > 0:
                    if not first:
                        entities_omitted += ","
                    entities_omitted += f" {reason.value}: {len(entities.omitted[reason])}"
                    entities_verbose += f"\nomitted {entities.name} - {reason.value}: {entities.get_omitted(reason)}"
                    first = False
            entities_omitted += ")"

        if entities_omitted:
            info(entities_omitted)

        info(entities_verbose)

    @classmethod
    def _show_summary(
        cls,
        effective_groups: list,
        effective_projects: list,
        successful_groups: int,
        successful_projects: int,
        failed_groups: dict,
        failed_projects: dict,
        application_processed: bool = False,
    ):
        """
        Prints out the summary after processing has ended with the info of what was done and what failed.

        :param effective_groups: list of effective groups that the run was done on
        :param effective_projects: list of effective projects that the run was done on
        :param successful_groups: number of successfully processed groups
        :param successful_projects: number of successfully processed projects
        :param failed_groups: a dict with failed groups, where keys are their numbers in the processing order
        :param failed_projects: a dict with failed projects, where keys are their numbers in the processing order
        :param application_processed: if the application settings were processed
        """

        if len(effective_groups) > 0 or len(effective_projects) > 0:
            log(NOTICE_LOG_LEVEL, f"# of groups processed successfully: {successful_groups}")
            log(NOTICE_LOG_LEVEL, f"# of projects processed successfully: {successful_projects}")

        if len(failed_groups) > 0:
            log(
                NOTICE_LOG_LEVEL,
                f"[red]# of groups failed: {len(failed_groups)}[/]",
                extra={"markup": True},
            )
            for group_number in failed_groups.keys():
                log(
                    NOTICE_LOG_LEVEL,
                    f"[red]Failed group {group_number}: {escape(str(failed_groups[group_number]))}[/]",
                    extra={"markup": True},
                )
        if len(failed_projects) > 0:
            log(
                NOTICE_LOG_LEVEL,
                f"[red]# of projects failed: {len(failed_projects)}[/]",
                extra={"markup": True},
            )
            for project_number in failed_projects.keys():
                log(
                    NOTICE_LOG_LEVEL,
                    f"[red]Failed project {project_number}: {escape(str(failed_projects[project_number]))}[/]",
                    extra={"markup": True},
                )

        if len(failed_groups) > 0 or len(failed_projects) > 0:
            sys.exit(EXIT_PROCESSING_ERROR)
        elif successful_groups > 0 or successful_projects > 0:
            log(
                NOTICE_LOG_LEVEL,
                "[green]All requested groups/projects processed successfully! :sparkles:[/]",
                extra={"markup": True},
            )
        elif application_processed:
            log(
                NOTICE_LOG_LEVEL,
                "[green]Application settings processed successfully! :sparkles:[/]",
                extra={"markup": True},
            )
        else:
            log(NOTICE_LOG_LEVEL, "[yellow]Nothing to do.[/]", extra={"markup": True})

    @classmethod
    def _info_group_count(cls, prefix, i: int, n: int, second_color: str, second_text: str) -> None:
        cls._info_count("purple", prefix, i, n, second_color, second_text)

    @classmethod
    def _info_project_count(cls, prefix, i: int, n: int, second_color: str, second_text: str) -> None:
        cls._info_count("green", prefix, i, n, second_color, second_text)

    @classmethod
    def _info_count(cls, color: str, prefix, i: int, n: int, second_color: str, second_text: str) -> None:
        num_digits = len(str(n))
        counter_format = f"(%{num_digits}d/%d)"
        counter_str = counter_format % (i, n)
        console.print(f"[bold {color}]{prefix} {counter_str}[/] [{second_color}]{second_text}[/]")


class Formatter(
    argparse.ArgumentDefaultsHelpFormatter,
    argparse.RawTextHelpFormatter,
):
    pass
