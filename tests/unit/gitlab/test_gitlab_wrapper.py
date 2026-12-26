import os

import pytest
import requests
from unittest.mock import MagicMock, patch

from gitlabform.gitlab import GitlabWrapper


def configuration_with(gitlab_section: dict) -> MagicMock:
    configuration = MagicMock()
    configuration.get.return_value = gitlab_section
    return configuration


class TestGitlabWrapperClientKwargs:
    """
    Tests for GitlabWrapper kwargs filtering.
    Ensures that only valid parameters are passed to python-gitlab's Gitlab client
    and GraphQL client, preventing TypeError from unsupported kwargs.
    """

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_max_retries_passed_to_gitlab_client(self, mock_python_gitlab, mock_graphql):
        """Test that max_retries is passed to PythonGitlab, which applies it to every request"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "max_retries": 5,
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs
        assert call_kwargs["max_retries"] == 5

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_max_retries_passed_to_graphql_client(self, mock_python_gitlab, mock_graphql):
        """Test that max_retries IS passed to GraphQL client"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "max_retries": 5,
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_graphql.call_args.kwargs
        assert call_kwargs["max_retries"] == 5

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_only_valid_gitlab_client_params_passed(self, mock_python_gitlab, mock_graphql):
        """Test that only valid Gitlab client parameters are passed"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "ssl_verify": True,
                "timeout": 10,
                "fetch_schema_from_transport": True,  # GraphQL only
                "some_unknown_param": "value",  # Should be filtered out
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs

        # Valid params should be present
        assert call_kwargs["url"] == "https://gitlab.example.com"
        assert call_kwargs["private_token"] == "test-token"
        assert call_kwargs["ssl_verify"] is True
        assert call_kwargs["timeout"] == 10

        # Invalid params should NOT be present
        assert "fetch_schema_from_transport" not in call_kwargs
        assert "some_unknown_param" not in call_kwargs

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_api_version_in_the_config_is_ignored(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with(
            {"url": "https://gitlab.example.com", "token": "test-token", "api_version": "3"}
        )

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["api_version"] == "4"

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_config_keys_named_like_internal_params_are_not_passed(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with(
            {"url": "https://gitlab.example.com", "token": "test-token", "graphql": "x", "kwargs": "y"}
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs
        assert call_kwargs["graphql"] is mock_graphql.return_value
        assert "kwargs" not in call_kwargs

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_graphql_params_passed_correctly(self, mock_python_gitlab, mock_graphql):
        """Test that GraphQL-specific parameters are passed to GraphQL client"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "max_retries": 5,
                "obey_rate_limit": False,
                "retry_transient_errors": True,
                "timeout": 30,
                "ssl_verify": False,
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_graphql.call_args.kwargs

        assert call_kwargs["max_retries"] == 5
        assert call_kwargs["obey_rate_limit"] is False
        assert call_kwargs["retry_transient_errors"] is True
        assert call_kwargs["timeout"] == 30
        assert call_kwargs["ssl_verify"] is False

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_per_page_defaults_to_100(self, mock_python_gitlab, mock_graphql):
        """Test that per_page defaults to 100, to need fewer requests for paginated lists"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs
        assert call_kwargs["per_page"] == 100

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_per_page_can_be_overridden(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "per_page": 50,
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs
        assert call_kwargs["per_page"] == 50

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_token_is_passed_as_private_token(self, mock_python_gitlab, mock_graphql):
        """Test that 'token' is passed as 'private_token'"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "my-secret-token",
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs

        assert "token" not in call_kwargs
        assert "oauth_token" not in call_kwargs
        assert call_kwargs["private_token"] == "my-secret-token"

    @patch("gitlabform.gitlab.GraphQL")
    def test_requests_send_the_token_in_both_headers(self, mock_graphql):
        """Test that the real python-gitlab client sends the token as PRIVATE-TOKEN and as Bearer token"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "my-secret-token",
            }
        )
        gl = GitlabWrapper(configuration).get_gitlab()

        request = requests.Request("GET", "https://gitlab.example.com/api/v4/version").prepare()
        request = gl._auth(request)

        assert request.headers["PRIVATE-TOKEN"] == "my-secret-token"
        assert request.headers["Authorization"] == "Bearer my-secret-token"

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_retry_transient_errors_default_true(self, mock_python_gitlab, mock_graphql):
        """Test that retry_transient_errors defaults to True for Gitlab client"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs
        assert call_kwargs["retry_transient_errors"] is True

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_retry_transient_errors_can_be_overridden(self, mock_python_gitlab, mock_graphql):
        """Test that retry_transient_errors can be overridden from config"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "retry_transient_errors": False,
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs
        assert call_kwargs["retry_transient_errors"] is False

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_graphql_url_and_token_passed(self, mock_python_gitlab, mock_graphql):
        """Test that URL and token are passed to GraphQL client"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
            }
        )

        _ = GitlabWrapper(configuration)

        mock_graphql.assert_called_once()
        call_args = mock_graphql.call_args
        assert call_args.kwargs["url"] == "https://gitlab.example.com"
        assert call_args.kwargs["token"] == "test-token"


