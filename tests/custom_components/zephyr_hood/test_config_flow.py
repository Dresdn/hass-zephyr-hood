"""Tests for Zephyr Range Hood config flow."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from custom_components.zephyr_hood.api import ZephyrAuthError, ZephyrDeviceInfo
from custom_components.zephyr_hood.const import (
    COGNITO_APP_CLIENT_ID,
    COGNITO_APP_CLIENT_SECRET,
    COGNITO_IDENTITY_POOL_ID,
    COGNITO_USER_POOL_ID,
    CONF_COGNITO_CLIENT_ID,
    CONF_COGNITO_CLIENT_SECRET,
    CONF_COGNITO_IDENTITY_POOL_ID,
    CONF_COGNITO_USER_POOL_ID,
    CONF_GEMTEKS_BASE_URL,
    CONF_IOT_ENDPOINT,
    CONF_PASSWORD,
    CONF_SHADOW_COMMAND_SECTION,
    CONF_USERNAME,
    DOMAIN,
    GEMTEKS_BASE_URL,
    IOT_ENDPOINT,
    SHADOW_COMMAND_SECTION_DESIRED,
    SHADOW_COMMAND_SECTION_REPORTED,
)
from homeassistant import config_entries
from homeassistant.data_entry_flow import FlowResultType


@pytest.fixture(autouse=True)
def _auto_enable_custom_integrations(enable_custom_integrations):
    """Enable custom integrations for all tests in this module."""
    return


DEFAULT_OPTIONS = {
    CONF_IOT_ENDPOINT: IOT_ENDPOINT,
    CONF_GEMTEKS_BASE_URL: GEMTEKS_BASE_URL,
    CONF_COGNITO_USER_POOL_ID: COGNITO_USER_POOL_ID,
    CONF_COGNITO_CLIENT_ID: COGNITO_APP_CLIENT_ID,
    CONF_COGNITO_CLIENT_SECRET: COGNITO_APP_CLIENT_SECRET,
    CONF_COGNITO_IDENTITY_POOL_ID: COGNITO_IDENTITY_POOL_ID,
    CONF_SHADOW_COMMAND_SECTION: SHADOW_COMMAND_SECTION_REPORTED,
}


async def _setup_counting_setups(hass, mock_config_entry, mock_zephyr_client):
    """Set up the entry and return a list that grows by one on every setup."""
    setups = []

    def _new_client(**kwargs):
        setups.append(kwargs)
        return mock_zephyr_client

    patcher = patch(
        "custom_components.zephyr_hood.ZephyrClient", side_effect=_new_client
    )
    patcher.start()
    mock_config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_config_entry.entry_id)
    await hass.async_block_till_done()
    assert len(setups) == 1
    return setups, patcher


async def test_user_step_single_device(
    hass, mock_zephyr_client, mock_username, mock_password, mock_device_info
):
    """Config flow succeeds and creates an entry for a single device."""
    with (
        patch(
            "custom_components.zephyr_hood.config_flow.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
        patch(
            "custom_components.zephyr_hood.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        assert result["type"] == FlowResultType.FORM
        assert result["step_id"] == "user"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {
                "username": mock_username,
                "password": mock_password,
            },
        )
        await hass.async_block_till_done()
    expected_title = (
        f"Zephyr {mock_device_info.model_name} ({mock_device_info.serial_number})"
    )
    assert result["title"] == expected_title
    assert result["data"]["username"] == mock_username
    assert result["data"]["thing_name"] == mock_device_info.thing_name


async def test_user_step_invalid_auth(hass, mock_username):
    """Config flow shows error on bad credentials."""
    mock_client = MagicMock()
    mock_client.authenticate.side_effect = ZephyrAuthError("bad creds")

    with patch(
        "custom_components.zephyr_hood.config_flow.ZephyrClient",
        return_value=mock_client,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": mock_username, "password": "wrong"},
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"]["base"] == "invalid_auth"


async def test_user_step_no_devices(hass, mock_username, mock_password):
    """Config flow shows error when account has no devices."""
    mock_client = MagicMock()
    mock_client.authenticate.return_value = None
    mock_client.get_devices.return_value = []

    with patch(
        "custom_components.zephyr_hood.config_flow.ZephyrClient",
        return_value=mock_client,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": mock_username, "password": mock_password},
        )

    assert result["type"] == FlowResultType.FORM
    assert result["errors"]["base"] == "no_devices"


async def test_unique_config_entry_aborts_duplicate(
    hass, mock_zephyr_client, mock_username, mock_password
):
    """Attempting to add the same device twice aborts the flow."""
    with (
        patch(
            "custom_components.zephyr_hood.config_flow.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
        patch(
            "custom_components.zephyr_hood.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
    ):
        # First setup
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": mock_username, "password": mock_password},
        )

        # Second attempt with same device
        result2 = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result2 = await hass.config_entries.flow.async_configure(
            result2["flow_id"],
            {"username": mock_username, "password": mock_password},
        )

    assert result2["type"] == FlowResultType.ABORT
    assert result2["reason"] == "already_configured"


async def test_reauth_flow_success(hass, mock_config_entry, mock_zephyr_client):
    """Reauthentication flow succeeds with new password."""
    mock_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.zephyr_hood.config_flow.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
        patch(
            "custom_components.zephyr_hood.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
    ):
        result = await mock_config_entry.start_reauth_flow(hass)
        assert result["step_id"] == "reauth_confirm"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"password": "new_password"},
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"


async def test_reconfigure_flow_success(
    hass, mock_config_entry, mock_zephyr_client, mock_username
):
    """Reconfigure flow succeeds and updates entry."""
    mock_config_entry.add_to_hass(hass)

    with (
        patch(
            "custom_components.zephyr_hood.config_flow.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
        patch(
            "custom_components.zephyr_hood.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
    ):
        result = await mock_config_entry.start_reconfigure_flow(hass)
        assert result["step_id"] == "reconfigure"

        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {"username": mock_username, "password": "updated_pass"},
        )
        await hass.async_block_till_done()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"


async def test_user_step_multiple_devices(
    hass, mock_zephyr_client, mock_device_info, mock_username, mock_password
):
    """When multiple devices are found, the user is prompted to choose one."""
    second_device = ZephyrDeviceInfo(
        thing_name="second_thing",
        model_name="ZZ9999XX",
        serial_number="9999999ZZZ",
        mac_address="AA:BB:CC:DD:EE:FF",
    )
    mock_zephyr_client.get_devices.return_value = [mock_device_info, second_device]

    with patch(
        "custom_components.zephyr_hood.config_flow.ZephyrClient",
        return_value=mock_zephyr_client,
    ):
        result = await hass.config_entries.flow.async_init(
            "zephyr_hood", context={"source": "user"}
        )
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"],
            {CONF_USERNAME: mock_username, CONF_PASSWORD: mock_password},
        )

    # Should advance to device selection step
    assert result["type"] == "form"
    assert result["step_id"] == "device"


async def test_options_flow(hass, mock_config_entry, mock_zephyr_client):
    """Options flow presents a form with backend override fields."""
    mock_config_entry.add_to_hass(hass)
    with (
        patch(
            "custom_components.zephyr_hood.ZephyrClient",
            return_value=mock_zephyr_client,
        ),
        patch(
            "custom_components.zephyr_hood.coordinator.ZephyrCoordinator"
            "._async_update_data",
            return_value=mock_zephyr_client.get_device_state.return_value,
        ),
    ):
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    result = await hass.config_entries.options.async_init(mock_config_entry.entry_id)
    assert result["type"] == FlowResultType.FORM
    assert result["step_id"] == "init"


async def test_reauth_reloads_entry_exactly_once(
    hass, mock_config_entry, mock_zephyr_client, caplog
):
    """A successful reauth reloads once and trips no HA deprecation warning."""
    setups, patcher = await _setup_counting_setups(
        hass, mock_config_entry, mock_zephyr_client
    )
    try:
        with patch(
            "custom_components.zephyr_hood.config_flow.ZephyrClient",
            return_value=mock_zephyr_client,
        ):
            result = await mock_config_entry.start_reauth_flow(hass)
            result = await hass.config_entries.flow.async_configure(
                result["flow_id"], {CONF_PASSWORD: "new_password"}
            )
            await hass.async_block_till_done()
    finally:
        patcher.stop()

    assert result["type"] == FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert mock_config_entry.data[CONF_PASSWORD] == "new_password"
    assert len(setups) == 2
    assert setups[-1]["password"] == "new_password"
    assert "update listener" not in caplog.text


async def test_options_change_reloads_entry_exactly_once(
    hass, mock_config_entry, mock_zephyr_client, caplog
):
    """Saving changed options reloads the entry with the new settings."""
    setups, patcher = await _setup_counting_setups(
        hass, mock_config_entry, mock_zephyr_client
    )
    try:
        result = await hass.config_entries.options.async_init(
            mock_config_entry.entry_id
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            DEFAULT_OPTIONS
            | {CONF_SHADOW_COMMAND_SECTION: SHADOW_COMMAND_SECTION_DESIRED},
        )
        await hass.async_block_till_done()
    finally:
        patcher.stop()

    assert result["type"] == FlowResultType.CREATE_ENTRY
    assert len(setups) == 2
    assert setups[-1]["shadow_command_section"] == SHADOW_COMMAND_SECTION_DESIRED
    assert "update listener" not in caplog.text


async def test_options_flow_rejects_plain_http_base_url(
    hass, mock_config_entry, mock_zephyr_client
):
    """The options flow refuses a Gemteks URL that is not https://."""
    setups, patcher = await _setup_counting_setups(
        hass, mock_config_entry, mock_zephyr_client
    )
    try:
        result = await hass.config_entries.options.async_init(
            mock_config_entry.entry_id
        )
        result = await hass.config_entries.options.async_configure(
            result["flow_id"],
            DEFAULT_OPTIONS | {CONF_GEMTEKS_BASE_URL: "http://example.com/prod"},
        )
        await hass.async_block_till_done()
    finally:
        patcher.stop()

    assert result["type"] == FlowResultType.FORM
    assert result["errors"] == {CONF_GEMTEKS_BASE_URL: "https_required"}
    assert mock_config_entry.options == {}
    assert len(setups) == 1
