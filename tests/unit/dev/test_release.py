import json
import subprocess

import pytest

from dev import main as dev_main, release
from dev.common import REPO_ROOT
from dev.release import (
    extract_release_notes,
    gh_release_notes,
    image_sboms,
    is_prerelease,
    sbom_metadata,
    select_platform_sboms,
)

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


class TestSbomMetadata:
    def test_writes_syft_config_and_file_output(self, tmp_path, monkeypatch):
        github_output = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
        config = tmp_path / "syft-config.yaml"

        sbom_metadata("v1.2.3", str(config))

        assert config.read_text(encoding="utf-8") == 'source:\n  name: gitlabform\n  version: "1.2.3"\n'
        assert github_output.read_text(encoding="utf-8") == "file=gitlabform-1.2.3.cdx.json\n"

    def test_tag_without_prefix_is_used_as_is(self, tmp_path, monkeypatch):
        github_output = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))

        sbom_metadata("2.0.0rc1", str(tmp_path / "syft-config.yaml"))

        assert github_output.read_text(encoding="utf-8") == "file=gitlabform-2.0.0rc1.cdx.json\n"


def _image(digest, architecture, variant=None):
    platform = {"architecture": architecture, "os": "linux"}
    if variant:
        platform["variant"] = variant
    return {"digest": digest, "platform": platform, "annotations": None}


def _attestation(digest, subject):
    return {
        "digest": digest,
        "platform": {"architecture": "unknown", "os": "unknown"},
        "annotations": {
            "vnd.docker.reference.digest": subject,
            "vnd.docker.reference.type": "attestation-manifest",
        },
    }


def _spdx(name):
    return {"SPDX": {"spdxVersion": "SPDX-2.3", "name": name}, "AdditionalSPDXs": None}


MANIFEST = {
    "manifests": [
        _image("sha256:amd", "amd64"),
        _image("sha256:arm", "arm64"),
        _attestation("sha256:att-amd", "sha256:amd"),
        _attestation("sha256:att-arm", "sha256:arm"),
    ]
}
SBOMS = {"linux/amd64": _spdx("amd"), "linux/arm64": _spdx("arm")}
PLATFORMS = ["linux/amd64", "linux/arm64"]


class TestSelectPlatformSboms:
    def test_pairs_each_platform_digest_with_its_sbom(self):
        selected = select_platform_sboms(MANIFEST, SBOMS, PLATFORMS)

        assert selected == {
            "linux/amd64": ("sha256:amd", SBOMS["linux/amd64"]["SPDX"]),
            "linux/arm64": ("sha256:arm", SBOMS["linux/arm64"]["SPDX"]),
        }

    def test_platform_variant_is_part_of_the_platform(self):
        manifest = {"manifests": [_image("sha256:v7", "arm", "v7")]}

        selected = select_platform_sboms(manifest, {"linux/arm/v7": _spdx("v7")}, ["linux/arm/v7"])

        assert selected["linux/arm/v7"][0] == "sha256:v7"

    @pytest.mark.parametrize(
        "sboms",
        [
            None,
            {"linux/amd64": _spdx("amd")},
            {**SBOMS, "linux/arm64": None},
            {**SBOMS, "linux/arm64": {"SPDX": None}},
            {**SBOMS, "linux/arm64": {"SPDX": {}}},
        ],
    )
    def test_missing_or_null_sbom_is_an_error(self, sboms):
        with pytest.raises(ValueError, match="no SPDX SBOM for linux/a"):
            select_platform_sboms(MANIFEST, sboms, PLATFORMS)

    def test_sbom_of_a_single_platform_image_is_not_nested(self):
        manifest = {"manifests": [_image("sha256:amd", "amd64"), _attestation("sha256:att", "sha256:amd")]}

        selected = select_platform_sboms(manifest, _spdx("amd"), ["linux/amd64"])

        assert selected == {"linux/amd64": ("sha256:amd", _spdx("amd")["SPDX"])}

    @pytest.mark.parametrize("manifest", [None, [], {}, {"manifests": None}, {"mediaType": "manifest.v2"}])
    def test_image_that_is_not_an_index_is_an_error(self, manifest):
        with pytest.raises(ValueError, match="not an index"):
            select_platform_sboms(manifest, SBOMS, PLATFORMS)

    def test_image_without_digest_counts_as_missing(self):
        manifest = {"manifests": [_image("sha256:amd", "amd64"), _image(None, "arm64")]}

        with pytest.raises(ValueError, match="no image for linux/arm64"):
            select_platform_sboms(manifest, SBOMS, PLATFORMS)

    @pytest.mark.parametrize(
        "sboms", ["text", {**SBOMS, "linux/arm64": "text"}, {**SBOMS, "linux/arm64": {"SPDX": []}}]
    )
    def test_sbom_of_an_unexpected_shape_is_an_error(self, sboms):
        with pytest.raises(ValueError, match="no SPDX SBOM for linux/a"):
            select_platform_sboms(MANIFEST, sboms, PLATFORMS)

    def test_platform_missing_from_the_index_is_an_error(self):
        manifest = {"manifests": [_image("sha256:amd", "amd64")]}

        with pytest.raises(ValueError, match="no image for linux/arm64"):
            select_platform_sboms(manifest, SBOMS, PLATFORMS)

    def test_platform_in_the_index_that_is_not_requested_is_an_error(self):
        with pytest.raises(ValueError, match="linux/arm64, which would get no SBOM attestation"):
            select_platform_sboms(MANIFEST, SBOMS, ["linux/amd64"])


