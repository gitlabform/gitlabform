from unittest.mock import MagicMock, patch

import pytest

from gitlabform.gitlab import GitLab
from gitlabform.output import EffectiveConfigurationFile
from gitlabform.processors import AbstractProcessor


class _TestableProcessor(AbstractProcessor):
    def _process_configuration(self, project_or_project_and_group: str, configuration: dict) -> None:
        pass


def _make_processor(name: str = "test_section") -> _TestableProcessor:
    with patch("gitlabform.processors.abstract_processor.GitlabWrapper"):
        return _TestableProcessor(name, MagicMock(GitLab))


class TestProcess:
    @staticmethod
    def _process(processor: AbstractProcessor, configuration: dict, dry_run: bool = False) -> bool:
        return processor.process(
            "group/project",
            configuration,
            dry_run,
            False,
            MagicMock(EffectiveConfigurationFile),
        )

    def test_returns_true_when_section_is_processed(self) -> None:
        processor = _make_processor()

        with patch.object(processor, "_process_configuration") as process_configuration:
            assert self._process(processor, {"test_section": {"foo": 1}}) is True

        process_configuration.assert_called_once()

    def test_returns_true_in_dry_run_mode(self) -> None:
        processor = _make_processor()

        with patch.object(processor, "_print_diff") as print_diff:
            assert self._process(processor, {"test_section": {"foo": 1}}, dry_run=True) is True

        print_diff.assert_called_once()

    @pytest.mark.parametrize(
        "configuration",
        [
            {},
            {"test_section": {"skip": True}},
            {"test_section": {"foo": 1}, "project": {"archive": True}},
        ],
    )
    def test_returns_false_when_section_is_skipped(self, configuration) -> None:
        processor = _make_processor()

        with patch.object(processor, "_process_configuration") as process_configuration:
            assert self._process(processor, configuration) is False

        process_configuration.assert_not_called()


class TestPrintDiff:
    def test_logs_not_supported_at_info_when_current_state_returns_none(self, caplog) -> None:
        # Base class implementation of _get_current_state returns None (opt out).
        # This must be visible without --debug so a dry-run clearly indicates
        # the section was not validated against GitLab (e.g. a Jira
        # integration without a password, which only fails when applied).
        processor = _make_processor("some_section")

        with caplog.at_level("INFO"):
            processor._print_diff("group/project", {"foo": 1}, diff_only_changed=False)

        matching = [r for r in caplog.records if "Diffing for section 'some_section'" in r.message]
        assert len(matching) == 1
        assert matching[0].levelname == "INFO"

    def test_integrations_dry_run_logs_not_supported_at_info(self, caplog) -> None:
        from gitlabform.processors.project.integrations_processor import IntegrationsProcessor

        with patch("gitlabform.processors.abstract_processor.GitlabWrapper"):
            processor = IntegrationsProcessor(MagicMock(GitLab))

        with caplog.at_level("INFO"):
            processor._print_diff(
                "group/project",
                {"jira": {"url": "https://jira.example.com/", "jira_auth_type": 0, "username": "gitlab"}},
                diff_only_changed=False,
            )

        matching = [r for r in caplog.records if "Diffing for section 'integrations'" in r.message]
        assert len(matching) == 1
        assert matching[0].levelname == "INFO"

    def test_desired_state_defaults_to_entity_config_unchanged(self) -> None:
        class CurrentOnlyProcessor(_TestableProcessor):
            def _get_current_state(self, project_or_project_and_group):
                return {"foo": "from-gitlab"}

        with patch("gitlabform.processors.abstract_processor.GitlabWrapper"):
            processor = CurrentOnlyProcessor("test_section", MagicMock(GitLab))

        with patch("gitlabform.processors.abstract_processor.DifferenceLogger") as logger:
            processor._print_diff("group/project", {"foo": "from-config"}, diff_only_changed=True)

        logger.log_diff.assert_called_once_with(
            "test_section changes",
            {"foo": "from-gitlab"},
            {"foo": "from-config"},
            only_changed=True,
        )

    def test_current_state_receives_project_path(self) -> None:
        received: dict = {}

        class OverridingProcessor(_TestableProcessor):
            def _get_current_state(self, project_or_project_and_group):
                received["path"] = project_or_project_and_group
                return {}

        with patch("gitlabform.processors.abstract_processor.GitlabWrapper"):
            processor = OverridingProcessor("t", MagicMock(GitLab))

        with patch("gitlabform.processors.abstract_processor.DifferenceLogger"):
            processor._print_diff("group/project", {"cfg": 1}, diff_only_changed=False)

        assert received == {"path": "group/project"}

    def test_desired_state_override_normalizes_config(self) -> None:
        class NormalizingProcessor(_TestableProcessor):
            def _get_current_state(self, project_or_project_and_group):
                return {"foo": "gl:x"}

            def _get_desired_state(self, entity_config):
                return {k: f"cfg:{v}" for k, v in entity_config.items() if k != "meta"}

        with patch("gitlabform.processors.abstract_processor.GitlabWrapper"):
            processor = NormalizingProcessor("t", MagicMock(GitLab))

        with patch("gitlabform.processors.abstract_processor.DifferenceLogger") as logger:
            processor._print_diff("group/project", {"foo": "y", "meta": "drop"}, diff_only_changed=False)

        logger.log_diff.assert_called_once_with(
            "t changes",
            {"foo": "gl:x"},
            {"foo": "cfg:y"},
            only_changed=False,
        )


class TestRecursiveDiffAnalyzer:
    _cfg_a = [
        {
            "access_level": 40,
            "access_level_description": "Maintainers",
            "user_id": None,
            "group_id": None,
            "group_inheritance_type": 0,
        },
        {
            "access_level": 40,
            "access_level_description": "John Doe",
            "user_id": 967,
            "group_id": None,
            "group_inheritance_type": 0,
        },
    ]

    _cfg_b = [
        {"access_level": 40, "group_inheritance_type": 0},
        {"user_id": 967},
    ]

    def test__equal_configurations(self) -> None:
        assert not AbstractProcessor.recursive_diff_analyzer("deploy_access_levels", self._cfg_a, self._cfg_b)

    def test__unequal_configurations(self) -> None:
        modified_cfg = self._cfg_b.copy()

        modified_cfg[1]["group_inheritance_type"] = 1

        assert AbstractProcessor.recursive_diff_analyzer("deploy_access_levels", self._cfg_a, modified_cfg)
