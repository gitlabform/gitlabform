# Upgrading to new major versions

Some of these changes between major application versions may affect the effective configuration that would be applied if you run the application. Therefore to do the upgrade safely please follow this procedure.

## From 6.\* to 7.\*

### Omitted lists in `merge_requests_approval_rules` are no longer cleared

Before v7, when `users`, `groups` or `protected_branches` (or `user_ids`, `group_ids`, `protected_branch_ids`) was omitted under an existing approval rule, GitLabForm removed all users, groups or branches from that rule.

As of v7 an omitted key means "no change", like in the GitLab API: the rule keeps what it has in GitLab. The lists are only cleared when:

* the key is set to an empty list, or
* `enforce: true` is set in the `merge_requests_approval_rules` section.

So if you do not use `enforce: true` and you rely on an omitted key to remove the approvers or branches of a rule, set the key to an empty list:

```yaml
projects_and_groups:
  group_1/project_1:
    merge_requests_approval_rules:
      default: # this is just a label
        approvals_required: 2
        name: "Special approvers"
        groups:
          - my-group
        users: [] # removes all users from this rule
```

Nothing changes for sections that have `enforce: true`.

## From 5.\* to 6.\*

We have upgraded to new major versions of underlying YAML libraries `ezyaml`, `yamlpath` and `ruamel.yaml`.

This results in GitLabForm no longer defaulting to `yaml 1.1` support when parsing YAML configuration files.

In order to retain `yaml 1.1` configuration you **must** add the `%YAML` directive to the top of your configuration file, for example:

```yaml
%YAML 1.1
---
 projects_and_groups:
   some_group/*:
     project_settings:
       foo: yes
```

Alternatively update your YAML to be compatible with `yaml 1.2` specification, for example by replacing `yes` with `true` in the above example, and any instances of `no` with `false`.

## From 4.\* to 5.\*

### Update `config_version`

Update `config_version` to `4`. Then update configuration syntax as described in following sections.

#### Removed Deprecated MR Approval Config

GitLabForm v5 removed configuration syntax for merge request approval settings that were deprecated in v3. Following config will not be processed anymore.

```yaml
config_version: 4

projects_and_groups:
  group_1/project_1:
    merge_requests:
      approvals:
        approvals_before_merge: 2
        reset_approvals_on_push: true
        disable_overriding_approvers_per_merge_request: true
      approvers:
        - user1
        - user2
      approver_groups:
        - my-group
        - my-group1/subgroup
        - my-group2/subgroup/subsubgroup
      remove_other_approval_rules: false
```

Update to new config syntax supported as of GitLabForm v3.4.0:

```yaml
config_version: 4

projects_and_groups:
  group_1/project_1:
    merge_requests_approvals:
      disable_overriding_approvers_per_merge_request: true
    merge_requests_approval_rules:
      any: # this is just a label
        approvals_required: 0
        name: "Any member"
        rule_type: any_approver
      enforce: true
```

#### Group SAML Links

In previous versions of GitLabForm, saml links at a group level were under `saml_group_links`. This key has been renamed to `group_saml_links` to be consistent with other group level configuration syntax.

```yaml
projects_and_groups:
  group_1/*:
    {--saml-group-links:--}
    {++group_saml_links:++} 
      devops_are_maintainers: # this is just a label
        saml_group_name: devops
        access_level: maintainer
```

### Branch Protection


#### Gitlab Enterprise Edition versions <= 15.6.0 and Community Edition

In Gitlab EE versions <=15.6.0 and Gitlab CE, GitLabForm retains the "older" functionality where to update Branch Protection rules, GitLabForm will remove existing protection and then re-protect the Branch using GitLabForm configuration.

- For EE: this is because the Update `PATCH` API was only added after 15.6.0
- For CE: this is because the Update `PATCH` API does nothing, nor throws an error, see: https://gitlab.com/rluna-gitlab/gitlab-ce/-/work_items/37

#### Gitlab Enterprise Edition versions >15.6.0
In GitLabForm v4, branch protection config introduced a bug. GitLabForm would remove and re-add branch protection on every run, because GitLab's API did not support in-place updates. Besides causing audit noise because of constant change, this approach resets all unspecified attributes to GitLab defaults, breaking GitLabForm’s core behavior of [raw parameter passing](reference/index.md#raw-parameters-passing) — where only explicitly configured values are sent, and unspecified ones are left untouched.

This unintended consequence meant:

- A user configuring only some protection attributes (e.g. `push_access_level`) would find others being reset to default (e.g. `code_owner_approval_required`) on re-run.
- GitLabForm was no longer idempotent unless all settings were always provided.

This issue is being fixed by following original intended behaviour of GitLabForm. Therefore, if you wish to ensure the Protected Branch settings are applied as you intend when running GitlabForm you should define some defaults explicitly:

