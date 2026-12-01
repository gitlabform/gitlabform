#!/usr/bin/env -S uv run
"""Central entry point and CLI facade for the GitLabForm development toolkit."""

import argparse
import sys
from pathlib import Path
from dev.common import REPO_ROOT


def _ensure_repo_context() -> None:
    """Fail fast unless the command is being run from inside the gitlabform repo."""
    cwd = Path.cwd().resolve()
    repo_root = REPO_ROOT.resolve()
    if cwd == repo_root or repo_root in cwd.parents:
        return

    print("glf-dev: this command must be run from inside the gitlabform repository.", file=sys.stderr)
    print(f"Current directory: {cwd}", file=sys.stderr)
    print(f"Expected repo root: {repo_root}", file=sys.stderr)
    raise SystemExit(2)


from dev.docs import docs_build, docs_serve
from dev.env import clean as run_clean_logic, setup as run_setup_logic
from dev.infra import gitlab_down, gitlab_up
from dev.qa import format_code, lint as run_qa_logic, test as run_test_logic
from dev.package import (
    python_build as run_build_logic,
    python_verify as run_verify_logic,
)
from dev.docker import (
    build as run_docker_build_logic,
    verify as run_docker_verify_logic,
)
from dev.release import (
    publish_pypi as run_publish_logic,
    publish_docker as run_docker_push_logic,
    gh_workflow_check as run_gh_workflow_check_logic,
    gh_release_notes as run_gh_release_notes_logic,
    sbom_metadata as run_sbom_metadata_logic,
    image_sboms as run_image_sboms_logic,
)

# --- Constant Descriptions for Unification ---

DESC_WORKSPACE = "Workspace and lifecycle management. Utilities for initializing, updating, and resetting the local development environment."
DESC_QA = "Quality Assurance suite. Provides access to code formatting (Black), parallelized linting, and the pytest-driven test suite."
DESC_DOCS = "Documentation management. Utilities for building the static documentation site and running the local development server with live-reloading."
DESC_PACKAGE = "Python package lifecycle management. Build distribution artifacts and verify their integrity."
DESC_DOCKER = "Docker image management. Build and verify the production-ready GitLabForm Docker images."
DESC_INFRA = "Local infrastructure orchestration. Manage a disposable GitLab instance in Docker for acceptance testing and feature validation."
DESC_RELEASE = "Artifact distribution and release management. Handles publishing Python packages to PyPI and pushing Docker images to registries."

# --- Domain Helpers ---


def _add_workspace_subcommands(subparsers):
    """Configures environment management commands."""
    subparsers.add_parser(
        "setup",
        help="Initialize the environment and install Git hooks",
        description="Initialize the development workspace. This synchronizes all dependency groups via 'uv' and installs Git hooks to enforce QA standards.",
    )
    subparsers.add_parser(
        "clean",
        help="Remove build artifacts and development caches",
        description="Clear the virtual environment, build/distribution directories, and various tool-specific caches.",
    )


def _dispatch_workspace(args):
    """Executes environment logic."""
    if args.command == "setup":
        run_setup_logic()
    elif args.command == "clean":
        run_clean_logic()


def _add_docs_subcommands(subparsers):
    """Configures documentation management commands."""
    serve = subparsers.add_parser(
        "serve",
        help="Start the documentation server with live-reload",
        description="Start the Zensical live-reload server. Provides an interactive preview of the documentation at http://localhost:8000.",
    )
    serve.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for zensical serve")

    build_p = subparsers.add_parser(
        "build",
        help="Generate the static documentation site",
        description="Compile the markdown documentation into a static HTML site ready for deployment.",
    )
    build_p.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for zensical build")


def _dispatch_docs(args):
    """Executes documentation logic."""
    if args.command == "serve":
        docs_serve(args.extra_args)
    elif args.command == "build":
        docs_build(args.extra_args)


def _add_package_subcommands(subparsers):
    """Configures Python package distribution commands."""
    b = subparsers.add_parser(
        "build",
        help="Generate source distribution and wheel",
        description="Generate distribution artifacts. Creates a source distribution and a PEP 427 wheel in the 'dist/' directory.",
    )
    b.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for uv build")

    v = subparsers.add_parser(
        "verify",
        help="Audit build artifacts and run smoke tests",
        description="Perform a comprehensive pre-release audit. Validates package metadata, audits wheel contents, and runs a functional smoke test.",
    )
    v.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for verification tools")


def _dispatch_package(args):
    """Executes packaging logic."""
    if args.command == "build":
        run_build_logic(args.extra_args)
    elif args.command == "verify":
        run_verify_logic(args.extra_args)


