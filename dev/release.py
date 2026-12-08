"""Tasks related to releasing artifacts (PyPI and Docker)."""

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import NoReturn
import requests
from packaging.version import InvalidVersion, Version
from dev.common import REPO_ROOT, logger, run_command, get_executable

DOCS_SITE_URL = "https://gitlabform.github.io/gitlabform"

_ASCII_WHITESPACE = " \t\r\n\f\v"
_HEADING = re.compile(r"[ \t]*##([ \t]|$)")
_FENCE = re.compile(r"[ \t]*(`{3,}|~{3,})(.*)")
_RELATIVE_DOCS_LINK = re.compile(r"\]\(([A-Za-z0-9_/-]+)\.md\)")


def _append_github_output(key: str, value: str):
    """
    Communicates data back to the GitHub Actions runner.

    By writing to the file path defined in the GITHUB_OUTPUT environment variable,
    we make variables available to subsequent steps and jobs in the workflow via
    the 'steps.<id>.outputs' context.
    """
    output_file = os.environ.get("GITHUB_OUTPUT")
    if output_file:
        with open(output_file, "a", encoding="utf-8") as f:
            f.write(f"{key}={value}\n")
    else:
        logger.debug(f"[Local Simulation] GITHUB_OUTPUT: {key}={value}")


def _conclude_validation(is_valid: bool, message: str, severity: str = "notice") -> NoReturn:
    """
    Finalizes the validation process and signals the GitHub runner.

    - Sets 'is_valid' output for conditional job execution.
    - Writes a Markdown summary to the GitHub Job Summary page.
    - Uses workflow commands (::error:: or ::notice::) to highlight status in the UI.
    - Exits with 1 on error to stop the workflow, or 0 to continue (even if skipping).
    """
    if is_valid:
        status, icon, color, gh_severity = "VALID", "✅", "green", "notice"
    elif severity == "error":
        status, icon, color, gh_severity = "FAILED", "❌", "red", "error"
    else:
        # We use 'warning' for skips because it shows up more prominently on the
        # GitHub Summary page (yellow triangle) than a neutral 'notice'.
        status, icon, color, gh_severity = "SKIPPED", "⏭️", "yellow", "warning"

    # 1. Terminal Narrative
    logger.info("─" * 80)
    logger.info(f"{icon} [bold {color}]RELEASE {status}:[/bold {color}] {message}")
    logger.info("─" * 80)

    # 2. GitHub UI Highlights (Annotations)
    print(f"::{gh_severity} title=Release Check::{message}")

    # 3. GitHub Job Summary (Markdown)
    summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_file:
        with open(summary_file, "a", encoding="utf-8") as f:
            f.write(f"## {icon} Release Eligibility: {status}\n\n")
            f.write(f"> {message}\n")

    _append_github_output("is_valid", "true" if is_valid else "false")
    sys.exit(1 if severity == "error" else 0)


def _get_run_info(run_id: str, repo: str, headers: dict, base_url: str, upstream_name: str) -> dict:
    """
    Fetches workflow run metadata. Used to verify that a manual release
    is targeting a successful run of the 'Main branch' workflow.
    """
    run_url = f"{base_url}/actions/runs/{run_id}"
    logger.info(
        f"Retrieving upstream workflow '[bold cyan]{upstream_name}[/bold cyan]' run metadata for run ID: [bold cyan]{run_id}[/bold cyan]"
    )
    response = requests.get(run_url, headers=headers, timeout=15)
    if response.status_code == 404:
        raise ValueError(f"Run ID '{run_id}' not found in repo '{repo}'.")
    response.raise_for_status()

    run_data = response.json()
    conclusion = run_data.get("conclusion")
    actual_name = run_data.get("name")
    head_sha = run_data.get("head_sha", "unknown")
    logger.info(
        f"Run [bold cyan]{run_id}[/bold cyan] found: workflow='{actual_name}', status='{conclusion}', sha='{head_sha[:8]}'"
    )

    if conclusion != "success":
        raise ValueError(f"Run ID '{run_id}' status is '{conclusion}'. Must be 'success'.")
    if actual_name != upstream_name:
        raise ValueError(f"Run ID '{run_id}' belongs to workflow '{actual_name}' but must belong to '{upstream_name}'.")
    return run_data


