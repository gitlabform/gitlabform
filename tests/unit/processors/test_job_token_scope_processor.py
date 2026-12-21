from unittest.mock import MagicMock

from gitlabform.processors.project.job_token_scope_processor import JobTokenScopeProcessor


class TestJobTokenScopeProcessor:
    def test_get_target_group_ids_from_config_uses_group_id_helper(self):
        processor = JobTokenScopeProcessor.__new__(JobTokenScopeProcessor)
        processor.gl = MagicMock()
        processor.gl.get_group_id.side_effect = [101, 202]

        result = processor._get_target_group_ids_from_config(["group/a", 202])

        assert result == [101, 202]
        assert processor.gl.get_group_id.call_args_list[0].args == ("group/a",)
        assert processor.gl.get_group_id.call_args_list[1].args == (202,)
