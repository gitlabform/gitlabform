from unittest.mock import MagicMock

from gitlabform.processors.project.schedules_processor import SchedulesProcessor


def _schedule(ref="refs/heads/main", variables=None):
    if variables is None:
        variables = [{"key": "MODE", "value": "x", "variable_type": "env_var", "raw": False}]
    schedule = MagicMock()
    schedule.id = 7
    schedule.asdict.return_value = {
        "id": 7,
        "description": "Nightly build",
        "ref": ref,
        "cron": "0 1 * * *",
        "cron_timezone": "UTC",
        "active": True,
        "variables": variables,
    }
    return schedule


def _update(processor, schedule, config):
    project = MagicMock()
    project.id = 1
    processor._update_existing_schedule(config, project, schedule, "Nightly build")
    return project


class TestSchedulesProcessor:
    def setup_method(self):
        self.processor = SchedulesProcessor(MagicMock())

    def test_short_ref_and_variable_dict_need_no_update(self):
        project = _update(
            self.processor,
            _schedule(),
            {"ref": "main", "cron": "0 1 * * *", "variables": {"MODE": {"value": "x"}}},
        )

        project.pipelineschedules.update.assert_not_called()

    def test_short_tag_ref_needs_no_update(self):
        project = _update(
            self.processor,
            _schedule(ref="refs/tags/v1"),
            {"ref": "v1", "cron": "0 1 * * *", "variables": {"MODE": {"value": "x"}}},
        )

        project.pipelineschedules.update.assert_not_called()

    def test_full_ref_and_explicit_variable_defaults_need_no_update(self):
        project = _update(
            self.processor,
            _schedule(),
            {
                "ref": "refs/heads/main",
                "cron": "0 1 * * *",
                "variables": {"MODE": {"value": "x", "variable_type": "env_var", "raw": False}},
            },
        )

        project.pipelineschedules.update.assert_not_called()

    def test_file_variable_matches_api_variable(self):
        schedule = _schedule(variables=[{"key": "MODE", "value": "x", "variable_type": "file", "raw": False}])
        project = _update(
            self.processor,
            schedule,
            {"ref": "main", "cron": "0 1 * * *", "variables": {"MODE": {"value": "x", "variable_type": "file"}}},
        )

        project.pipelineschedules.update.assert_not_called()

    def test_changed_ref_still_updates(self):
        project = _update(
            self.processor,
            _schedule(),
            {"ref": "develop", "cron": "0 1 * * *", "variables": {"MODE": {"value": "x"}}},
        )

        project.pipelineschedules.update.assert_called_once()

    def test_fully_qualified_ref_preserves_nested_refs_heads_prefix(self):
        project = _update(
            self.processor,
            _schedule(ref="refs/heads/refs/heads/main"),
            {"ref": "refs/heads/main", "cron": "0 1 * * *", "variables": {"MODE": {"value": "x"}}},
        )

        project.pipelineschedules.update.assert_called_once()

    def test_changed_variable_still_updates(self):
        project = _update(
            self.processor,
            _schedule(),
            {"ref": "main", "cron": "0 1 * * *", "variables": {"MODE": {"value": "y"}}},
        )

        project.pipelineschedules.update.assert_called_once()