def _get_tag_sha(tag_name: str, headers: dict, base_url: str) -> str:
    """
    Resolves a git tag name to its commit SHA. This allows us to verify
    if a tag actually points to the code that was built in a specific run.
    """
    logger.info(f"Resolving tag [bold cyan]{tag_name}[/bold cyan] to a commit SHA...")
    res = requests.get(f"{base_url}/commits/{tag_name}", headers=headers, timeout=15)
    if res.status_code in [404, 422]:
        raise ValueError(f"Tag '{tag_name}' not found.")
    res.raise_for_status()
    sha = res.json().get("sha")
    logger.info(f"Tag [bold cyan]{tag_name}[/bold cyan] resolves to SHA: [bold cyan]{sha[:8]}[/bold cyan]")
    return sha


def _find_tag_for_sha(commit_sha: str, headers: dict, base_url: str) -> str:
    """
    Performs a reverse lookup: finds a version tag (v*) associated with a SHA.
    Iterates through paginated GitHub API results until a match is found.
    """
    logger.info(f"Scanning repository tags for a version matching SHA [bold cyan]{commit_sha[:8]}[/bold cyan]...")
    page = 1
    while True:
        logger.info(f"Retrieving repository tags (page {page})...")
        tags_url = f"{base_url}/tags?per_page=100&page={page}"
        response = requests.get(tags_url, headers=headers, timeout=15)
        response.raise_for_status()
        tags = response.json()
        if not tags:
            logger.info("End of tag list reached.")
            break
        for tag in tags:
            if tag.get("commit", {}).get("sha") == commit_sha:
                name = tag.get("name", "")
                if name.startswith("v"):
                    logger.info(f"Match found: [bold green]{name}[/bold green]")
                    return name
        if len(tags) < 100:
            break
        page += 1
    return ""


