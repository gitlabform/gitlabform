import enum
import inspect
import os
import sys

from importlib.metadata import version as package_version
from logging import critical
from typing import List

import requests

# noinspection PyPackageRequirements
import urllib3
from requests.adapters import HTTPAdapter

# noinspection PyPackageRequirements
from urllib3.util.retry import Retry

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
    # Other config keys (like max_retries) are used for the session retries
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
            "max_retries": 3,
            "backoff_factor": 0.25,
            "retry_transient_errors": True,
        }
        gitlab_config_from_file = configuration.get("gitlab", {})
        gitlab_config = {**default_gitlab_config, **gitlab_config_from_file}

        if not gitlab_config["url"]:
            # without this python-gitlab would silently default to https://gitlab.com
            # and send the configured token there
            critical(
                "GitLab URL is not set. Set it in the 'gitlab' section of the config file"
                " or in the GITLAB_URL environment variable."
            )
            sys.exit(EXIT_INVALID_INPUT)
        gitlab_config["url"] = gitlab_config["url"].rstrip("/")

        session = self._create_session(gitlab_config)

        graphql_kwargs = {k: v for k, v in gitlab_config.items() if k in self.GRAPHQL_PARAMS}
        graphql = GraphQL(**graphql_kwargs)

        default_gitlab_kwargs = {
            # without this list calls use the server default page size of 20;
            # the legacy REST layer always requested pages of 100
            "per_page": 100,
        }
        renamed_gitlab_kwargs = {
            # Bandit is used for security scanning and it complains about 'private_token' being
            # a hardcoded secret. However, in this case we are just renaming a config key
            # provided by the user to match the parameter name expected by python-gitlab.
            # Hence, we can safely ignore this code security warning here.
            "token": "private_token",  # nosec B105
        }
        extra_gitlab_kwargs = {
            **default_gitlab_kwargs,
            **{
                k: v
                for k, v in gitlab_config.items()
                if k not in renamed_gitlab_kwargs and k in self.GITLAB_CLIENT_PARAMS
            },
            **{renamed_gitlab_kwargs[k]: v for k, v in gitlab_config.items() if k in renamed_gitlab_kwargs},
        }

        self._gitlab: PythonGitlab = PythonGitlab(
            api_version="4",
            graphql=graphql,
            session=session,
            **extra_gitlab_kwargs,
        )

    @staticmethod
    def _create_session(gitlab_config: dict) -> requests.Session:
        session = requests.Session()

        retries_status_forcelist = []
        if gitlab_config["retry_transient_errors"]:
            # 429 Too Many Requests is included to handle rate limiting
            #     Ideally we would like to handle Rate Limiting retrys based on 'Retry-After' header
            #     As done in python-gitlab: https://github.com/python-gitlab/python-gitlab/blob/main/docs/api-usage-advanced.rst#rate-limits
            # 5xx status codes are included to retry after transient server errors
            retries_status_forcelist = [429, 500, 502, 503, 504] + list(range(520, 531))

        retries = Retry(
            total=gitlab_config["max_retries"],
            backoff_factor=gitlab_config["backoff_factor"],
            status_forcelist=retries_status_forcelist,
        )

        session.mount("http://", HTTPAdapter(max_retries=retries))
        session.mount("https://", HTTPAdapter(max_retries=retries))

        session.verify = gitlab_config["ssl_verify"]
        if not gitlab_config["ssl_verify"]:
            urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

        gitlabform_version = package_version("gitlabform")
        requests_version = package_version("requests")
        session.headers.update(
            {
                "private-token": gitlab_config["token"],
                "authorization": f"Bearer {gitlab_config['token']}",
                "user-agent": f"GitLabForm/{gitlabform_version} (python-requests/{requests_version})",
            }
        )

        return session

    def get_gitlab(self) -> PythonGitlab:
        return self._gitlab
