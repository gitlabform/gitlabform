from unittest.mock import MagicMock

import pytest
from gitlab import GitlabGetError

from gitlabform.processors.util.principal_lookup import resolve_group_id, resolve_user_id


class TestPrincipalLookup:
    def test_resolve_user_id_returns_id(self):
        gl = MagicMock()
        gl.get_user_id_cached.return_value = 42

        assert resolve_user_id(gl, "alice") == 42
        gl.get_user_id_cached.assert_called_once_with("alice")

    def test_resolve_user_id_raises_404_when_missing(self):
        gl = MagicMock()
        gl.get_user_id_cached.return_value = None

        with pytest.raises(GitlabGetError) as exc_info:
            resolve_user_id(gl, "ghost", context="cannot Protect Tag with them")

        assert exc_info.value.response_code == 404
        assert "ghost" in str(exc_info.value)
        assert "cannot Protect Tag with them" in str(exc_info.value)

    def test_resolve_user_id_raises_404_without_context(self):
        gl = MagicMock()
        gl.get_user_id_cached.return_value = None

        with pytest.raises(GitlabGetError) as exc_info:
            resolve_user_id(gl, "ghost")

        assert exc_info.value.response_code == 404
        assert "ghost" in str(exc_info.value)

    def test_resolve_group_id_returns_id_for_path_and_int(self):
        gl = MagicMock()
        gl.get_group_id.side_effect = [10, 99]

        assert resolve_group_id(gl, "parent/child") == 10
        assert resolve_group_id(gl, 99) == 99

    def test_resolve_group_id_reraises_gitlab_get_error(self):
        gl = MagicMock()
        gl.get_group_id.side_effect = GitlabGetError("404 Not Found", 404)

        with pytest.raises(GitlabGetError):
            resolve_group_id(gl, "missing/group", context="cannot Protect Tag with them")