def _add_docker_subcommands(subparsers):
    """Configures Docker image management commands."""
    b = subparsers.add_parser("build", help="Build the production Docker image", description=DESC_DOCKER)
    b.add_argument("--image", default="localhost/gitlabform", help="Image name (default: localhost/gitlabform)")
    b.add_argument("--tag", default="latest", help="Image tag (default: latest)")
    b.add_argument("--push", action="store_true", help="Push the image to the registry")
    b.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for docker build")

    v = subparsers.add_parser("verify", help="Validate the image with a smoke test", description=DESC_DOCKER)
    v.add_argument("--image", default="localhost/gitlabform", help="Image name (default: localhost/gitlabform)")
    v.add_argument("--tag", default="latest", help="Image tag (default: latest)")
    v.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for docker run")


def _dispatch_docker(args):
    """Executes Docker logic."""
    # Reconstruct arguments to maintain compatibility with the backend parser
    # and ensure that help/defaults defined in the CLI are respected.
    extra_args = ["--image", args.image, "--tag", args.tag]
    if args.command == "build" and args.push:
        extra_args.append("--push")

    # Append any remaining raw arguments passed via REMAINDER
    if args.extra_args:
        extra_args.extend(args.extra_args)

    if args.command == "build":
        run_docker_build_logic(extra_args=extra_args)
    elif args.command == "verify":
        run_docker_verify_logic(extra_args=extra_args)


def _add_release_subcommands(subparsers):
    """Configures artifact distribution commands."""
    subparsers.add_parser(
        "gh-workflow-check",
        help="Verify GitHub Workflow conditions before releasing",
        description="Perform pre-flight validation for GitHub Actions. This command resolves version tags from git history and verifies the integrity of the triggering workflow run.",
    )

    notes = subparsers.add_parser(
        "gh-release-notes",
        help="Extract the GitHub release notes from the changelog",
        description="Extract the changelog section of the given tag, with relative docs links rewritten to the docs site, and report whether the version is a pre-release.",
    )
    notes.add_argument("--tag", required=True, help="Tag to release (e.g., v1.2.3)")
    notes.add_argument("--output", help="File to write the notes to (default: print them)")
    notes.add_argument("--changelog", type=Path, help="Changelog to read (default: docs/changelog.md of this checkout)")

    sbom = subparsers.add_parser(
        "sbom-metadata",
        help="Prepare the syft config and file name of the release SBOM",
        description="Write the syft config that makes gitlabform, at the version of the given tag, the root component of the SBOM, and report the SBOM file name.",
    )
    sbom.add_argument("--tag", required=True, help="Tag to release (e.g., v1.2.3)")
    sbom.add_argument("--config", required=True, help="File to write the syft config to")

    image_sboms = subparsers.add_parser(
        "image-sboms",
        help="Extract the per-platform SBOMs of a pushed Docker image",
        description="Extract the SPDX SBOM that buildx attached to each platform of an image index, and report the digest of the platform manifest each one describes.",
    )
    image_sboms.add_argument(
        "--image", required=True, help="Image index to inspect (e.g., ghcr.io/org/name@sha256:...)"
    )
    image_sboms.add_argument(
        "--platform",
        dest="platforms",
        action="append",
        required=True,
        help="Platform the index must contain (e.g., linux/amd64). Repeat for each platform.",
    )
    image_sboms.add_argument("--output-dir", type=Path, help="Directory to write the SBOMs to (default: current)")

    pypi = subparsers.add_parser(
        "pypi",
        help="Publish the Python package to PyPI",
        description="Upload built artifacts to PyPI. Ensures that only verified distributions are released to the public index.",
    )
    pypi.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for uv publish")

    docker_p = subparsers.add_parser(
        "docker",
        help="Push the Docker image to a registry",
        description="Push the built Docker image to the configured registry (e.g., GHCR).",
    )
    docker_p.add_argument("--image", default="localhost/gitlabform", help="Image name (default: localhost/gitlabform)")
    docker_p.add_argument("--tag", default="latest", help="Image tag (default: latest)")
    docker_p.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for docker push")


def _dispatch_release(args):
    """Executes release logic."""
    if args.command == "gh-workflow-check":
        run_gh_workflow_check_logic(args.extra_args if hasattr(args, "extra_args") else None)
    elif args.command == "gh-release-notes":
        run_gh_release_notes_logic(args.tag, args.output, args.changelog)
    elif args.command == "sbom-metadata":
        run_sbom_metadata_logic(args.tag, args.config)
    elif args.command == "image-sboms":
        run_image_sboms_logic(args.image, args.platforms, args.output_dir)
    elif args.command == "pypi":
        run_publish_logic(args.extra_args)
    elif args.command == "docker":
        # Reconstruct arguments to maintain compatibility with the backend parser
        extra_args = ["--image", args.image, "--tag", args.tag]
        if args.extra_args:
            extra_args.extend(args.extra_args)
        run_docker_push_logic(extra_args=extra_args)