class TestGitlabWrapperRetryConfiguration:
    """
    Retries are done by python-gitlab itself: for 429 (respecting Retry-After) always,
    and for 5xx and connection errors when retry_transient_errors is enabled.
    """

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_python_gitlab_defaults_are_used_without_max_retries(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with({"url": "https://gitlab.example.com", "token": "test-token"})

        _ = GitlabWrapper(configuration)

        assert "max_retries" not in mock_python_gitlab.call_args.kwargs
        assert "max_retries" not in mock_graphql.call_args.kwargs
        assert "session" not in mock_python_gitlab.call_args.kwargs

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_backoff_factor_is_ignored_with_a_warning(self, mock_python_gitlab, mock_graphql, caplog):
        configuration = configuration_with(
            {"url": "https://gitlab.example.com", "token": "test-token", "backoff_factor": 0.5}
        )

        with caplog.at_level("WARNING"):
            _ = GitlabWrapper(configuration)

        assert "backoff_factor" in caplog.text
        assert "backoff_factor" not in mock_python_gitlab.call_args.kwargs

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_obey_rate_limit_is_passed_to_both_clients(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with(
            {"url": "https://gitlab.example.com", "token": "test-token", "obey_rate_limit": False}
        )

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["obey_rate_limit"] is False
        assert mock_graphql.call_args.kwargs["obey_rate_limit"] is False


class TestGitlabWrapperUrlNormalization:
    """
    Tests for URL normalization.
    Ensures that a trailing slash in the GitLab URL is stripped
    so that API calls never produce a double slash (e.g. https://localhost//api/v4/...).
    """

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_trailing_slash_in_config_is_stripped(self, mock_python_gitlab, mock_graphql):
        """URL with trailing slash provided via config file must be normalized."""
        configuration = configuration_with(
            {
                "url": "https://localhost/",
                "token": "test-token",
            }
        )

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["url"] == "https://localhost"

    @patch.dict(os.environ, {"GITLAB_URL": "https://localhost/", "GITLAB_TOKEN": "test-token"})
    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_trailing_slash_in_env_var_is_stripped(self, mock_python_gitlab, mock_graphql):
        """URL with trailing slash provided via GITLAB_URL env var must be normalized."""
        configuration = configuration_with({})

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["url"] == "https://localhost"

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_url_without_trailing_slash_is_unchanged(self, mock_python_gitlab, mock_graphql):
        """URL without trailing slash must not be modified."""
        configuration = configuration_with(
            {
                "url": "https://localhost",
                "token": "test-token",
            }
        )

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["url"] == "https://localhost"


class TestGitlabWrapperUrlRequired:
    @patch.dict(os.environ, {"GITLAB_URL": "", "GITLAB_TOKEN": ""})
    def test_missing_url_fails_fast(self):
        # without this guard python-gitlab would silently default to https://gitlab.com
        # and send the configured token there
        configuration = configuration_with({"token": "test-token"})

        with pytest.raises(SystemExit):
            GitlabWrapper(configuration)

    def test_url_that_is_empty_after_normalization_fails_fast(self):
        configuration = configuration_with({"url": "/", "token": "test-token"})

        with pytest.raises(SystemExit):
            GitlabWrapper(configuration)


class TestGitlabWrapperHeaders:
    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_user_agent_identifies_gitlabform(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with({"url": "https://gitlab.example.com", "token": "test-token"})

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["user_agent"].startswith("GitLabForm/")

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_graphql_client_also_identifies_as_gitlabform(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with({"url": "https://gitlab.example.com", "token": "test-token"})

        _ = GitlabWrapper(configuration)

        assert mock_graphql.call_args.kwargs["user_agent"].startswith("GitLabForm/")

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_user_agent_from_the_config_wins_for_both_clients(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with(
            {"url": "https://gitlab.example.com", "token": "test-token", "user_agent": "my-agent"}
        )

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["user_agent"] == "my-agent"
        assert mock_graphql.call_args.kwargs["user_agent"] == "my-agent"


class TestGitlabWrapperTokenRequired:
    @patch.dict(os.environ, {"GITLAB_TOKEN": ""})
    def test_missing_token_fails_fast(self):
        configuration = configuration_with({"url": "https://gitlab.example.com"})

        with pytest.raises(SystemExit):
            GitlabWrapper(configuration)

    @patch.dict(os.environ, {"GITLAB_TOKEN": ""})
    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_private_token_alone_is_not_enough(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with({"url": "https://gitlab.example.com", "private_token": "pat"})

        with pytest.raises(SystemExit):
            GitlabWrapper(configuration)

        mock_python_gitlab.assert_not_called()

    @patch.dict(os.environ, {"GITLAB_TOKEN": "env-token"})
    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    def test_token_from_the_env_var_is_used_for_both_clients(self, mock_python_gitlab, mock_graphql):
        configuration = configuration_with({"url": "https://gitlab.example.com"})

        _ = GitlabWrapper(configuration)

        assert mock_python_gitlab.call_args.kwargs["private_token"] == "env-token"
        assert mock_graphql.call_args.kwargs["token"] == "env-token"

    @patch("gitlabform.gitlab.GraphQL")
    def test_another_kind_of_token_next_to_token_is_an_invalid_config(self, mock_graphql):
        # python-gitlab accepts only one kind of token
        configuration = configuration_with({"url": "https://gitlab.example.com", "token": "a", "job_token": "b"})

        with pytest.raises(SystemExit):
            GitlabWrapper(configuration)
