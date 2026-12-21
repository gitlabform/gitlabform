import enum
import inspect
import os
import sys

from importlib.metadata import version as package_version
from logging import critical, warning
from typing import List

# noinspection PyPackageRequirements
import urllib3
from gitlab import Gitlab as GitlabClient, GraphQL

from gitlabform.configuration import Configuration
from gitlabform.constants import EXIT_INVALID_INPUT
from gitlabform.gitlab.python_gitlab import PythonGitlab


@enum.unique
class AccessLevel(enum.IntEnum):
    NO_ACCESS = 0
    MINIMAL = 5  # introduced in GitLab 13.5
    GUEST = 10
    PLANNER = 15  # introduced in GitLab 17.7
    REPORTER = 20
    SECURITY_MANAGER = 25  # introduced in GitLab 18.4
    DEVELOPER = 30
    MAINTAINER = 40
    OWNER = 50  # only for groups
    ADMIN = 60

    @classmethod
    def group_levels(cls) -> List[int]:
        return [level.value for level in AccessLevel if level <= 50]

    @classmethod
    def get_value(cls, name: str) -> int:
        # for the above set of key names this is enough for an effectively fuzzy name matching
        return AccessLevel[name.strip().upper().replace(" ", "_")].value

    @classmethod
    def get_canonical_names(cls) -> List[str]:
        return [level.name.lower().replace("_", " ") for level in AccessLevel]


class GitlabWrapper:
    # Parameters accepted by python-gitlab's Gitlab.__init__
    # Other config keys (like max_retries and obey_rate_limit) are handled separately
    # or passed to specific components like GraphQL
    GITLAB_CLIENT_PARAMS = set(inspect.signature(GitlabClient.__init__).parameters.keys()) - {"self"}

    # Parameters accepted by python-gitlab's GraphQL.__init__
    GRAPHQL_PARAMS = set(inspect.signature(GraphQL.__init__).parameters.keys()) - {"self"}

    def __init__(self, configuration: Configuration):
        default_gitlab_config = {
            "url": os.getenv("GITLAB_URL"),
            "token": os.getenv("GITLAB_TOKEN"),
            "ssl_verify": True,
            "timeout": 10,
            "retry_transient_errors": True,
        }
        gitlab_config_from_file = configuration.get("gitlab", {})
        gitlab_config = {**default_gitlab_config, **gitlab_config_from_file}

        gitlab_config["url"] = (gitlab_config["url"] or "").rstrip("/")
        if not gitlab_config["url"]:
            # without this python-gitlab would silently default to https://gitlab.com
            # and send the configured token there
            critical(
                "GitLab URL is not set. Set it in the 'gitlab' section of the config file"
                " or in the GITLAB_URL environment variable."
            )
            sys.exit(EXIT_INVALID_INPUT)

        if not gitlab_config["token"]:
            critical(
                "GitLab token is not set. Set it in the 'gitlab' section of the config file"
                " or in the GITLAB_TOKEN environment variable."
            )
            sys.exit(EXIT_INVALID_INPUT)

        if not gitlab_config["ssl_verify"]:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        # TODO: remove this warning in 7.0 and mention it in the upgrade doc instead
        if "backoff_factor" in gitlab_config:
            warning(
                "The 'backoff_factor' setting in the 'gitlab' section of the config is no longer used:"
                " python-gitlab uses its own backoff, and the Retry-After header when GitLab sends it."
            )

        # so that GitLab admins can recognize the requests made by GitLabForm
        gitlab_config.setdefault(
            "user_agent",
            f"GitLabForm/{package_version('gitlabform')} (python-gitlab/{package_version('python-gitlab')})",
        )

        graphql = GraphQL(**{k: v for k, v in gitlab_config.items() if k in self.GRAPHQL_PARAMS})

        extra_gitlab_kwargs = {
            # fewer requests for paginated lists than the server default of 20
            "per_page": 100,
            **{k: v for k, v in gitlab_config.items() if k in self.GITLAB_CLIENT_PARAMS},
            # Bandit flags this as a hardcoded secret, but it only renames the config key
            "private_token": gitlab_config["token"],  # nosec B105
        }

        try:
            self._gitlab: PythonGitlab = PythonGitlab(
                api_version="4",
                graphql=graphql,
                max_retries=gitlab_config.get("max_retries"),
                obey_rate_limit=gitlab_config.get("obey_rate_limit"),
                **extra_gitlab_kwargs,
            )
        except ValueError as e:
            # python-gitlab rejects f.e. more than one kind of token
            critical(f"Invalid 'gitlab' section in the config: {e}")
            sys.exit(EXIT_INVALID_INPUT)

    def get_gitlab(self) -> PythonGitlab:
        return self._gitlab