```yaml
projects_and_groups:
 my-group/*:
   branches:
     main:
       protected: true
       allow_force_push: false
       code_owner_approval_required: true
```

If you do not provide all attributes when first protecting a branch, then default access levels will be set by Gitlab's REST API implementation: https://docs.gitlab.com/api/protected_branches/#protect-repository-branches, we do not attempt to maintain 'defaulting' logic to keep in parity with Gitlab's APIs as that would make GitLabForm more fragile.
If you remove an access level from your configuration, then it will be left at whatever the previous value in the configuration was, if you want to remove access you must define the level as `no access` or `0`.

For example when updating this configuration:
```yaml
projects_and_groups:
 my-group/*:
   branches:
     main:
       protected: true
       allow_force_push: false
       code_owner_approval_required: true
       push_access_level: developer
```
to:
```yaml
projects_and_groups:
 my-group/*:
   branches:
     main:
       protected: true
       allow_force_push: false
       code_owner_approval_required: true
```
will result in **No Change** to the `push_access_level` setting on `main`.

#### `protected` key is Mandatory

The documentation has always mandated that the `protected` key for branch protection must be present in GitlabForm configuration, set to either `true` or `false`.

From v5 GitlabForm will exit Fatally if there is a branch under `branches` configuration _without_ the protected key, for example the following will now error fatally:
```yaml
projects_and_groups:
 my-group/*:
   branches:
     main:
       # This configuration is now invalid due to lacking the `protected` flag and will cause GitlabForm to fail
       allow_force_push: false
       code_owner_approval_required: true
     my_other_protected_branch:
       # Valid configuration
       protected: true
```

## From 3.\* to 4.\*

Relatively minor breaking-change, we dropped support for Python < 3.12, so if you are running locally using Python rather than Docker, ensure you are using Python > 3.12

## From 2.\* to 3.\*

Steps outline:

1. Update to the latest v2.x.x and **fix all the deprecation warnings the application prints out during run**. The syntax deprecated in v2 has been removed in v3.
2. Stop v2 from running automatically (if you have such automation).
3. In your config:

    * In v3 a bug that caused subgroup config to not inherit its group config has been fixed. If you do have configs for some groups and a config for their subgroups, then your effective configuration may change after the upgrade to v3. If you do not want that, or you are not sure, then please do the following to keep the old behavior: add `inherit: false` entries to all of such subgroups config, under each configuration section:
Example:
```yaml
projects_and_groups:
  some_group/*:
    group_settings:
      project_creation_level: maintainer
      subgroup_creation_level: owner
      visibility: internal
  
  some_group/subgroup/*:
    group_settings:
      # add the line below to keep the old behavior
      inherit: false
      project_creation_level: developer
        
  some_group/subgroup/subsubgroup/*:
    group_settings:
      # add the line below to keep the old behavior
      inherit: false
      visibility: private
```
    * Replace `services:` with `integrations:`,
    * Replace `secret_variables:` with `variables:`,
    * Replace `group_secret_variables:` with `group_variables:`,
    * Replace `config_version: 2` with `config_version: 3`
    * Update `merge_requests:`; `approvals_before_merge:` needs to be defined
      in specific approval rule
 
4. Upgrade the app from v2 to v3.
5. Re-enable v3 to run automatically (if you have such automation).

## From 1.\* to 2.\*

Steps outline:

1. Generate effective configuration that is applied when you run v1 and keep it. Update to >= v1.23.0 first, as we added the feature to output the effective config to file to that version. Add these parameters to your regular ones: `--output-file v1_configuration.yaml`. You may also add `-n` to run it in a noop mode. Save the generated YAML.
2. Stop v1 from running automatically (if you have such automation).
3. Upgrade to v2 and update the configuration syntax. The major syntax changes are:

    * add `config_version: 2`,
    * remove `api_version: 4`,
    * common, group and project configs are now all under a single `projects_and_groups` key,
    * if you have `common_settings` section then move it under a new key `"*"` under `projects_and_groups`,
    * if you have `groups_settings` or `projects_settings` then move their contents to be under all under `projects_and_groups`,
    * for each group config replace `<group name>:` with `<group name>/*:`.
    * leave project configs unchanged.
 
4. Generate effective configuration that is applied when you run v2 using "noop" mode. Add these parameters to your regular ones: `--output-file v2_configuration.yaml --noop --include-archived-projects`. (The last one is needed to have the projects list to process the same as for v1, as v2 by default skips the archived projects.) Save the generated YAML file.
5. Compare the YAML files with effective configuration from v1 to v2 and correct the configuration to get either exactly the same result or acceptable differences.
6. Run v2 without the "noop" mode and review the results. Look for failures and exit code different from 0. Fix found issues.
7. Re-enable v2 to run automatically (if you have such automation).
