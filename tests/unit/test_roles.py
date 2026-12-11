"""Unit tests for role-to-i18n-key derivation in ina_ground_control.constants.roles."""

from ina_ground_control.constants.roles import Permission, role_description_key


def test_strips_ground_control_prefix_and_dots_the_rest():
    assert (
        role_description_key("ground-control:project:create")
        == "roles.project.create.description"
    )


def test_leaves_unprefixed_names_untouched_besides_dotting():
    assert role_description_key("project:create") == "roles.project.create.description"


def test_handles_name_without_any_colon():
    assert role_description_key("admin") == "roles.admin.description"


def test_every_permission_maps_to_a_unique_key():
    keys = [role_description_key(permission.value) for permission in Permission]

    assert len(keys) == len(set(keys))
    for key in keys:
        assert key.startswith("roles.")
        assert key.endswith(".description")
