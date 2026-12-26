import pytest
import requests
from gitlab import GitlabGetError, GitlabListError, GitlabParsingError

from gitlabform.gitlab.python_gitlab import PythonGitlab
from unittest.mock import MagicMock, patch


class TestPythonGitlab:

    @staticmethod
    def _group(full_path: str) -> MagicMock:
        group = MagicMock()
        group.full_path = full_path
        group.asdict.return_value = {"full_path": full_path}
        return group

    @staticmethod
    def _project(path_with_namespace: str) -> MagicMock:
        project = MagicMock()
        project.path_with_namespace = path_with_namespace
        project.asdict.return_value = {"path_with_namespace": path_with_namespace}
        return project

    # ------------------------------------------------------- groups & projects

    def test_get_group_paths_as_admin_gets_all_available(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab._is_admin = MagicMock(return_value=True)
        python_gitlab.groups.list = MagicMock(return_value=[self._group("b"), self._group("a")])

        assert python_gitlab.get_group_paths() == ["a", "b"]
        python_gitlab.groups.list.assert_called_once_with(get_all=True, all_available=True)

    def test_get_group_paths_as_non_admin_requires_reporter_access(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab._is_admin = MagicMock(return_value=False)
        python_gitlab.groups.list = MagicMock(return_value=[self._group("a")])

        assert python_gitlab.get_group_paths() == ["a"]
        python_gitlab.groups.list.assert_called_once_with(get_all=True, min_access_level=20)

    def test_get_projects_filters_to_group_namespace_and_sorts(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab._is_admin = MagicMock(return_value=False)
        group = MagicMock()
        python_gitlab.groups.get = MagicMock(return_value=group)
        group.projects.list.return_value = [
            self._project("group/b"),
            self._project("group/a"),
            # shared with the group, but in another namespace
            self._project("other/shared"),
        ]

        assert python_gitlab.get_projects("group") == ["group/a", "group/b"]
        group.projects.list.assert_called_once_with(
            get_all=True, include_subgroups=True, archived=False, min_access_level=20
        )

    def test_get_projects_matches_group_namespace_case_insensitively(self):
        # the group may be spelled with a different case in the config than in GitLab
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab._is_admin = MagicMock(return_value=False)
        group = MagicMock()
        python_gitlab.groups.get = MagicMock(return_value=group)
        group.projects.list.return_value = [self._project("group/a")]

        assert python_gitlab.get_projects("GROUP") == ["group/a"]

    def test_get_projects_can_return_whole_project_dicts(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab._is_admin = MagicMock(return_value=False)
        group = MagicMock()
        python_gitlab.groups.get = MagicMock(return_value=group)
        group.projects.list.return_value = [self._project("group/a")]

        assert python_gitlab.get_projects("group", include_archived=True, only_names=False) == [
            {"path_with_namespace": "group/a"}
        ]
        group.projects.list.assert_called_once_with(get_all=True, include_subgroups=True, min_access_level=20)

    def test_get_projects_returns_empty_list_when_group_not_found(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab._is_admin = MagicMock(return_value=False)
        group = MagicMock()
        python_gitlab.groups.get = MagicMock(return_value=group)
        group.projects.list.side_effect = GitlabListError("404 Not Found", response_code=404)

        assert python_gitlab.get_projects("no/such/group") == []

    def test_get_group_by_path_cached_excludes_projects(self):
        python_gitlab = PythonGitlab(MagicMock())
        group = MagicMock()
        python_gitlab.groups.get = MagicMock(return_value=group)

        assert python_gitlab.get_group_by_path_cached("parent/group") is group
        python_gitlab.groups.get.assert_called_once_with("parent/group", with_projects=False)

    def test_get_member_role_id_cached_gets_role_id_from_roles_in_group_on_saas(self):
        group_name = "Test"
        role_name = "custom_role"
        member_role_id = "1"

        python_gitlab = PythonGitlab(MagicMock())
        # Don't make a real GraphQl call
        python_gitlab._get_member_roles_from_group_cached = MagicMock(
            return_value=[dict(id=member_role_id, name=role_name)]
        )

        # Return we are in GitLab SaaS
        python_gitlab._is_gitlab_saas = MagicMock(return_value=True)

        role_id = python_gitlab.get_member_role_id_cached(role_name, group_name)

        python_gitlab._get_member_roles_from_group_cached.assert_called_with(group_name)
        assert role_id == int(member_role_id)

    def test_get_member_role_id_cached_gets_role_id_from_roles_on_instance_on_self_hosted(
        self,
    ):
        group_name = "Test"
        role_name = "custom_role_two"
        member_role_id = "5"

        python_gitlab = PythonGitlab(MagicMock())
        # Don't make a real GraphQl call
        python_gitlab._get_member_roles_from_instance_cached = MagicMock(
            return_value=[dict(id=member_role_id, name=role_name)]
        )

        # Return we are in GitLab SaaS
        python_gitlab._is_gitlab_saas = MagicMock(return_value=False)

        role_id = python_gitlab.get_member_role_id_cached(role_name, group_name)

        python_gitlab._get_member_roles_from_instance_cached.assert_called()
        assert role_id == int(member_role_id)

    def test_convert_result_to_member_roles_removes_GitlabGraphQl_specific_prefix_from_member_role_id(
        self,
    ):
        role_name = "custom_role"
        member_role_id = "1"

        member_role_id_prefix = "gid://gitlab/MemberRole/"

        member_role_nodes = [dict(id=f"{member_role_id_prefix}{member_role_id}", name=role_name)]

        python_gitlab = PythonGitlab(MagicMock())

        member_roles = python_gitlab._convert_result_to_member_roles(member_role_nodes)

        expected = [dict(id=member_role_id, name=role_name)]
        assert member_roles == expected

    # ------------------------------------------------------------- server info

    def test_is_version_at_least_strips_the_edition_suffix(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab.http_get = MagicMock(
            return_value={"version": "18.2.1-ee", "revision": "abc123", "enterprise": True}
        )

        assert python_gitlab.is_version_at_least("18.2.1")
        assert python_gitlab.is_version_at_least("16")
        assert not python_gitlab.is_version_at_least("18.3")
        assert python_gitlab.is_version_less_than("19")
        # the version info is fetched once and cached
        python_gitlab.http_get.assert_called_once()
        assert python_gitlab.http_get.call_args.args == ("/version",)

    def test_enterprise_flag_comes_from_the_version_endpoint(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab.http_get = MagicMock(
            return_value={"version": "18.2.1", "revision": "abc123", "enterprise": False}
        )

        assert python_gitlab.enterprise is False

    def test_get_user_id_raises_when_the_user_does_not_exist(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab.users.list = MagicMock(return_value=[])

        with pytest.raises(GitlabGetError):
            python_gitlab.get_user_id("ghost")

    def test_get_group_id_reports_a_missing_group_by_name(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab.groups.get = MagicMock(side_effect=GitlabGetError("404 Group Not Found", 404))

        with pytest.raises(GitlabGetError) as e:
            python_gitlab.get_group_id("my/typo-group")

        assert e.value.response_code == 404
        assert "my/typo-group" in e.value.error_message

    def test_get_group_id_reraises_other_errors_unchanged(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab.groups.get = MagicMock(side_effect=GitlabGetError("403 Forbidden", 403))

        with pytest.raises(GitlabGetError) as e:
            python_gitlab.get_group_id("a_group")

        assert e.value.response_code == 403

    # ------------------------------------------------------------------ retries

    @patch("gitlab.Gitlab.http_request")
    def test_configured_max_retries_is_applied_to_every_request(self, mock_http_request):
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com", max_retries=0)

        python_gitlab.http_get("/version")

        assert mock_http_request.call_args.kwargs["max_retries"] == 0

    @patch("gitlab.Gitlab.http_request")
    def test_python_gitlab_default_is_kept_without_max_retries(self, mock_http_request):
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com")

        python_gitlab.http_get("/version")

        assert "max_retries" not in mock_http_request.call_args.kwargs

    # ------------------------------------------------------------------ caching

    def test_clear_entity_caches_makes_the_next_lookups_fetch_again(self):
        python_gitlab = PythonGitlab(MagicMock())
        python_gitlab.projects.get = MagicMock(return_value=self._project("g/p"))
        python_gitlab.groups.get = MagicMock(return_value=self._group("g"))

        python_gitlab.get_project_by_path_cached("g/p")
        python_gitlab.get_project_by_path_cached("g/p")
        python_gitlab.get_group_by_path_cached("g")
        python_gitlab.get_group_by_path_cached("g")
        assert python_gitlab.projects.get.call_count == 1
        assert python_gitlab.groups.get.call_count == 1

        python_gitlab.clear_entity_caches()
        python_gitlab.get_project_by_path_cached("g/p")
        python_gitlab.get_group_by_path_cached("g")
        assert python_gitlab.projects.get.call_count == 2
        assert python_gitlab.groups.get.call_count == 2

    def test_a_non_json_version_response_is_not_a_gitlab_connection(self):
        # f.e. when the URL points at an SSO login page that answers with HTML and a 200
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com")
        python_gitlab.http_get = MagicMock(return_value=MagicMock(name="raw requests.Response"))

        with pytest.raises(GitlabParsingError):
            python_gitlab.log_connection_details()

    @patch("gitlab.Gitlab.http_request")
    def test_configured_obey_rate_limit_is_applied_to_every_request(self, mock_http_request):
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com", obey_rate_limit=False)

        python_gitlab.http_get("/version")

        assert mock_http_request.call_args.kwargs["obey_rate_limit"] is False

    @patch("gitlab.Gitlab.http_request")
    def test_connection_check_fails_fast_by_default(self, mock_http_request):
        mock_http_request.side_effect = GitlabParsingError("stop")
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com")

        with pytest.raises(GitlabParsingError):
            python_gitlab.log_connection_details()

        assert mock_http_request.call_args.kwargs["max_retries"] == 3

    @patch("gitlab.Gitlab.http_request")
    def test_connection_check_uses_the_configured_max_retries(self, mock_http_request):
        mock_http_request.side_effect = GitlabParsingError("stop")
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com", max_retries=0)

        with pytest.raises(GitlabParsingError):
            python_gitlab.log_connection_details()

        assert mock_http_request.call_args.kwargs["max_retries"] == 0

    # ---------------------------------------------------------- authentication

    @staticmethod
    def _headers_sent_by(python_gitlab: PythonGitlab) -> requests.structures.CaseInsensitiveDict:
        response = requests.Response()
        response.status_code = 200
        response._content = b"{}"
        response.headers["Content-Type"] = "application/json"
        with patch.object(python_gitlab.session, "send", return_value=response) as send:
            python_gitlab.http_get("/version")
        return send.call_args.args[0].headers

    def test_private_token_is_sent_in_both_headers(self):
        # so that OAuth2 access tokens work too, which GitLab only accepts as a Bearer token
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com", private_token="secret")

        headers = self._headers_sent_by(python_gitlab)

        assert headers["PRIVATE-TOKEN"] == "secret"
        assert headers["Authorization"] == "Bearer secret"

    def test_other_kinds_of_authentication_are_left_to_python_gitlab(self):
        python_gitlab = PythonGitlab(MagicMock(), url="https://gitlab.example.com", job_token="job")

        headers = self._headers_sent_by(python_gitlab)

        assert headers["JOB-TOKEN"] == "job"
        assert "PRIVATE-TOKEN" not in headers
        assert "Authorization" not in headers
