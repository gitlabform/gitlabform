import pytest

from dev.release import extract_release_notes, gh_release_notes, is_prerelease

CHANGELOG = """\
# Changelog

Intro with a [link](upgrade.md).

## 2.0.0

### Features

* See the [upgrade guide](upgrade.md) and [contributing](contrib/releases.md).
* External [PR](https://github.com/gitlabform/gitlabform/pull/1) and [file](notes.md#anchor).

```yaml
## 1.0.0
key: value
```

### Fixes

- nested fence in a list item:
  ```
  ## 1.0.0
  ```

## 1.0.0

* first release

## 0.9.0

##

## 2.0.0rc1
"""


class TestExtractReleaseNotes:
    def test_returns_section_up_to_next_version_heading(self):
        notes = extract_release_notes(CHANGELOG, "1.0.0")

        assert notes == "\n* first release\n\n"

    def test_keeps_subheadings_and_fenced_headings(self):
        notes = extract_release_notes(CHANGELOG, "2.0.0")

        assert "### Features" in notes
        assert "### Fixes" in notes
        assert "```yaml\n## 1.0.0\nkey: value\n```" in notes
        assert "first release" not in notes

    def test_ignores_headings_in_indented_fences(self):
        notes = extract_release_notes(CHANGELOG, "2.0.0")

        assert notes.endswith("  ```\n  ## 1.0.0\n  ```\n\n")

    def test_heading_may_have_trailing_whitespace(self):
        assert extract_release_notes("## 1.0.0 \t\r\n* a\n", "1.0.0") == "* a\n"

    def test_inline_code_at_line_start_is_not_a_fence(self):
        changelog = "## 2.0.0\n```foo``` is deprecated\n## 1.0.0\n* old\n"

        assert extract_release_notes(changelog, "2.0.0") == "```foo``` is deprecated\n"

    def test_fence_closes_only_on_matching_marker(self):
        changelog = "## 2.0.0\n````\n```\n## 1.0.0\n~~~\n````\n* a\n## 1.0.0\n* old\n"

        assert extract_release_notes(changelog, "2.0.0") == "````\n```\n## 1.0.0\n~~~\n````\n* a\n"

    @pytest.mark.parametrize("separator", ["\u2028", "\u2029", "\x85", "\x0c", "\xa0"])
    def test_only_newlines_and_ascii_blanks_delimit_headings(self, separator):
        changelog = f"## 2.0.0\n* a{separator}## x\n##{separator}note\n* c\n## 1.0.0\n"

        assert extract_release_notes(changelog, "2.0.0") == f"* a{separator}## x\n##{separator}note\n* c\n"

    def test_rewrites_relative_docs_links_only(self):
        notes = extract_release_notes(CHANGELOG, "2.0.0")

        assert "[upgrade guide](https://gitlabform.github.io/gitlabform/upgrade/)" in notes
        assert "[contributing](https://gitlabform.github.io/gitlabform/contrib/releases/)" in notes
        assert "[PR](https://github.com/gitlabform/gitlabform/pull/1)" in notes
        assert "[file](notes.md#anchor)" in notes

    @pytest.mark.parametrize("version", ["3.0.0", "2.0", "2.0.0rc1", "0.9.0", ""])
    def test_missing_or_empty_section_gives_no_content(self, version):
        assert extract_release_notes(CHANGELOG, version).strip() == ""


class TestIsPrerelease:
    @pytest.mark.parametrize(
        "version",
        ["1.2.3", "10.20.30", "1.2.3.post1", "1.2.3.POST1", "1.2.3-r2", "1.2.3-1", "1.2.3.1", "1.2.3+build1", "1.2"],
    )
    def test_final_and_post_releases(self, version):
        assert is_prerelease(version) is False

    @pytest.mark.parametrize("version", ["1.2.3rc1", "1.2.3a1", "1.2.3b2", "1.2.3.dev0", "1.2.3-beta.1"])
    def test_prereleases(self, version):
        assert is_prerelease(version) is True

    @pytest.mark.parametrize("version", ["1.2.3-custom", "not-a-version", ""])
    def test_invalid_versions_are_treated_as_prereleases(self, version):
        assert is_prerelease(version) is True


class TestGhReleaseNotes:
    @pytest.fixture
    def changelog(self, tmp_path):
        path = tmp_path / "changelog.md"
        path.write_text(CHANGELOG, encoding="utf-8")
        return path

    def test_writes_notes_and_prerelease_output(self, tmp_path, monkeypatch, changelog):
        github_output = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
        output = tmp_path / "release-notes.md"

        gh_release_notes("v1.0.0", str(output), changelog)

        assert output.read_text(encoding="utf-8") == "\n* first release\n\n"
        assert github_output.read_text(encoding="utf-8") == "prerelease=false\n"

    def test_prints_notes_without_output(self, monkeypatch, capsys, changelog):
        monkeypatch.delenv("GITHUB_OUTPUT", raising=False)

        gh_release_notes("v1.0.0", changelog=changelog)

        assert capsys.readouterr().out == "\n* first release\n\n"

    def test_marks_prerelease(self, tmp_path, monkeypatch, changelog):
        github_output = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
        changelog.write_text("## 2.0.0rc1\n* candidate\n", encoding="utf-8")

        gh_release_notes("v2.0.0rc1", str(tmp_path / "release-notes.md"), changelog)

        assert github_output.read_text(encoding="utf-8") == "prerelease=true\n"

    def test_fails_without_writing_when_section_is_missing(self, tmp_path, monkeypatch, capsys, changelog):
        github_output = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
        output = tmp_path / "release-notes.md"

        with pytest.raises(SystemExit) as exit_info:
            gh_release_notes("v3.0.0", str(output), changelog)

        assert exit_info.value.code == 1
        assert "::error" in capsys.readouterr().out
        assert not output.exists()
        assert not github_output.exists()
