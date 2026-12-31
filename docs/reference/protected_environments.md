# Protected environments

!!! info

    This section requires GitLab Premium (paid). (This is a GitLab's limitation, not GitLabForm's.)

This section purpose is to manage [protected environments](https://docs.gitlab.com/ee/ci/environments/protected_environments.html#protected-environments).

GitLabForm supports two separate sections for protected environments:

* **Group-level protected environments** (`group_protected_environments`) — configured under a group (e.g. `group_1/*`), applied using GitLab's [Group Protected Environments API](https://docs.gitlab.com/api/group_protected_environments/). The key names must be GitLab deployment tiers: `production`, `staging`, `testing`, `development`, or `other`.
* **Project-level protected environments** (`protected_environments`) — configured under a project (e.g. `group_1/project_1`), applied using GitLab's [Protected Environments API](https://docs.gitlab.com/api/protected_environments/). Key names here can be any environment names.

For both sections, if the key name is `enforce` and is set to `true`, then only the protected environments defined in that section will remain at that level; all others will be deleted.

The supported values are like documented in the [protect environment endpoint of the Protected environments API](https://docs.gitlab.com/ee/api/protected_environments.html#protect-repository-environments), with the following changes:

* in `deploy_access_levels`, `user` with a username can be used instead of `user_id` with a user id,
* in `deploy_access_levels`, `group` with a group name can be used instead of `group_id` with a group id.
* in `approval_rules`, `user` with a username can be used instead of `user_id` with a user id,
* in `approval_rules`, `group` with a group name can be used instead of `group_id` with a group id.
* `access_level` can have a string from the [valid access levels](https://docs.gitlab.com/ee/api/protected_environments.html#valid-access-levels) as a value instead of just a number,
* using `approval_rules` may work but this has not been tested yet,

Example (project-level):

```yaml
projects_and_groups:
  group_1/project_1:
    protected_environments:
      enforce: true
      env_1: # name of the environment
        deploy_access_levels: &example_anchor_to_reuse_this_cfg
          - access_level: maintainer
          - user: johndoe
          - user_id: 1234
      env_2: # name of the environment
        deploy_access_levels: *example_anchor_to_reuse_this_cfg
```

Example (group-level):

```yaml
projects_and_groups:
  group_1/*:
    group_protected_environments:
      enforce: true
      production: # deployment tier: production, staging, testing, development or other
        deploy_access_levels:
          - access_level: maintainer
          - user: johndoe
```
