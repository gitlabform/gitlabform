from logging import error

from gitlab import GitlabGetError

from gitlabform.gitlab import PythonGitlab


def resolve_user_id(gl: PythonGitlab, username: str, context: str | None = None) -> int:
    """Resolve a GitLab username to a user ID using the cached client lookup.

    Raises GitlabGetError(404) after logging an error if the user does not exist.
    """
    user_id = gl.get_user_id_cached(username)
    if user_id is None:
        message = f"Could not find User '{username}' on the Instance"
        if context:
            message = f"{message}, {context}"
        error(message)
        raise GitlabGetError(message, 404)
    return user_id


def resolve_group_id(gl: PythonGitlab, group_path_or_id: str | int, context: str | None = None) -> int:
    """Resolve a GitLab group path or ID to a group ID using the cached client lookup.

    Logs a contextual error and re-raises GitlabGetError if the group cannot be fetched.
    """
    try:
        return gl.get_group_id(group_path_or_id)
    except GitlabGetError:
        if context:
            error(f"Could not find Group '{group_path_or_id}' on the Instance, {context}")
        raise
