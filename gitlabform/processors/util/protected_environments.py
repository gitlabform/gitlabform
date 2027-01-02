from logging import error, info, warning
from typing import Any, Callable, Dict, List, Sequence, Tuple

ExistingProtectedEnvironment = Tuple[str, Dict[str, Any], Callable[[], Any]]

_DEPLOY_ACCESS_LEVEL_WRITABLE_KEYS: Tuple[str, ...] = (
    "access_level",
    "user_id",
    "group_id",
    "group_inheritance_type",
)
_APPROVAL_RULE_WRITABLE_KEYS: Tuple[str, ...] = (
    "access_level",
    "user_id",
    "group_id",
    "required_approvals",
    "group_inheritance_type",
)


def _sanitize_rules(rules: Any, writable_keys: Tuple[str, ...]) -> List[Dict[str, Any]]:
    if not isinstance(rules, list):
        return []
    sanitized: List[Dict[str, Any]] = []
    for rule in rules:
        if not isinstance(rule, dict):
            continue
        entry = {k: rule[k] for k in writable_keys if k in rule and rule[k] is not None}
        if entry:
            sanitized.append(entry)
    return sanitized


def _build_restore_payload(name: str, existing_env: Dict[str, Any]) -> Dict[str, Any]:
    payload: Dict[str, Any] = {"name": existing_env.get("name", name)}
    deploy_access_levels = _sanitize_rules(
        existing_env.get("deploy_access_levels"),
        _DEPLOY_ACCESS_LEVEL_WRITABLE_KEYS,
    )
    if deploy_access_levels:
        payload["deploy_access_levels"] = deploy_access_levels
    approval_rules = _sanitize_rules(
        existing_env.get("approval_rules"),
        _APPROVAL_RULE_WRITABLE_KEYS,
    )
    if approval_rules:
        payload["approval_rules"] = approval_rules
    elif existing_env.get("required_approval_count") is not None:
        payload["required_approval_count"] = existing_env["required_approval_count"]
    return payload


def sync_protected_environments(
    configuration_name: str,
    entity_path: str,
    configured_envs: Dict[str, Any],
    existing_envs: Sequence[ExistingProtectedEnvironment],
    create_env: Callable[[Dict[str, Any]], Any],
    needs_update: Callable[[Dict[str, Any], Dict[str, Any]], bool],
) -> None:
    # copy, so that popping control keys does not mutate the shared configuration,
    # which is reused when this method is retried
    envs_to_process: Dict[str, Any] = dict(configured_envs)
    enforce = envs_to_process.pop("enforce", False)
    envs_to_process.pop("skip", None)

    processed_names: set[str] = set()

    for entity_name, env_config in envs_to_process.items():
        name = env_config.get("name", entity_name)
        matching = next((env for env in existing_envs if env[0] == name), None)

        if env_config.get("delete", False):
            if matching:
                info(f"Deleting {entity_name} of {configuration_name} in {entity_path}")
                matching[2]()
            else:
                info(
                    f"Not deleting {entity_name} of {configuration_name} in {entity_path}," f" because it doesn't exist"
                )
            processed_names.add(name)
            continue

        # "delete" is a gitlabform control key, not an environment attribute: it must not
        # trigger an update on every run, nor be sent to the API
        env_payload = {k: v for k, v in env_config.items() if k != "delete"}
        if "name" not in env_payload:
            env_payload["name"] = name

        if matching:
            if needs_update(matching[1], env_payload):
                # Recreate because GitLab's update endpoint requires record IDs and _destroy
                # flags to replace access levels, and python-gitlab lacks an update method.
                info(f" * Recreating {entity_name} of {configuration_name} in {entity_path}")
                matching[2]()
                try:
                    create_env(env_payload)
                except Exception:
                    restore_payload = _build_restore_payload(name, matching[1])
                    warning(
                        f"Failed to recreate protected environment '{name}' of {configuration_name}"
                        f" in {entity_path}; attempting to restore previous protection."
                    )
                    try:
                        create_env(restore_payload)
                    except Exception as restore_exc:
                        error(
                            f"Failed to restore previous protected environment '{name}' of"
                            f" {configuration_name} in {entity_path}: {restore_exc}."
                            f" Recreate it manually with: {restore_payload}"
                        )
                    raise
            else:
                info(f" * {entity_name} of {configuration_name} in {entity_path}" f" doesn't need an update.")
        else:
            info(f" * Adding {entity_name} of {configuration_name} in {entity_path}")
            create_env(env_payload)
        processed_names.add(name)

    if enforce:
        for existing_name, _, delete_existing in existing_envs:
            if existing_name not in processed_names:
                info(
                    f"Deleting protected environment '{existing_name}' of {configuration_name}"
                    f" in {entity_path} as it's not in config and enforce is set to true."
                )
                delete_existing()