class TestImageSboms:
    @pytest.fixture
    def github_output(self, tmp_path, monkeypatch):
        path = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(path))
        return path

    def _inspect_returning(self, monkeypatch, manifest, sboms):
        fields = {"Manifest": manifest, "SBOM": sboms}
        monkeypatch.setattr(release, "_inspect_image", lambda image, field: fields[field])

    def test_writes_an_sbom_and_digest_output_per_platform(self, tmp_path, monkeypatch, github_output):
        self._inspect_returning(monkeypatch, MANIFEST, SBOMS)
        output_dir = tmp_path / "out"
        output_dir.mkdir()

        image_sboms("ghcr.io/org/name@sha256:index", PLATFORMS, output_dir)

        assert json.loads((output_dir / "sbom-amd64.spdx.json").read_text(encoding="utf-8"))["name"] == "amd"
        assert json.loads((output_dir / "sbom-arm64.spdx.json").read_text(encoding="utf-8"))["name"] == "arm"
        assert github_output.read_text(encoding="utf-8") == "amd64=sha256:amd\narm64=sha256:arm\n"

    def test_writes_nothing_when_one_platform_has_no_sbom(self, tmp_path, monkeypatch, capsys, github_output):
        self._inspect_returning(monkeypatch, MANIFEST, {**SBOMS, "linux/arm64": None})

        with pytest.raises(SystemExit) as exit_info:
            image_sboms("ghcr.io/org/name@sha256:index", PLATFORMS, tmp_path)

        assert exit_info.value.code == 1
        assert "::error title=Image SBOMs::no SPDX SBOM for linux/arm64" in capsys.readouterr().out
        assert not list(tmp_path.glob("sbom-*"))
        assert not github_output.exists()

    def test_reports_a_failed_inspect(self, tmp_path, monkeypatch, capsys, github_output):
        def fail(image, field):
            raise subprocess.CalledProcessError(1, ["docker"], stderr="ERROR: unauthorized\n")

        monkeypatch.setattr(release, "_inspect_image", fail)

        with pytest.raises(SystemExit) as exit_info:
            image_sboms("ghcr.io/org/name@sha256:index", PLATFORMS, tmp_path)

        assert exit_info.value.code == 1
        assert "could not inspect ghcr.io/org/name@sha256:index: ERROR: unauthorized" in capsys.readouterr().out

    @pytest.mark.parametrize("error", [FileNotFoundError("docker"), json.JSONDecodeError("bad", "x", 0)])
    def test_reports_a_missing_docker_and_unparsable_output(self, tmp_path, monkeypatch, capsys, github_output, error):
        def fail(image, field):
            raise error

        monkeypatch.setattr(release, "_inspect_image", fail)

        with pytest.raises(SystemExit) as exit_info:
            image_sboms("ghcr.io/org/name@sha256:index", PLATFORMS, tmp_path)

        assert exit_info.value.code == 1
        assert "::error title=Image SBOMs::" in capsys.readouterr().out

    def test_inspect_asks_docker_for_one_field_as_json(self, monkeypatch):
        calls = []

        def run(command, **kwargs):
            calls.append((command, kwargs))
            return subprocess.CompletedProcess(command, 0, stdout="null\n")

        monkeypatch.setattr(release.subprocess, "run", run)
        monkeypatch.setattr(release, "get_executable", lambda name: name)

        assert release._inspect_image("img@sha256:index", "SBOM") is None

        command, kwargs = calls[0]
        assert command == [
            "docker",
            "buildx",
            "imagetools",
            "inspect",
            "img@sha256:index",
            "--format",
            "{{ json .SBOM }}",
        ]
        assert kwargs["check"] is True


class TestReleaseCli:
    """The commands as the release workflow calls them, through the glf-dev entry point."""

    def _run(self, monkeypatch, cwd, *argv):
        monkeypatch.chdir(cwd)
        monkeypatch.setattr("sys.argv", ["glf-dev", "release", *argv])
        dev_main.main()

    def test_sbom_metadata(self, tmp_path, monkeypatch):
        github_output = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
        config = tmp_path / "syft-config.yaml"

        self._run(monkeypatch, REPO_ROOT, "sbom-metadata", "--tag", "v1.2.3", "--config", str(config))

        assert 'version: "1.2.3"' in config.read_text(encoding="utf-8")
        assert github_output.read_text(encoding="utf-8") == "file=gitlabform-1.2.3.cdx.json\n"

    def test_image_sboms_writes_to_the_output_dir(self, tmp_path, monkeypatch):
        github_output = tmp_path / "github_output"
        monkeypatch.setenv("GITHUB_OUTPUT", str(github_output))
        fields = {"Manifest": MANIFEST, "SBOM": SBOMS}
        monkeypatch.setattr(release, "_inspect_image", lambda image, field: fields[field])

        args = ["--image", "img@sha256:index", "--platform", "linux/amd64", "--platform", "linux/arm64"]
        self._run(monkeypatch, REPO_ROOT, "image-sboms", *args, "--output-dir", str(tmp_path))

        assert (tmp_path / "sbom-amd64.spdx.json").exists()
        assert (tmp_path / "sbom-arm64.spdx.json").exists()
        assert github_output.read_text(encoding="utf-8") == "amd64=sha256:amd\narm64=sha256:arm\n"

    def test_refuses_to_run_from_outside_the_checkout(self, tmp_path, monkeypatch):
        with pytest.raises(SystemExit) as exit_info:
            self._run(monkeypatch, tmp_path, "sbom-metadata", "--tag", "v1.2.3", "--config", "syft-config.yaml")

        assert exit_info.value.code == 2
