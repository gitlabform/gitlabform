from logging import info

from gitlab.exceptions import GitlabDeleteError
from gitlab.v4.objects import Project, ProjectIntegration
from gitlabform.gitlab import PythonGitlab
from gitlabform.processors.abstract_processor import AbstractProcessor


class IntegrationsProcessor(AbstractProcessor):
    def __init__(self, gitlab: PythonGitlab):
        super().__init__("integrations", gitlab)

    def _get_current_state(self, project_and_group: str) -> dict:
        """Configured integrations keyed by their GitLab slug, for the dry-run diff."""
        project: Project = self.gl.get_project_by_path_cached(project_and_group)
        return {integration.name: integration.asdict() for integration in project.integrations.list(all=True)}

    def _get_desired_state(self, entity_config: dict) -> dict:
        """The config side of the diff: ``delete: true`` entries are removals, not settings."""
        return {name: settings for name, settings in entity_config.items() if not settings.get("delete")}

    def _process_configuration(self, project_and_group: str, configuration: dict):
        configured_integrations = configuration.get("integrations", {})
        project: Project = self.gl.get_project_by_path_cached(project_and_group)

        for integration in sorted(configured_integrations):
            gl_integration: ProjectIntegration = project.integrations.get(integration, lazy=True)

            if configured_integrations[integration].get("delete"):
                info(f"Deleting integration: {integration}")
                try:
                    gl_integration.delete()
                except GitlabDeleteError as e:
                    # If we get a 404 the integration does not exist, so we can ignore the error
                    if e.response_code == 404:
                        info(f"Integration {integration} does not exist, skipping deletion.")
                    else:
                        info(f"Failed to delete integration {integration}: {e}")
                        raise
            else:
                info(f"Setting integration: {integration}")
                project.integrations.update(integration, configured_integrations[integration])
