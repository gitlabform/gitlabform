# Pull mirror

This section allows to manage **[pull mirroring](https://docs.gitlab.com/user/project/repository/mirror/pull/)** for projects.

!!! info

    This functionality requires a GitLab Premium (paid) subscription and GitLab 17.6 or later, as it uses the dedicated **[Pull mirroring API](https://docs.gitlab.com/api/project_pull_mirroring/)**. Configuring pull mirroring through the project settings (the `mirror` and `import_url` attributes of the project edit API) is deprecated by GitLab and not supported by GitLabForm.

## Basic use

A project can have only one pull mirror, so the `pull_mirror` section is a flat map of settings. The parameters are described in the **[Pull mirroring API docs](https://docs.gitlab.com/api/project_pull_mirroring/#update-project-pull-mirroring-settings)**.

```yaml
projects_and_groups:
  my-group/my-project:
    pull_mirror:
      url: "https://username:token@example.com/some/repo.git"
      enabled: true
      only_mirror_protected_branches: false
```

!!! note

    A new pull mirror only becomes active when `enabled: true` is set. When `enabled` is left out, GitLab does not mirror the project.

## Authentication and URL formats

GitLab accepts credentials either embedded in the URL (`https://username:token@...`) or as the separate `auth_user` and `auth_password` attributes:

```yaml
projects_and_groups:
  my-group/my-project:
    pull_mirror:
      url: "https://example.com/some/repo.git"
      auth_user: "username"
      auth_password: "token"
      enabled: true
```

GitLab masks credentials in the mirror URL it returns (e.g., `https://*****:*****@...`) and never returns `auth_user`/`auth_password`. Because of this, GitLabForm cannot detect credential changes; use [`force_update`](#force_update) to apply them.

### Limitation

The Pull mirroring API only supports password/token based authentication. Pull mirrors that use **SSH with public key authentication** can only be configured through the GitLab web UI, as the API does not accept the target's SSH host keys nor manage the key pair.

!!! warning

    Also note that due to a GitLab issue, projects with an SSH based pull mirror configured in the UI may fail with `400: {'import_url': ["can't be blank"]}` on **any** project settings update through the API. If you hit this with the `project_settings` section, this is a GitLab bug, not something GitLabForm can work around.

## Removing a pull mirror

GitLab has no separate state for a removed pull mirror, and the API provides no way to delete one. A pull mirror is either enabled, or the project is reported as not mirrored. Disabling a pull mirror is therefore the same as removing it, and GitLab also removes the stored credentials when it is disabled.

Use the [`delete`](#delete) key to remove a pull mirror.

## Special configuration keys

### `delete`

Set this to `true` to remove the pull mirror. GitLabForm then sends `enabled: false` to GitLab, but only when the project has a pull mirror. If it has none, nothing is done, so the result is the same on every run. All other keys in the section, except [`print_details`](#print_details), are ignored when `delete` is set.

```yaml
projects_and_groups:
  my-group/my-project:
    pull_mirror:
      delete: true
```

!!! note

    Setting `enabled: false` yourself has the same effect on an existing pull mirror, but GitLab rejects it for a project that never had one. That is why `delete` is the recommended way.

    To mirror the project again later, apply the full configuration again, including the `url` and credentials.

### `force_pull`

Set this to `true` to request a pull from the remote repository after the configuration is applied. GitLab schedules the pull asynchronously and enforces a minimum interval between such updates ([once every five minutes on GitLab.com](https://docs.gitlab.com/user/project/repository/mirror/#force-an-update), configurable by the administrator on self-managed instances), so workflows that depend on the synchronization having happened should account for that interval.

```yaml
projects_and_groups:
  my-group/my-project:
    pull_mirror:
      url: "https://username:token@example.com/some/repo.git"
      enabled: true
      force_pull: true       # Request a pull after configuration
```

### `force_update`

GitLabForm compares all parameters between the config and what's in GitLab and only updates the mirror when changes are detected. However, GitLabForm cannot detect changes to authentication, as GitLab masks credentials. Set this key to `true` in case credentials need to be changed.

```yaml
projects_and_groups:
  my-group/my-project:
    pull_mirror:
      url: "https://username:new_token@example.com/some/repo.git"
      enabled: true
      force_update: true  # Update the existing mirror with new credentials based on config above
```

!!! tip "Only use when needed"

    Using this key will result in the mirror being updated **always**. For performance reason, remove this configuration if mirror authentication/credential update is not needed. This will avoid unnecessary API calls to GitLab.

### `print_details`

GitLab masks the credentials of a pull mirror, so the synchronization status and the last error are the only way to verify that the mirror works. Set this to `true` and GitLabForm will retrieve the pull mirror after the configuration is applied and print its attributes to the terminal.

```yaml
projects_and_groups:
  my-group/my-project:
    pull_mirror:
      url: "https://username:token@example.com/some/repo.git"
      enabled: true
      print_details: true
```

!!! note

    GitLab schedules a pull asynchronously, so right after creating the mirror or using [`force_pull`](#force_pull) the status usually is `scheduled` or `started`.
