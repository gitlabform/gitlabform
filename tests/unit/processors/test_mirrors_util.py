from unittest.mock import MagicMock

from gitlabform.processors.util.mirrors import (
    mask_mirror_url_credentials,
    normalize_mirror_url_for_comparison,
    report_mirror_details,
)


class TestNormalizeMirrorUrlForComparison:
    def test_strips_credentials(self):
        assert (
            normalize_mirror_url_for_comparison("https://user:token@example.com/repo.git")
            == "https://example.com/repo.git"
        )

    def test_strips_masked_credentials(self):
        assert (
            normalize_mirror_url_for_comparison("https://*****:*****@example.com/repo.git")
            == "https://example.com/repo.git"
        )

    def test_url_without_credentials_is_unchanged(self):
        assert normalize_mirror_url_for_comparison("ssh://example.com/repo.git") == "ssh://example.com/repo.git"

    def test_at_sign_in_path_is_not_treated_as_credentials(self):
        url = "https://example.com:8443/user@name/repo.git"
        assert normalize_mirror_url_for_comparison(url) == url

    def test_unparsable_url_does_not_keep_credentials(self):
        # the normalized URL is logged
        assert (
            normalize_mirror_url_for_comparison("https://user:pa[ss@example.com/repo.git")
            == "https://example.com/repo.git"
        )

    def test_unparsable_url_without_credentials_is_returned_unchanged(self):
        url = "https://exa[mple.com/repo.git"
        assert normalize_mirror_url_for_comparison(url) == url


class TestMaskMirrorUrlCredentials:
    def test_masks_credentials(self):
        assert (
            mask_mirror_url_credentials("https://user:token@example.com/repo.git")
            == "https://*****:*****@example.com/repo.git"
        )

    def test_url_without_credentials_is_unchanged(self):
        assert mask_mirror_url_credentials("https://example.com/repo.git") == "https://example.com/repo.git"

    def test_masks_username_only_credentials(self):
        # GitLab masks the username and the password separately
        assert mask_mirror_url_credentials("ssh://git@example.com/repo.git") == "ssh://*****@example.com/repo.git"

    def test_masks_credentials_with_unencoded_reserved_characters(self):
        for password in ("pa/ss", "pa?ss", "pa#ss", "123/ss", "/ss", "p@ss/word", "pa[ss", "pa]ss"):
            assert (
                mask_mirror_url_credentials(f"https://user:{password}@example.com/repo.git")
                == "https://*****:*****@example.com/repo.git"
            )

    def test_masks_username_only_credentials_with_unencoded_slash(self):
        assert (
            mask_mirror_url_credentials("https://tok/en@example.com/repo.git") == "https://*****@example.com/repo.git"
        )

    def test_masks_scheme_relative_url(self):
        assert mask_mirror_url_credentials("//user:token@example.com/repo.git") == "//*****:*****@example.com/repo.git"

    def test_url_without_authority_is_unchanged(self):
        assert mask_mirror_url_credentials("git@example.com:group/repo.git") == "git@example.com:group/repo.git"


class TestReportMirrorDetails:
    @staticmethod
    def _report(caplog, **attributes) -> str:
        mirror = MagicMock()
        mirror.asdict.return_value = attributes
        with caplog.at_level("INFO"):
            report_mirror_details(mirror)
        return caplog.text

    def test_prints_every_attribute_sorted(self, caplog):
        text = self._report(caplog, url="https://example.com/repo.git", enabled=True)

        assert text.index("- enabled: True") < text.index("- url: https://example.com/repo.git")

    def test_adds_icon_to_update_status(self, caplog):
        assert "- update_status: ✅ finished" in self._report(caplog, update_status="finished")

    def test_canceled_status_has_an_icon(self, caplog):
        assert "- update_status: 🚫 canceled" in self._report(caplog, update_status="canceled")

    def test_unknown_status_gets_a_question_mark(self, caplog):
        assert "- update_status: ❓ something-new" in self._report(caplog, update_status="something-new")

    def test_marks_last_error_only_when_set(self, caplog):
        assert "- last_error: ⚠️ boom" in self._report(caplog, last_error="boom")
        caplog.clear()
        assert "- last_error: None" in self._report(caplog, last_error=None)