def _add_infra_subcommands(subparsers):
    """Configures infrastructure orchestration commands."""
    up = subparsers.add_parser(
        "up",
        help="Start a local GitLab Docker instance",
        description="Start a local GitLab instance in Docker. This command passes all arguments to the setup script. Use 'up --help' to see script-specific options.",
        add_help=False,  # We disable the default help to provide a custom message that includes script options.
    )
    up.add_argument("extra_args", nargs=argparse.REMAINDER, help="Arguments passed to run_gitlab_in_docker.sh")

    subparsers.add_parser(
        "down",
        help="Stop and remove the GitLab instance",
        description="Gracefully stop and remove the local GitLab infrastructure container.",
    )


def _dispatch_infra(args):
    """Executes infrastructure logic."""
    if args.command == "up":
        gitlab_up(args.extra_args)
    elif args.command == "down":
        gitlab_down()


def _add_qa_subcommands(subparsers_action):
    """Configures the 'lint', 'format', and 'test' commands under a subparser."""
    # QA -> Lint
    lint_parser = subparsers_action.add_parser(
        "lint",
        help="Execute parallel linters or a specific tool",
        description="Execute static analysis. Runs parallelized checks (Ruff, Mypy, etc.) or a specific tool with custom arguments.",
    )
    lint_parser.add_argument("linter", nargs="?", help="Linter name (ruff, codespell, bandit, etc.) or 'all'")
    lint_parser.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for the linter")

    # QA -> Format
    format_parser = subparsers_action.add_parser(
        "format",
        help="Auto-format code using Black",
        description="Auto-format Python source code using Black to maintain consistent project styling.",
    )
    format_parser.add_argument("extra_args", nargs=argparse.REMAINDER, help="Additional arguments for Black")

    # QA -> Test
    test_parser = subparsers_action.add_parser(
        "test",
        help="Run the pytest suite",
        description="Run the pytest suite. Supports full argument passthrough for filtering tests, generating coverage reports, or debugging.",
    )
    test_parser.add_argument("extra_args", nargs=argparse.REMAINDER, help="Arguments to pass directly to pytest")


def _dispatch_qa(args):
    """Executes the appropriate QA logic based on the parsed command."""
    if args.command == "lint":
        run_qa_logic(linter_name=args.linter, extra_args=args.extra_args)
    elif args.command == "format":
        format_code(args.extra_args)
    elif args.command == "test":
        run_test_logic(args.extra_args)


def main():
    """Main entry point for direct script execution."""
    _ensure_repo_context()
    parser = argparse.ArgumentParser(description="GitLabForm Development Toolkit")
    subparsers = parser.add_subparsers(dest="domain", help="Task domains")

    # Register Domains
    domains = {
        "workspace": (
            "Workspace and lifecycle management",
            DESC_WORKSPACE,
            _add_workspace_subcommands,
            _dispatch_workspace,
        ),
        "qa": ("Quality Assurance (linting, formatting, testing)", DESC_QA, _add_qa_subcommands, _dispatch_qa),
        "docs": ("Documentation management", DESC_DOCS, _add_docs_subcommands, _dispatch_docs),
        "package": ("Python package management", DESC_PACKAGE, _add_package_subcommands, _dispatch_package),
        "docker": ("Docker image management", DESC_DOCKER, _add_docker_subcommands, _dispatch_docker),
        "release": ("Artifact distribution (PyPI, Docker)", DESC_RELEASE, _add_release_subcommands, _dispatch_release),
        "gitlab-local": ("Local infrastructure orchestration", DESC_INFRA, _add_infra_subcommands, _dispatch_infra),
    }

    parsers = {}
    for name, (help_text, description, setup_fn, _) in domains.items():
        p = subparsers.add_parser(name, help=help_text, description=description)
        setup_fn(p.add_subparsers(dest="command"))
        parsers[name] = p

    args, extra = parser.parse_known_args()

    # Combine unknown arguments (flags) with the 'extra_args' list if it exists.
    # This applies when running via the main 'glf-dev' entrypoint.
    if hasattr(args, "extra_args") and extra:
        if args.extra_args is None:
            args.extra_args = extra
        else:
            args.extra_args = extra + args.extra_args

    if not args.domain:
        parser.print_help()
        sys.exit(0)

    if args.domain in domains:
        if not args.command:
            parsers[args.domain].print_help()
            sys.exit(0)
        domains[args.domain][3](args)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
