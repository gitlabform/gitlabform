from gitlabform.processors.util.mirrors import (
    mask_mirror_url_credentials,
    normalize_mirror_url_for_comparison,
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

    def test_unparsable_url_is_returned_unchanged(self):
        url = "https://user:pa[ss@example.com/repo.git"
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
