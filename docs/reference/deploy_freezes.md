# Deploy freezes

This section purpose is to manage the project [Deploy freezes](https://docs.gitlab.com/ee/user/project/releases/#prevent-unintentional-releases-by-setting-a-deploy-freeze) (aka freeze periods).

Key names here are just any labels, except if the key name is `enforce` and is set to `true` - then only the freeze periods defined here will remain in the project, all others will be deleted. `enforce: true` without any freeze period deletes all of them.

The values are the parameters described at [create a freeze period](https://docs.gitlab.com/ee/api/freeze_periods.html#create-a-freeze-period): `freeze_start`, `freeze_end` (both cron expressions) and `cron_timezone`.

!!! warning

    GitLabForm sets `cron_timezone` to `UTC` when it is omitted. The GitLab API documents this parameter as optional, but rejects a freeze period created without it.

GitLab freeze periods have no name, so the labels exist only in the configuration: a freeze period is identified by all of its 3 values. Changing a value is therefore equivalent to adding a new freeze period - use `enforce: true` to delete the old one. If GitLab has several identical copies of a configured freeze period, only one is kept, even without `enforce`.

## Examples

Example 1: add these 2 freeze periods, keep any other freeze periods already set in the project.

```yaml
projects_and_groups:
  group_1/project_1:
    deploy_freezes:
      weekend: # this is just a label
        freeze_start: "0 23 * * 5"
        freeze_end: "0 7 * * 1"
        cron_timezone: Europe/Paris
      christmas:
        freeze_start: "0 0 24 12 *"
        freeze_end: "0 0 26 12 *"
```

Example 2: all projects in `group_1` will have only the weekend freeze period, except `project_1` that will also have the Christmas one.

```yaml
projects_and_groups:
  group_1/*:
    deploy_freezes:
      enforce: true
      weekend:
        freeze_start: "0 23 * * 5"
        freeze_end: "0 7 * * 1"
        cron_timezone: Europe/Paris
  group_1/project_1:
    deploy_freezes:
      christmas:
        freeze_start: "0 0 24 12 *"
        freeze_end: "0 0 26 12 *"
```