def gh_workflow_check(extra_args: list[str] | None = None):
    """
    Validates GitHub Workflow conditions and resolves release metadata.

    This command acts as a gatekeeper for the release pipeline. It verifies that the 
    environment variables provided by GitHub Actions match the expected state for a release.

    LOCAL TESTING:
    1. Manual Trigger:
       GH_TOKEN="your_pat" EVENT="workflow_dispatch" REPO="owner/repo" MANUAL_RELEASE_TAG="v1.0.0" MANUAL_UPSTREAM_RUN_ID="12345" uv run glf-dev release gh-workflow-check

    2. Automated Trigger:
       GH_TOKEN="your_pat" EVENT="workflow_run" REPO="owner/repo" CONCLUSION="success" \
       SHA="$(git rev-parse HEAD)" AUTOMATED_UPSTREAM_RUN_ID="67890" uv run glf-dev release gh-workflow-check
    """
    event_name = os.environ.get("EVENT")
    repo = os.environ.get("REPO")
    token = os.environ.get("GH_TOKEN")
    manual_tag = os.environ.get("MANUAL_RELEASE_TAG", "").strip()
    manual_run_id = os.environ.get("MANUAL_UPSTREAM_RUN_ID", "").strip()
    upstream_conclusion = os.environ.get("CONCLUSION")
    commit_sha = os.environ.get("SHA")
    automated_run_id = os.environ.get("AUTOMATED_UPSTREAM_RUN_ID")
    upstream_workflow = os.environ.get("UPSTREAM_WORKFLOW_NAME", "Main branch")

    logger.info(f"Validating release eligibility for [bold cyan]{repo or 'Unknown Repo'}[/bold cyan]")
    logger.info(f"Trigger Event: [bold blue]{event_name or 'Unknown Event'}[/bold blue]")

    if not event_name or not repo:
        _conclude_validation(False, "Missing EVENT or REPO env vars.", severity="error")

    if not token:
        logger.warning("GH_TOKEN environment variable is not set. API calls to GitHub will likely fail.")

    headers = {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"}
    base_url = f"https://api.github.com/repos/{repo}"

    # Case 1: Manual Trigger (Untrusted Input)
    # We verify that the user-provided Tag and Run ID actually exist via GitHub API
    # and ensure the Tag points to the same SHA as the Workflow Run.
    if event_name == "workflow_dispatch":
        logger.info(
            f"Processing manual release for tag [bold green]{manual_tag or '[MISSING]'}[/bold green] (Upstream Run: {manual_run_id or '[MISSING]'})"
        )

        if not manual_tag or not manual_run_id or not re.match(r"^[0-9]+$", manual_run_id):
            _conclude_validation(
                False,
                "Manual releases require MANUAL_RELEASE_TAG and a numeric MANUAL_UPSTREAM_RUN_ID.",
                severity="error",
            )

        try:
            # Verify the Workflow Run is successful and exists
            run_data = _get_run_info(manual_run_id, repo, headers, base_url, upstream_workflow)
            run_sha = run_data.get("head_sha")

            # Resolve the tag to a commit SHA
            tag_sha = _get_tag_sha(manual_tag, headers, base_url)

            if tag_sha != run_sha:
                _conclude_validation(False, f"Tag SHA mismatch for Run {manual_run_id}.", severity="error")
        except ValueError as e:
            _conclude_validation(False, str(e), severity="error")
        except requests.exceptions.RequestException as e:
            error_msg = f"GitHub API communication error: {e}"
            if e.response is not None and e.response.status_code == 401:
                error_msg = "Unauthorized (401). Ensure GH_TOKEN is set and valid for the target repository."
            _conclude_validation(False, error_msg, severity="error")
        except Exception as e:
            _conclude_validation(False, f"Unexpected error during release check: {e}", severity="error")

        _append_github_output("version", manual_tag)
        _append_github_output("run_id", manual_run_id)
        _conclude_validation(True, f"Manual triggered release validation passed for {manual_tag}.")

    # Case 2: Automated Trigger (Trusted Input)
    # GitHub provides the Run ID and SHA automatically. We verify that a SemVer
    # tag (v*) exists on that SHA to justify proceeding with a release.
    if event_name == "workflow_run":
        logger.info(
            f"Processing automated release trigger for SHA [bold green]{commit_sha[:8] if commit_sha else '[MISSING]'}[/bold green] (Run ID: {automated_run_id or '[MISSING]'})"
        )

        if not commit_sha or not automated_run_id:
            _conclude_validation(False, "Missing SHA or AUTO_ID env vars for automated release.", severity="error")

        if upstream_conclusion != "success":
            # We exit 0 here because the trigger might be valid but the upstream failed;
            # we just skip the release without failing the check job itself.
            _conclude_validation(False, f"Upstream build status was '{upstream_conclusion}'.", severity="warning")
        try:
            # Automated releases only happen if the commit has a 'v*' tag.
            # This prevents every successful main build from triggering a release.
            tag_name = _find_tag_for_sha(commit_sha, headers, base_url)
            if not tag_name:
                _conclude_validation(False, f"No version tag (v*) found for SHA {commit_sha[:8]}.", severity="warning")

            _append_github_output("version", tag_name)
            _append_github_output("run_id", automated_run_id)
            _conclude_validation(True, f"Auto triggered release validation passed for {tag_name}")
        except Exception as e:
            msg = f"Resolution error: {e}"
            if (
                isinstance(e, requests.exceptions.RequestException)
                and e.response is not None
                and e.response.status_code == 401
            ):
                msg = "Unauthorized (401). Ensure GH_TOKEN is valid."
            _conclude_validation(False, msg, severity="error")
        return

    _conclude_validation(False, f"Unsupported event: {event_name}", severity="error")


def extract_release_notes(changelog: str, version: str) -> str:
    """
    Returns the body of the `## <version>` changelog section.

    The section ends at the next `## ` heading. Headings inside fenced code
    blocks are ignored, and relative docs links are rewritten to the docs site.
    """
    lines: list[str] = []
    fence = ""
    in_section = False
    # Only "\n" ends a line: splitlines() would also split on characters such
    # as U+2028 that can end up inside a changelog entry.
    for line in changelog.removesuffix("\n").split("\n"):
        fence_match = _FENCE.match(line)
        if fence_match:
            marker, rest = fence_match.groups()
            if not fence:
                # A backtick fence cannot have backticks after it: that is inline code.
                if marker[0] == "~" or "`" not in rest:
                    fence = marker
            elif marker.startswith(fence) and not rest.strip(_ASCII_WHITESPACE):
                fence = ""
        elif not fence and _HEADING.match(line):
            in_section = line.rstrip(_ASCII_WHITESPACE) == f"## {version}"
            continue
        if in_section:
            lines.append(line)

    notes = "".join(f"{line}\n" for line in lines)
    return _RELATIVE_DOCS_LINK.sub(rf"]({DOCS_SITE_URL}/\1/)", notes)


def is_prerelease(version: str) -> bool:
    """Returns True for PEP 440 pre-releases, and for versions that are not valid PEP 440."""
    try:
        return Version(version).is_prerelease
    except InvalidVersion:
        return True


def gh_release_notes(tag: str, output: str | None = None, changelog: Path | None = None):
    """
    Extracts the GitHub release notes for a tag and reports whether it is a pre-release.

    The notes are written to `output`, or printed when no output is given.
    `prerelease` is set as a step output for the step that creates the GitHub release.

    LOCAL TESTING:
       uv run glf-dev release gh-release-notes --tag v1.2.3
    """
    version = tag.removeprefix("v")
    changelog = changelog or REPO_ROOT / "docs" / "changelog.md"

    notes = extract_release_notes(changelog.read_text(encoding="utf-8"), version)
    if not notes.strip():
        print(f"::error title=Release Notes::no or empty '## {version}' section in {changelog.name}")
        sys.exit(1)

    prerelease = is_prerelease(version)
    if output:
        Path(output).write_text(notes, encoding="utf-8")
        logger.info(
            f"Release notes for [bold cyan]{version}[/bold cyan] written to {output} (prerelease: {prerelease})"
        )
    else:
        print(notes, end="")
    _append_github_output("prerelease", "true" if prerelease else "false")


def sbom_metadata(tag: str, config: str):
    """
    Writes the syft config for the SBOM of a release and reports the SBOM file name.

    The config makes gitlabform the root component of the SBOM instead of the scanned
    directory. The version has no "v" tag prefix, like on PyPI and in the Docker tags.
    `file` is set as a step output for the steps that generate, attest and upload the SBOM.

    LOCAL TESTING:
       uv run glf-dev release sbom-metadata --tag v1.2.3 --config syft-config.yaml
    """
    version = tag.removeprefix("v")
    # A JSON string is also a valid YAML double-quoted string
    Path(config).write_text(f"source:\n  name: gitlabform\n  version: {json.dumps(version)}\n", encoding="utf-8")
    logger.info(f"Syft config for [bold cyan]{version}[/bold cyan] written to {config}")
    _append_github_output("file", f"gitlabform-{version}.cdx.json")


def _is_attestation_manifest(descriptor: dict) -> bool:
    annotations = descriptor.get("annotations") or {}
    return annotations.get("vnd.docker.reference.type") == "attestation-manifest"


def _platform_of(descriptor: dict) -> str:
    platform = descriptor.get("platform") or {}
    parts = [platform.get("os"), platform.get("architecture"), platform.get("variant")]
    return "/".join(part for part in parts if part)


def select_platform_sboms(manifest: dict, sboms: dict | None, platforms: list[str]) -> dict[str, tuple[str, dict]]:
    """
    Returns the manifest digest and the SPDX SBOM of each platform of an image index.

    `manifest` and `sboms` are the `.Manifest` and `.SBOM` fields of
    `docker buildx imagetools inspect`. Raises ValueError when the platforms of the
    index are not exactly the given ones, or when a platform has no SPDX SBOM.
    """
    descriptors = manifest.get("manifests") if isinstance(manifest, dict) else None
    if not isinstance(descriptors, list):
        raise ValueError("the image is not an index of platform images")
    digests = {
        _platform_of(descriptor): descriptor.get("digest")
        for descriptor in descriptors
        if not _is_attestation_manifest(descriptor)
    }
    missing = sorted(platform for platform in set(platforms) if not digests.get(platform))
    if missing:
        raise ValueError(f"no image for {', '.join(missing)} in the index")
    unexpected = sorted(set(digests) - set(platforms))
    if unexpected:
        raise ValueError(f"the index has an image for {', '.join(unexpected)}, which would get no SBOM attestation")

    if not isinstance(sboms, dict):
        sboms = {}
    # The SBOM of a single-platform image is not nested under its platform
    if len(digests) == 1 and "SPDX" in sboms:
        sboms = {platforms[0]: sboms}

    selected = {}
    for platform in platforms:
        # A platform without an SBOM is absent or null, not an empty document
        entry = sboms.get(platform)
        spdx = entry.get("SPDX") if isinstance(entry, dict) else None
        if not isinstance(spdx, dict) or not spdx.get("spdxVersion"):
            raise ValueError(f"no SPDX SBOM for {platform} in the index")
        selected[platform] = (digests[platform], spdx)
    return selected


def _inspect_image(image: str, field: str):
    """Returns one field of `docker buildx imagetools inspect` as parsed JSON."""
    command = [get_executable("docker"), "buildx", "imagetools", "inspect", image]
    command += ["--format", f"{{{{ json .{field} }}}}"]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return json.loads(result.stdout)


def image_sboms(image: str, platforms: list[str], output_dir: Path | None = None):
    """
    Extracts the SPDX SBOM that buildx attached to each platform of a pushed image.

    Each SBOM is written to `sbom-<platform>.spdx.json` in `output_dir`, without the
    "linux/" prefix of the platform. The digest of the platform manifest that the SBOM
    describes is set as a step output with the same name, for the step that attests it.
    Nothing is written when a platform or its SBOM is missing.

    LOCAL TESTING:
       uv run glf-dev release image-sboms --image <image> --platform linux/amd64 --platform linux/arm64
    """
    output_dir = output_dir or Path.cwd()
    try:
        selected = select_platform_sboms(_inspect_image(image, "Manifest"), _inspect_image(image, "SBOM"), platforms)
    except subprocess.CalledProcessError as e:
        print(f"::error title=Image SBOMs::could not inspect {image}: {e.stderr.strip()}")
        sys.exit(1)
    except (OSError, ValueError) as e:
        # Covers a missing docker binary and inspect output that is not valid JSON
        print(f"::error title=Image SBOMs::{e}")
        sys.exit(1)

    for platform, (digest, spdx) in selected.items():
        name = platform.removeprefix("linux/").replace("/", "-")
        path = output_dir / f"sbom-{name}.spdx.json"
        path.write_text(json.dumps(spdx), encoding="utf-8")
        logger.info(f"SBOM of [bold cyan]{platform}[/bold cyan] ({digest}) written to {path}")
        _append_github_output(name, digest)


def publish_pypi(extra_args: list[str] | None = None):
    """Publishes the built Python artifacts to PyPI.

    Args:
        extra_args: Additional arguments for uv publish.
    """
    run_command(["uv", "publish"] + (extra_args or []), "Publishing package to PyPI")


def publish_docker(extra_args: list[str] | None = None):
    """Pushes the built Docker image to a registry.

    Args:
        extra_args: Arguments for the docker push command (e.g., --image, --tag).
    """
    parser = argparse.ArgumentParser(add_help=False)
    parser.add_argument("--image", default="localhost/gitlabform")
    parser.add_argument("--tag", default="latest")

    parsed, remaining = parser.parse_known_args(extra_args or [])
    image_name = f"{parsed.image}:{parsed.tag}"
    docker_bin = get_executable("docker")

    run_command([docker_bin, "push", image_name], f"Pushing Docker image: [bold cyan]{image_name}[/bold cyan]")
