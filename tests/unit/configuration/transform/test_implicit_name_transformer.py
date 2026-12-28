from gitlabform.configuration import Configuration
from gitlabform.configuration.transform import (
    ImplicitNameTransformer,
)

_base_cfg = f"""
    projects_and_groups:
      "foo/bar":
        protected_environments:
          enforce: true
          foo:
            deploy_access_levels:
              - access_level: 40
    """


def test__transform_for_protected_environments():
    configuration = Configuration(config_string=_base_cfg)

    transformer = ImplicitNameTransformer()
    transformer.transform(configuration)

    expected_transformed_config_yaml = f"""
    {_base_cfg}
            name: foo
    """

    expected_transformed_config = Configuration(config_string=expected_transformed_config_yaml)

    assert configuration.config == expected_transformed_config.config


def test__transform_for_protected_environments_sanity_check():
    configuration = Configuration(config_string=_base_cfg)

    transformer = ImplicitNameTransformer()
    transformer.transform(configuration)

    expected_transformed_config_yaml = f"""
    {_base_cfg}
            name: blah
    """

    expected_transformed_config = Configuration(config_string=expected_transformed_config_yaml)

    assert configuration.config != expected_transformed_config.config


def test__transform_for_group_protected_environments():
    base_cfg = """
    projects_and_groups:
      "foo/*":
        group_protected_environments:
          enforce: true
          production:
            deploy_access_levels:
              - access_level: 40
    """
    configuration = Configuration(config_string=base_cfg)

    transformer = ImplicitNameTransformer()
    transformer.transform(configuration)

    expected_transformed_config_yaml = f"""
    {base_cfg}
            name: production
    """

    expected_transformed_config = Configuration(config_string=expected_transformed_config_yaml)

    assert configuration.config == expected_transformed_config.config
