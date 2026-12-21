from unittest.mock import MagicMock

import pytest
from gitlab import GitlabGetError

from gitlabform.processors.project.tags_processor import TagsProcessor


class TestTagsProcessor:
    def _make_processor(self, strict: bool = False) -> TagsProcessor:
        processor = TagsProcessor(MagicMock(), strict=strict)
        processor.gl = MagicMock()
        return processor

    def test_protects_tag_resolving_user_and_group_ids(self):
        processor = self._make_processor()
        project = MagicMock()
        processor.gl.get_project_by_path_cached.return_value = project
        processor.gl.get_user_id_cached.return_value = 11
        processor.gl.get_group_id.return_value = 22

        processor._process_configuration(
            "group/project",
            {
                "tags": {
                    "v*": {
                        "protected": True,
                        "allowed_to_create": [{"user": "alice"}, {"group": "team/devs"}],
                    }
                }
            },
        )

        processor.gl.get_user_id_cached.assert_called_once_with("alice")
        processor.gl.get_group_id.assert_called_once_with("team/devs")
        project.protectedtags.create.assert_called_once_with(
            {
                "name": "v*",
                "allowed_to_create": [{"user_id": 11}, {"group_id": 22}],
            }
        )

    def test_missing_user_non_strict_warns_without_unbound_local_error(self):
        processor = self._make_processor(strict=False)
        project = MagicMock()
        processor.gl.get_project_by_path_cached.return_value = project
        processor.gl.get_user_id_cached.return_value = None

        processor._process_configuration(
            "group/project",
            {"tags": {"v*": {"protected": True, "allowed_to_create": [{"user": "ghost"}]}}},
        )

        project.protectedtags.create.assert_not_called()

    def test_missing_group_strict_exits(self):
        processor = self._make_processor(strict=True)
        project = MagicMock()
        processor.gl.get_project_by_path_cached.return_value = project
        processor.gl.get_group_id.side_effect = GitlabGetError("404 Not Found", 404)

        with pytest.raises(SystemExit):
            processor._process_configuration(
                "group/project",
                {"tags": {"v*": {"protected": True, "allowed_to_create": [{"group": "missing/group"}]}}},
            )
