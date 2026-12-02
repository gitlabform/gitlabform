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
    def test_max_retries_not_passed_to_gitlab_client(self, mock_python_gitlab, mock_graphql):
        """Test that max_retries is NOT passed to PythonGitlab (would cause TypeError)"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "max_retries": 5,  # This should NOT be passed to PythonGitlab
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs
        assert "max_retries" not in call_kwargs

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
                "max_retries": 5,  # session and GraphQL only
                "obey_rate_limit": True,  # GraphQL only
                "some_unknown_param": "value",  # Should be filtered out
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs

        # Valid params should be present
        assert call_kwargs["url"] == "https://gitlab.example.com"
        assert call_kwargs["oauth_token"] == "test-token"
        assert call_kwargs["ssl_verify"] is True
        assert call_kwargs["timeout"] == 10

        # Invalid params should NOT be present
        assert "max_retries" not in call_kwargs
        assert "obey_rate_limit" not in call_kwargs
        assert "some_unknown_param" not in call_kwargs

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
        """Test that per_page defaults to 100, like the legacy REST layer did"""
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
    def test_token_is_passed_as_oauth_token(self, mock_python_gitlab, mock_graphql):
        """Test that 'token' is passed as 'oauth_token', so it is sent as a Bearer token,
        which GitLab accepts for both personal and OAuth2 access tokens"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "my-secret-token",
            }
        )

        _ = GitlabWrapper(configuration)

        call_kwargs = mock_python_gitlab.call_args.kwargs

        assert "token" not in call_kwargs
        assert "private_token" not in call_kwargs
        assert call_kwargs["oauth_token"] == "my-secret-token"

    @patch("gitlabform.gitlab.GraphQL")
    def test_requests_send_the_token_as_bearer(self, mock_graphql):
        """Test that the real python-gitlab client sends the token in the Authorization header"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "my-secret-token",
            }
        )
        gl = GitlabWrapper(configuration).get_gitlab()

        request = requests.Request("GET", "https://gitlab.example.com/api/v4/version").prepare()
        request = gl._auth(request)

        assert request.headers["Authorization"] == "Bearer my-secret-token"
        assert "PRIVATE-TOKEN" not in request.headers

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
    Tests for the retry configuration of the underlying requests session.
    Ensures that retry settings (max_retries, backoff_factor, retry_transient_errors)
    are correctly applied.
    """

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    @patch("gitlabform.gitlab.Retry")
    def test_default_retry_configuration(self, mock_retry, mock_python_gitlab, mock_graphql):
        """Test that default retry configuration values are applied, including the 429 status code"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
            }
        )

        _ = GitlabWrapper(configuration)

        retry_call_kwargs = mock_retry.call_args.kwargs
        assert retry_call_kwargs["total"] == 3
        assert retry_call_kwargs["backoff_factor"] == pytest.approx(0.25)
        expected_status_forcelist = [429, 500, 502, 503, 504] + list(range(520, 531))
        assert retry_call_kwargs["status_forcelist"] == expected_status_forcelist

    @patch("gitlabform.gitlab.GraphQL")
    @patch("gitlabform.gitlab.PythonGitlab")
    @patch("gitlabform.gitlab.Retry")
    def test_custom_retry_configuration(self, mock_retry, mock_python_gitlab, mock_graphql):
        """Test that custom retry configuration values are applied"""
        configuration = configuration_with(
            {
                "url": "https://gitlab.example.com",
                "token": "test-token",
                "max_retries": 10,
                "backoff_factor": 0.1,
                "retry_transient_errors": False,
            }
        )

        _ = GitlabWrapper(configuration)

        retry_call_kwargs = mock_retry.call_args.kwargs
        assert retry_call_kwargs["total"] == 10
        assert retry_call_kwargs["backoff_factor"] == pytest.approx(0.1)
        assert retry_call_kwargs["status_forcelist"] == []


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
    def test_session_sets_no_token_headers(self, mock_graphql):
        # the auth headers are set by python-gitlab per request, from oauth_token
        configuration = configuration_with({"url": "https://gitlab.example.com", "token": "test-token"})

        gl = GitlabWrapper(configuration).get_gitlab()

        assert "PRIVATE-TOKEN" not in gl.session.headers
        assert "Authorization" not in gl.session.headers
