"""Module containing test cases for the DiagralAPI."""

from datetime import UTC, datetime
import hashlib
import hmac
import logging
import os
import re
import sys
import traceback
from types import SimpleNamespace, TracebackType
from typing import Any, Self
from unittest.mock import AsyncMock, Mock, patch

import aiohttp
import pytest

from pydiagral.exceptions import (
    APIKeyCreationError,
    APIValidationError,
    ClientError,
    ConfigurationError,
    DiagralAPIError,
    ModelValidationError,
    PinCodeError,
    ServerError,
    SessionError,
    SystemBusyError,
)

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "../src")))
import json

from pydiagral import (
    AuthenticationError,
    DiagralAPI,
    ValidationError,
    api as api_module,
    models,
)
from pydiagral.constants import (
    ISSUES_URL,
    MAX_UNEXPECTED_DATA,
    REDACTED,
    WEBHOOK_VERIFICATION_EVENT,
)
from pydiagral.models import (
    AlarmConfiguration,
    Anomalies,
    AnomalyDetail,
    AnomalyName,
    ApiKeys,
    ApiKeyWithSecret,
    Cameras,
    CentralInformation,
    ConnectionState,
    DeviceList,
    FirmwareModel,
    Group,
    LoginResponse,
    Rude,
    Rudes,
    SystemApiKeys,
    SystemDetails,
    SystemStatus,
    Webhook,
    WebHookNotification,
)
from pydiagral.utils import (
    generate_hmac_signature,
    mask_text,
    redact,
    schema_key,
    shape,
)

# Logger configuration
api_logger = logging.getLogger("pydiagral.api")
api_logger.setLevel(logging.DEBUG)
handler = logging.StreamHandler()
handler.setLevel(logging.DEBUG)
formatter = logging.Formatter("%(asctime)s - %(name)s - %(levelname)s - %(message)s")
handler.setFormatter(formatter)
api_logger.addHandler(handler)

# Sample configuration data
USERNAME = "test_email@example.com"
PASSWORD = "test_password"
SERIAL_ID = "0123456789ABCD"
API_KEY = "test_api_key"
SECRET_KEY = "test_secret_key"
PIN_CODE = "1234"
FAKE_TOKEN = "test_fake_token"
WEBHOOK_URL = "https://hook.example.com/webhook"


def load_sample(file_name):
    """Load configuration from a JSON file."""
    config_path = os.path.join(os.path.dirname(__file__), "./data", file_name)
    with open(config_path) as file:
        return json.load(file)


###############################
# DiagralAPI Login Test Cases #
###############################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_success_login(mock_request):
    """Test the successful login functionality of the DiagralAPI.

    This test mocks the request to the login endpoint and verifies that the
    access token is correctly set in the DiagralAPI instance.

    Args:
        mock_request (Mock): A mock object to simulate the request and response.

    Assertions:
        Asserts that the access token in the DiagralAPI instance is set to "fake_token".

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        assert diagral._DiagralAPI__access_token == FAKE_TOKEN  # noqa: SLF001


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_success_first_login(mock_request):
    """Test the successful login functionality of the DiagralAPI.

    This test mocks the request to the login endpoint and verifies that the
    access token is correctly set in the DiagralAPI instance.

    Args:
        mock_request (Mock): A mock object to simulate the request and response.

    Assertions:
        Asserts that the access token in the DiagralAPI instance is set to "fake_token".

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        assert diagral._DiagralAPI__access_token == FAKE_TOKEN  # noqa: SLF001


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_invalid_login(mock_request):
    """Test the login functionality with invalid credentials.

    This test simulates an invalid login attempt by setting the side effect of
    the mock_request to raise an AuthenticationError. It then verifies that
    the AuthenticationError is raised when attempting to log in with invalid
    credentials using the DiagralAPI.

    Args:
        mock_request (Mock): A mock object for simulating the request.

    Raises:
        AuthenticationError: If the login credentials are invalid.

    """
    mock_request.side_effect = AuthenticationError("Invalid credentials")
    with pytest.raises(AuthenticationError):
        async with DiagralAPI(
            username="invalid_email@example.com",
            password="invalid_password",
            serial_id=SERIAL_ID,
            apikey=API_KEY,
            secret_key=SECRET_KEY,
            pincode=PIN_CODE,
        ) as diagral:
            await diagral.login()


@pytest.mark.parametrize(
    ("kwargs", "vendor"),
    [
        ({}, "DIAGRAL"),
        ({"vendor": "DAITEM"}, "DAITEM"),
        ({"vendor": "eDaitem"}, "EDAITEM"),
    ],
    ids=["default", "daitem", "mixed-case"],
)
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_login_sends_vendor(mock_request, kwargs, vendor):
    """Test that login authenticates against the configured brand."""
    mock_request.return_value = ({"access_token": FAKE_TOKEN}, 200)
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID, **kwargs
    ) as diagral:
        await diagral.login()

    method, endpoint = mock_request.call_args.args
    assert (method, endpoint) == ("POST", f"users/authenticate/login?vendor={vendor}")
    assert diagral.vendor == vendor


@pytest.mark.parametrize("vendor", ["SOMFY", "", None, 1])
def test_invalid_vendor_is_rejected(vendor):
    """Test that a brand the login endpoint does not accept raises ConfigurationError."""
    with pytest.raises(ConfigurationError, match="vendor must be one of"):
        DiagralAPI(
            username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID, vendor=vendor
        )


def test_vendor_is_keyword_only():
    """Test that adding vendor did not change the positional signature."""
    with pytest.raises(TypeError):
        DiagralAPI(USERNAME, PASSWORD, SERIAL_ID, None, None, None, "DAITEM")


################################
# DiagralAPI APIKey Test Cases #
################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_set_apikey(mock_request):
    """Test the `set_apikey` method of the `DiagralAPI` class.

    This test simulates the process of setting an API key by mocking the responses
    for login, set_apikey, and validate_apikey requests. It verifies that the
    `set_apikey` method correctly retrieves and returns the expected API key and
    secret key.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Assertions:
        - The `api_key` returned by `set_apikey` matches the expected `API_KEY`.
        - The `secret_key` returned by `set_apikey` matches the expected `SECRET_KEY`.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"api_key": API_KEY, "secret_key": SECRET_KEY},
            200,
        ),  # Response for set_apikey
        (
            {"api_keys": [{"api_key": API_KEY}, {"api_key": "random_key"}]},
            200,
        ),  # Response for validate_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        api_keys: ApiKeyWithSecret = await diagral.set_apikey()
        assert isinstance(api_keys, ApiKeyWithSecret)
        assert api_keys.api_key == API_KEY
        assert api_keys.secret_key == SECRET_KEY


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_set_apikey_with_invalid_user_rights(mock_request):
    """Test the `set_apikey` method of the `DiagralAPI` class when the user has invalid permissions.

    This test simulates the scenario where a user with invalid permissions tries to set an API key.
    It mocks the `mock_request` to raise an `APIKeyCreationError` indicating that the user does not have the right permissions.

    Args:
        mock_request (Mock): A mock object for simulating API requests.

    Raises:
        APIKeyCreationError: If the user does not have the right permissions.

    """

    mock_request.side_effect = APIKeyCreationError(
        "The user does not have the right permissions"
    )
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        APIKeyCreationError(
            "The user does not have the right permissions"
        ),  # Response for set_apikey
    ]
    async with DiagralAPI(
        username="invalid_email@example.com",
        password="invalid_password",
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(APIKeyCreationError):
            await diagral.set_apikey()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_validate_apikey(mock_request):
    """Test the validate_apikey method of the DiagralAPI class.

    This test uses a mock request to simulate the responses from the API.
    It first simulates a successful login response with an access token,
    and then simulates a response for the validate_apikey method with a list of API keys.

    Args:
        mock_request (MagicMock): A mock object to simulate API requests and responses.

    Assertions:
        The test does not contain explicit assertions but ensures that the
        validate_apikey method can be called without errors after a successful login.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"api_keys": [{"api_key": API_KEY}, {"api_key": "random_key"}]},
            200,
        ),  # Response for validate_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.validate_apikey()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_validate_apikey_specific(mock_request):
    """Test the `validate_apikey` method of the `DiagralAPI` class with a specific API key.

    This test mocks the `mock_request` to simulate the responses for the login and
    validate_apikey API calls. It verifies that the `validate_apikey` method works
    correctly when provided with a specific API key.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Side Effects:
        Sets the side effects for the `mock_request` to return predefined responses
        for the login and validate_apikey API calls.

    Raises:
        AssertionError: If the `validate_apikey` method does not behave as expected.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"api_keys": [{"api_key": API_KEY}, {"api_key": "random_key"}]},
            200,
        ),  # Response for validate_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.validate_apikey(API_KEY)


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_validate_apikey_not_existing(mock_request):
    """Test the `validate_apikey` method of the `DiagralAPI` class when the API key does not exist.

    This test mocks the responses for the login and validate_apikey requests. It first simulates a successful login
    response and then simulates a response for the validate_apikey request with a list of API keys that do not match
    the provided API key. The test expects an `APIValidationError` to be raised when the `validate_apikey` method
    is called with a non-existing API key.

    Args:
        mock_request (MagicMock): A mock object to simulate HTTP requests and responses.

    Raises:
        APIValidationError: If the API key validation fails.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"api_keys": [{"api_key": "random_key1"}, {"api_key": "random_key2"}]},
            200,
        ),  # Response for validate_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(APIValidationError):
            await diagral.validate_apikey()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_validate_apikey_with_invalid_user_rights(mock_request):
    """Test the `validate_apikey` method of the `DiagralAPI` class when the user does not have the right permissions.

    This test simulates the scenario where the user attempts to validate an API key but lacks the necessary permissions.
    It uses a mock request to simulate the responses from the API.

    Args:
        mock_request (MagicMock): A mock object to simulate API responses.

    Raises:
        AuthenticationError: If the user does not have the right permissions to validate the API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        AuthenticationError(
            "The user does not have the right permissions"
        ),  # Response for validate_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.validate_apikey()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_delete_apikey(mock_request):
    """Test the deletion of an API key using the DiagralAPI.

    This test mocks the responses for the login and delete_apikey requests.
    It verifies that the API key and secret key are set to None after deletion.

    Args:
        mock_request (MagicMock): A mock object to simulate API responses.

    Side Effects:
        Sets the side_effect attribute of mock_request to simulate API responses.

    Assertions:
        Asserts that the API key and secret key are None after calling delete_apikey.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        ({}, 200),  # Response for delete_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.delete_apikey()
        assert diagral._DiagralAPI__apikey is None  # noqa: SLF001
        assert diagral._DiagralAPI__secret_key is None  # noqa: SLF001


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_delete_apikey_specific(mock_request):
    """Test the deletion of a specific API key using the DiagralAPI.

    This test mocks the responses for the login and delete_apikey requests.
    It verifies that the delete_apikey method is called successfully after logging in.

    Args:
        mock_request (MagicMock): A mock object to simulate API responses.

    Side Effects:
        Sets the side_effect attribute of mock_request to simulate API responses.

    Assertions:
        Ensures that the delete_apikey method is called without errors.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        ({}, 200),  # Response for delete_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.delete_apikey(API_KEY)


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_delete_apikey_with_validation_error(mock_request):
    """Test the `delete_apikey` method of the `DiagralAPI` class when a validation error occurs.

    This test simulates the scenario where the `delete_apikey` method raises a `ValidationError`.
    It uses a mock request to simulate the responses for the login and delete_apikey methods.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Raises:
        ValidationError: If the `delete_apikey` method raises a validation error.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        ValidationError("Validation Error"),  # Response for delete_apikey
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(ValidationError):
            await diagral.delete_apikey()


#################################
# DiagralAPI Systems Test Cases #
#################################

OTHER_SERIAL_ID = "OTHERSERIAL"
SYSTEMS_SAMPLE = [
    {"serial_id": SERIAL_ID, "api_keys": [API_KEY, "other_api_key"]},
    {"serial_id": OTHER_SERIAL_ID, "api_keys": []},
]


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_systems(mock_request):
    """Test that get_systems logs in, then lists the account's systems and their keys."""
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),
        (SYSTEMS_SAMPLE, 200),
    ]
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        systems = await diagral.get_systems()

    assert systems == [
        SystemApiKeys(serial_id=SERIAL_ID, api_keys=[API_KEY, "other_api_key"]),
        SystemApiKeys(serial_id=OTHER_SERIAL_ID, api_keys=[]),
    ]
    method, endpoint = mock_request.call_args.args
    assert (method, endpoint) == ("GET", "users/systems")
    assert mock_request.call_args.kwargs["headers"] == {
        "Authorization": f"Bearer {FAKE_TOKEN}"
    }
    assert mock_request.call_args.kwargs["list_body"] is True


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_systems_debug_log_redacts_keys_and_serials(mock_request, caplog):
    """Test that the debug log of get_systems shows neither API keys nor serials."""
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),
        (SYSTEMS_SAMPLE, 200),
    ]
    with caplog.at_level(logging.DEBUG, logger="pydiagral"):
        async with DiagralAPI(
            username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
        ) as diagral:
            await diagral.get_systems()

    assert "2 systems" in caplog.text
    for secret in (API_KEY, "other_api_key", SERIAL_ID, OTHER_SERIAL_ID):
        assert secret not in caplog.text


@pytest.mark.parametrize(
    "body", [{"serial_id": SERIAL_ID}, ["not-an-object"]], ids=["object", "string-item"]
)
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_systems_with_malformed_response(mock_request, body):
    """Test that a systems item that is not an object raises ModelValidationError."""
    mock_request.side_effect = [({"access_token": FAKE_TOKEN}, 200), (body, 200)]
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with pytest.raises(ModelValidationError):
            await diagral.get_systems()


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_systems_without_serial_id(mock_request):
    """Test that a client created without serial_id can log in and list the systems."""
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),
        (SYSTEMS_SAMPLE, 200),
    ]
    async with DiagralAPI(USERNAME, PASSWORD) as diagral:
        assert diagral.serial_id is None
        systems = await diagral.get_systems()

    assert [system.serial_id for system in systems] == [SERIAL_ID, OTHER_SERIAL_ID]


@pytest.mark.parametrize(
    "call",
    [
        lambda api: api.get_configuration(),
        lambda api: api.get_system_status(),
        lambda api: api.get_webhook(),
        lambda api: api.set_apikey(),
        lambda api: api.validate_apikey(),
        lambda api: api.delete_apikey(),
    ],
    ids=["configuration", "status", "webhook", "set-key", "validate-key", "delete-key"],
)
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_calls_needing_serial_id_raise_configuration_error(mock_request, call):
    """Test that a call needing the serial fails before reaching the system without one."""
    mock_request.return_value = ({"access_token": FAKE_TOKEN}, 200)
    async with DiagralAPI(
        USERNAME, PASSWORD, apikey=API_KEY, secret_key=SECRET_KEY, pincode=PIN_CODE
    ) as diagral:
        with pytest.raises(ConfigurationError, match="serial_id is required"):
            await call(diagral)

    for request in mock_request.call_args_list:
        assert request.args[1] == "users/authenticate/login?vendor=DIAGRAL"


@pytest.mark.parametrize(
    "serial_id",
    ["", 123, "test_serial_id", "0123456789ABC", "0123456789ABCDE", "0123456789ABCG"],
    ids=["empty", "not-a-string", "not-hex", "13-chars", "15-chars", "non-hex-char"],
)
def test_invalid_serial_id_is_rejected(serial_id):
    """Test that a serial that Diagral would refuse is rejected before any call."""
    with pytest.raises(
        ConfigurationError, match="serial_id must be 14 hexadecimal characters"
    ) as caught:
        DiagralAPI(username=USERNAME, password=PASSWORD, serial_id=serial_id)
    # A serial is an identifier: the message must not repeat it.
    if serial_id:
        assert str(serial_id) not in str(caught.value)


@pytest.mark.parametrize(
    "serial_id",
    ["0123456789ABCD", "0123456789abcd", " 0123456789aBcD\n"],
    ids=["upper", "lower", "mixed-with-spaces"],
)
async def test_serial_id_is_upper_cased(serial_id: str) -> None:
    """Test that the serial is sent upper-cased, the form Diagral keys systems on."""
    api = DiagralAPI(USERNAME, PASSWORD, serial_id, API_KEY, SECRET_KEY)
    assert api.serial_id == "0123456789ABCD"
    install_response(api, 200, load_sample("configuration_sample.json"))
    await api.get_configuration()
    method, url = api.session.request.call_args.args
    assert method == "GET"
    assert url.endswith("/v1/systems/0123456789ABCD/configurations")
    headers = api.session.request.call_args.kwargs["headers"]
    expected = hmac.new(
        SECRET_KEY.encode(),
        f"{headers['X-TIMESTAMP']}.0123456789ABCD.{API_KEY}".encode(),
        hashlib.sha256,
    ).hexdigest()
    assert headers["X-HMAC"] == expected


def test_serial_id_may_be_omitted() -> None:
    """Test that a client without serial is still allowed, to list the systems."""
    assert DiagralAPI(USERNAME, PASSWORD).serial_id is None


#######################################
# DiagralAPI Configuration Test Cases #
#######################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_configuration(mock_request):
    """Test the `get_configuration` method of the `DiagralAPI` class.

    This test uses a mock request to simulate the API responses for login and
    getting the configuration. It verifies that the configuration retrieved
    has the expected alarm name.

    Args:
        mock_request (Mock): A mock object to simulate API requests and responses.

    Assertions:
        - The alarm name in the configuration should be "Sample Alarm".
        - The loop alert for the first sensor should be False

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            load_sample("configuration_sample.json"),
            200,
        ),  # Response for get_configuration
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        configuration = await diagral.get_configuration()
        assert configuration.alarm.name == "Sample Alarm"
        assert not configuration.sensors[0].anomalies.loop_alert


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_configuration_box_firmwares(mock_request):
    """Test that the box firmware versions the API sends are all kept."""
    mock_request.return_value = (load_sample("configuration_sample.json"), 200)
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        configuration = await diagral.get_configuration()

    firmwares = configuration.alarm.box.firmwares
    assert (firmwares.box, firmwares.boxradio, firmwares.plugknx) == (
        "1.6.0",
        "2.1.0",
        "1.4.2",
    )


def test_firmware_model_plug():
    """Test that the plug firmware version is read from its `PLUG` key."""
    assert models.FirmwareModel.from_dict({"PLUG": "3.0.1"}).plug == "3.0.1"


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_configuration_without_apikey(mock_request):
    """Test the `get_configuration` method of the `DiagralAPI` class when no API key is provided.

    This test simulates the scenario where the user attempts to get the configuration
    without providing an API key and secret key. It mocks the responses for the login
    and get_configuration methods to raise an AuthenticationError.

    Args:
        mock_request (MagicMock): A mock object to simulate API responses.

    Raises:
        AuthenticationError: If the API key and secret key are not provided.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        AuthenticationError(
            "API key and secret key required to get configuration"
        ),  # Response for get_configuration
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.get_configuration()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_configuration_with_validation_error(mock_request):
    """Test the `get_configuration` method of the `DiagralAPI` class when no API key is provided.

    This test simulates the scenario where the `get_configuration` method is called without an API key,
    and it is expected to raise a `ValidationError`.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Side Effects:
        - The first call to `mock_request` simulates a successful login response with a fake access token.
        - The second call to `mock_request` simulates a `ValidationError` when attempting to get the configuration.

    Assertions:
        - Asserts that a `ValidationError` is raised when `get_configuration` is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        ValidationError("Validation Error"),  # Response for get_configuration
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(ValidationError):
            await diagral.get_configuration()


@pytest.mark.parametrize(
    ("alarm", "expected"),
    [({"name": "Sample Alarm"}, "Sample Alarm"), ({"name": None}, None), (None, None)],
    ids=["named", "unnamed", "no-alarm"],
)
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_alarm_name(mock_request, alarm, expected):
    """Test that `get_alarm_name` returns the configured name, or None without one."""
    configuration = load_sample("configuration_sample.json")
    configuration["alarm"] = alarm
    mock_request.return_value = (configuration, 200)
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        assert await diagral.get_alarm_name() == expected
    mock_request.assert_awaited_once()


#####################################
# DiagralAPI Device Type Test Cases #
#####################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_device_infos(mock_request):
    """Test the `get_device_infos` method of the `DiagralAPI` class.

    This test uses a mock request to simulate the responses from the API for login and get_configuration.
    It verifies that the `get_device_infos` method returns a `DeviceList` object and checks the labels
    of the first command, sensor, and siren in the list.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Assertions:
        - The returned `devices_infos` is an instance of `DeviceList`.
        - The label of the first command in `devices_infos` is "COMMAND1".
        - The label of the first sensor in `devices_infos` is "SENSOR1".
        - The label of the first siren in `devices_infos` is "SIREN1".

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            load_sample("configuration_sample.json"),
            200,
        ),  # Response for get_configuration
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.get_configuration()
        devices_infos = await diagral.get_devices_info()
        assert isinstance(devices_infos, DeviceList)
        assert devices_infos.commands[0].label == "COMMAND1"
        assert devices_infos.sensors[0].label == "SENSOR1"
        assert devices_infos.sirens[0].label == "SIREN1"


# Built from the OpenAPI `CameraModel`: no camera answer has been seen yet.
CAMERA = {
    "uid": "camera-uid",
    "name": "Garden",
    "type": "OUTDOOR",
    "group": 2,
    "index": 0,
    "installationDate": "2024-01-02T03:04:05+00:00",
}


@pytest.fixture
def unannounced_features(monkeypatch: pytest.MonkeyPatch) -> None:
    """Forget which untested features were already announced."""
    monkeypatch.setattr(api_module, "_ANNOUNCED_UNTESTED", set())


async def _configuration_with(cameras: list | None) -> tuple[DiagralAPI, list]:
    """Return a client whose configuration was read twice, and the patched mock."""
    payload = load_sample("configuration_sample.json") | {"cameras": cameras}
    diagral = DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    )
    diagral.session = SimpleNamespace(closed=False)
    with patch.object(
        diagral, "_request", new=AsyncMock(return_value=(payload, 200))
    ) as request:
        await diagral.get_configuration()
        await diagral.get_configuration()
    return diagral, request


async def test_get_configuration_parses_cameras_as_documented(
    unreported_fields: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that a camera is read with the fields the OpenAPI `CameraModel` lists."""
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        diagral, _ = await _configuration_with([CAMERA])

    camera = diagral.alarm_configuration.cameras[0]
    assert isinstance(camera, Cameras)
    assert (camera.uid, camera.name, camera.type) == ("camera-uid", "Garden", "OUTDOOR")
    assert (camera.group, camera.index) == (2, 0)
    assert camera.installation_date == datetime(2024, 1, 2, 3, 4, 5, tzinfo=UTC)
    assert camera.label == "Garden"
    assert not [r for r in caplog.records if r.name == "pydiagral.models"]


async def test_get_devices_info_labels_cameras_by_name() -> None:
    """Test that `get_devices_info()` takes a camera's label from its name."""
    diagral, _ = await _configuration_with([CAMERA, {"index": 1}])

    devices_infos = await diagral.get_devices_info()

    assert [(c.index, c.label) for c in devices_infos.cameras] == [
        (0, "Garden"),
        (1, None),
    ]


@pytest.mark.parametrize(
    ("cameras", "announced"),
    [([CAMERA], True), ([], False), (None, False)],
    ids=["cameras", "empty", "absent"],
)
async def test_cameras_are_announced_as_untested_once(
    unannounced_features: None,
    caplog: pytest.LogCaptureFixture,
    cameras: list | None,
    announced: bool,
) -> None:
    """Test that a configuration with cameras logs one warning asking for feedback."""
    with caplog.at_level(logging.WARNING, logger="pydiagral.api"):
        await _configuration_with(cameras)

    notices = [r for r in caplog.records if "camera" in r.getMessage().lower()]
    assert len(notices) == (1 if announced else 0)
    if announced:
        assert ISSUES_URL in notices[0].getMessage()


########################################
# DiagralAPI System Details Test Cases #
########################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_system_details(mock_request):
    """Test the `get_system_details` method of the `DiagralAPI` class.

    This test mocks the responses for the login and get_system_details API calls.
    It verifies that the `get_system_details` method returns an instance of `SystemDetails`
    with the expected attributes.

    Args:
        mock_request (MagicMock): A mock object to simulate API responses.

    Assertions:
        - The returned `system_details` is an instance of `SystemDetails`.
        - The `device_type` attribute of `system_details` is "PLUG_IP~DIAGRAL".
        - The `ip_address` attribute of `system_details` is "1.1.1.1".

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            load_sample("system_details_sample.json"),
            200,
        ),  # Response for get_system_details
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        system_details = await diagral.get_system_details()
        assert isinstance(system_details, SystemDetails)
        assert system_details.device_type == "PLUG_IP~DIAGRAL"
        assert system_details.ip_address == "1.1.1.1"
        assert [
            system_details.is_alarm_file_present,
            system_details.is_mjpeg_archive_video_supported,
            system_details.is_mass_storage_present,
            system_details.is_remote_startup_shutdown_allowed,
            system_details.is_video_password_protected,
        ] == [False] * 5
        assert system_details.is_alarm_file_present is False


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_system_details_without_apikey(mock_request):
    """Test the `get_system_details` method of the `DiagralAPI` class without providing an API key.

    This test mocks the request to simulate a successful login response and then attempts to call
    the `get_system_details` method. It expects an `AuthenticationError` to be raised due to the
    missing API key.

    Args:
        mock_request (MagicMock): A mock object to simulate HTTP requests.

    Raises:
        AuthenticationError: If the `get_system_details` method is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.get_system_details()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_system_details_without_pincode(mock_request):
    """Test the `get_system_details` method of the `DiagralAPI` class without providing a pincode.

    This test mocks the request to simulate the login response and checks if the `get_system_details`
    method raises an `AuthenticationError` when called without a pincode.

    Args:
        mock_request (MagicMock): Mock object to simulate API requests.

    Raises:
        AuthenticationError: If the `get_system_details` method is called without a pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.get_system_details()


#######################################
# DiagralAPI System Status Test Cases #
#######################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_system_status(mock_request):
    """Test the `get_system_status` method of the `DiagralAPI` class.

    This test mocks the `mock_request` to simulate the responses for the login and
    get_system_status API calls. It verifies that the `get_system_status` method
    returns an instance of `SystemStatus` with the expected status and activated groups.

    Args:
        mock_request (Mock): The mock object to simulate API responses.

    Assertions:
        - The returned system status is an instance of `SystemStatus`.
        - The status of the system is "OFF".
        - The activated groups list is empty.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"status": "OFF", "activated_groups": []},
            200,
        ),  # Response for get_system_status
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        system_status = await diagral.get_system_status()
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "OFF"
        assert system_status.activated_groups == []


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_system_status_without_apikey(mock_request):
    """Test the `get_system_status` method of the `DiagralAPI` class without providing an API key.

    This test simulates the behavior of the `DiagralAPI` when attempting to get the system status
    without an API key. It uses a mock request to simulate the responses from the API.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Steps:
    1. Set up the mock responses for the login and get_system_status API calls.
    2. Create an instance of `DiagralAPI` with the provided credentials.
    3. Perform the login operation.
    4. Attempt to get the system status and expect an `AuthenticationError` to be raised.

    Raises:
        AuthenticationError: If the API key is not provided or invalid.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.get_system_status()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_system_status_without_pincode(mock_request):
    """Test the `get_system_status` method of the `DiagralAPI` class without providing a pincode.

    This test simulates the behavior of the `DiagralAPI` when attempting to get the system status
    without a pincode. It uses a mock request to simulate the API responses for login and
    get_system_status endpoints.

    Args:
        mock_request (Mock): A mock object to simulate API requests and responses.

    Setup:
        - The mock_request is configured to return a fake access token for the login request.
        - The mock_request is configured to return a system status response indicating the system is "OFF"
          and no groups are activated.

    Test Steps:
        1. Create an instance of `DiagralAPI` with the provided credentials.
        2. Call the `login` method to authenticate and obtain an access token.
        3. Attempt to call the `get_system_status` method without providing a pincode.
        4. Verify that an `AuthenticationError` is raised, indicating that a pincode is required.

    Expected Result:
        - An `AuthenticationError` is raised when attempting to get the system status without a pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.get_system_status()


#############################################
# DiagralAPI System Interraction Test Cases #
#############################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_start_system(mock_request):
    """Test the start_system method of the DiagralAPI class.

    This test mocks the responses for the login and get_system_status API calls.
    It verifies that the start_system method returns a SystemStatus object with
    the expected status and activated_groups attributes.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Assertions:
        - The system_status is an instance of SystemStatus.
        - The status attribute of system_status is "TEMPO_GROUP".
        - The activated_groups attribute of system_status is an empty list.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"status": "TEMPO_GROUP", "activated_groups": []},
            200,
        ),  # Response for __system_action
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        system_status = await diagral.start_system()
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "TEMPO_GROUP"
        assert system_status.activated_groups == []


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_start_system_without_apikey(mock_request):
    """Test the `start_system` method of the `DiagralAPI` class without providing an API key.

    This test mocks the request to simulate a successful login response and then attempts
    to start the system. It expects an `AuthenticationError` to be raised due to the missing
    API key.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Raises:
        AuthenticationError: If the system cannot be started due to missing API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.start_system()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_start_system_without_pincode(mock_request):
    """Test the `start_system` method of the `DiagralAPI` class without providing a pincode.

    This test mocks the `mock_request` to simulate the login response with a fake access token.
    It then attempts to start the system without a pincode, expecting an `AuthenticationError` to be raised.

    Args:
        mock_request (Mock): The mock object for simulating API requests.

    Raises:
        AuthenticationError: If the system cannot be started without a pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.start_system()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_stop_system(mock_request):
    """Test the stop_system method of the DiagralAPI class.

    This test uses a mock request to simulate the responses from the API.
    It verifies that the system is stopped correctly and the status is updated.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Steps:
    1. Set up the mock request to return predefined responses for login and system action.
    2. Create an instance of DiagralAPI with the necessary credentials.
    3. Log in to the API.
    4. Call the stop_system method to stop the system.
    5. Assert that the returned system status is an instance of SystemStatus.
    6. Assert that the system status is "OFF" and no groups are activated.

    Expected Result:
    The system status should be "OFF" and no groups should be activated.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"status": "OFF", "activated_groups": []},
            200,
        ),  # Response for __system_action
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        system_status = await diagral.stop_system()
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "OFF"
        assert system_status.activated_groups == []


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_stop_system_without_apikey(mock_request):
    """Test stopping the system without an API key.

    This test simulates the scenario where the system is stopped without providing
    an API key. It mocks the login request to return a fake access token and then
    attempts to stop the system. The test expects an AuthenticationError to be raised.

    Args:
        mock_request (MagicMock): The mock object for simulating HTTP requests.

    Raises:
        AuthenticationError: If the system stop is attempted without a valid API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.stop_system()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_stop_system_without_pincode(mock_request):
    """Test stopping the system without providing a pincode.

    This test mocks the request to simulate the login response and then attempts
    to stop the system without a pincode. It verifies that an AuthenticationError
    is raised in this scenario.

    Args:
        mock_request (Mock): The mock object for simulating HTTP requests.

    Raises:
        AuthenticationError: If stopping the system without a pincode fails.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.stop_system()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_presence(mock_request):
    """Test the presence method of the DiagralAPI class.

    This test uses a mock request to simulate the responses from the Diagral API.
    It verifies that the presence method returns a SystemStatus object with the
    correct status and activated_groups attributes.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Assertions:
        - The system_status is an instance of SystemStatus.
        - The status attribute of system_status is "PRESENCE".
        - The activated_groups attribute of system_status is an empty list.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"status": "PRESENCE", "activated_groups": []},
            200,
        ),  # Response for __system_action
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        system_status = await diagral.presence()
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "PRESENCE"
        assert system_status.activated_groups == []


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_presence_without_apikey(mock_request):
    """Test the `presence` method of the `DiagralAPI` class without providing an API key.

    This test simulates a scenario where the `presence` method is called without an API key,
    expecting an `AuthenticationError` to be raised.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Setup:
        - Mocks the response for the login request to return a fake access token.

    Test Steps:
        1. Create an instance of `DiagralAPI` with the provided credentials.
        2. Call the `login` method to authenticate.
        3. Attempt to call the `presence` method.
        4. Verify that an `AuthenticationError` is raised.

    Raises:
        AuthenticationError: If the `presence` method is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.presence()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_presence_without_pincode(mock_request):
    """Test the presence method of DiagralAPI without providing a pincode.

    This test mocks the request to simulate a successful login response and then
    attempts to call the presence method. It expects an AuthenticationError to be
    raised due to the absence of a pincode.

    Args:
        mock_request (Mock): The mock object for simulating API requests.

    Raises:
        AuthenticationError: If the presence method is called without a pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.presence()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_partial_start_system_1(mock_request):
    """Test the partial start of the system with group 1.

    This test mocks the requests to the Diagral API to simulate the login and
    partial start system actions. It verifies that the system status returned
    by the partial start system action is as expected.

    Args:
        mock_request (Mock): The mock object for simulating API requests.

    Assertions:
        - The system status is an instance of SystemStatus.
        - The system status has a status of "TEMPO_1".
        - The system status has an empty list of activated groups.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"status": "TEMPO_1", "activated_groups": []},
            200,
        ),  # Response for __system_action
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        system_status = await diagral.partial_start_system(1)
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "TEMPO_1"
        assert system_status.activated_groups == []


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_partial_start_system_1_without_apikey(mock_request):
    """Test the partial_start_system method of DiagralAPI without an API key.

    This test simulates a scenario where the user attempts to start the system
    partially without providing an API key. It mocks the login request to return
    a fake access token and then attempts to start the system. The test expects
    an AuthenticationError to be raised due to the missing API key.

    Args:
        mock_request (MagicMock): A mock object to simulate HTTP requests.

    Raises:
        AuthenticationError: If the partial_start_system method is called without
                             a valid API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.partial_start_system(1)


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_partial_start_system_1_without_pincode(mock_request):
    """Test the partial_start_system method of DiagralAPI without providing a pincode.

    This test mocks the request to return a fake access token upon login and then
    attempts to start the system partially without a pincode. It expects an
    AuthenticationError to be raised.

    Args:
        mock_request (MagicMock): Mock object to simulate API requests.

    Raises:
        AuthenticationError: If the system cannot be started without a pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.partial_start_system(1)


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_partial_start_system_2(mock_request):
    """Test the partial start of the system with mode 2.

    This test mocks the request responses for the login and system action endpoints.
    It verifies that the `partial_start_system` method of the `DiagralAPI` class
    correctly handles the response and returns a `SystemStatus` object with the expected
    status and activated groups.

    Args:
        mock_request (Mock): The mock object for simulating HTTP requests.

    Assertions:
        - The returned `system_status` is an instance of `SystemStatus`.
        - The `status` attribute of `system_status` is "TEMPO_2".
        - The `activated_groups` attribute of `system_status` is an empty list.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {"status": "TEMPO_2", "activated_groups": []},
            200,
        ),  # Response for __system_action
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        system_status = await diagral.partial_start_system(2)
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "TEMPO_2"
        assert system_status.activated_groups == []


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_partial_start_system_2_without_apikey(mock_request):
    """Test the partial_start_system method of the DiagralAPI class without an API key.

    This test simulates a scenario where the user attempts to start the system partially
    without providing an API key. It mocks the login request to return a fake access token
    and then attempts to start the system partially. The test expects an AuthenticationError
    to be raised due to the missing API key.

    Args:
        mock_request (MagicMock): A mock object to simulate HTTP requests.

    Raises:
        AuthenticationError: If the partial_start_system method is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.partial_start_system(2)


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_partial_start_system_2_without_pincode(mock_request):
    """Test the partial_start_system method of the DiagralAPI class without providing a pincode.

    This test mocks the request to the Diagral API and simulates a successful login response.
    It then attempts to partially start the system with an invalid pincode, expecting an
    AuthenticationError to be raised.

    Args:
        mock_request (MagicMock): Mock object to simulate API requests.

    Raises:
        AuthenticationError: If the partial_start_system method is called without a valid pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.partial_start_system(2)


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_partial_start_system_3_failed(mock_request):
    """Test the partial_start_system method of the DiagralAPI class when the system fails to start partially.

    This test mocks the request to the Diagral API and simulates a successful login response.
    It then attempts to partially start the system with an invalid parameter (3) and expects
    a ConfigurationError to be raised.

    Args:
        mock_request (MagicMock): The mock object for simulating API requests.

    Raises:
        ConfigurationError: If the partial start system fails due to invalid configuration.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(ConfigurationError):
            await diagral.partial_start_system(3)


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_activate_group(mock_request):
    """Test the activation of a group using the DiagralAPI.

    This test simulates the activation of a group by mocking the responses for login,
    getting configuration, and activating the group. It verifies that the system status
    is correctly updated and that the activated groups are as expected.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Steps:
    1. Mock the responses for login, get_configuration, and __action_group_system.
    2. Create an instance of DiagralAPI with the provided credentials.
    3. Perform login and get_configuration operations.
    4. Activate the group with IDs [1, 2].
    5. Assert that the returned system status is an instance of SystemStatus.
    6. Assert that the system status is "TEMPO_GROUP".
    7. Assert that the activated groups are [1, 2].

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            load_sample("configuration_sample.json"),
            200,
        ),  # Response for get_configuration
        (
            {"status": "TEMPO_GROUP", "activated_groups": [1, 2]},
            200,
        ),  # Response for __action_group_system
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.get_configuration()
        system_status = await diagral.activate_group([1, 2])
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "TEMPO_GROUP"
        assert system_status.activated_groups == [1, 2]


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_activate_group_without_apikey(mock_request):
    """Test the `activate_group` method of the `DiagralAPI` class without providing an API key.

    This test mocks the request to simulate the login response and verifies that an
    `AuthenticationError` is raised when attempting to activate a group without an API key.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests.

    Raises:
        AuthenticationError: If the activation of the group fails due to missing API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.activate_group([1, 2])


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_activate_group_without_pincode(mock_request):
    """Test the activation of a group without providing a pincode.

    This test mocks the request to the Diagral API and simulates the response for a login request.
    It then attempts to activate a group without a pincode and expects an AuthenticationError to be raised.

    Args:
        mock_request (Mock): The mock object for simulating API requests.

    Raises:
        AuthenticationError: If the activation of the group fails due to missing pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.activate_group([1, 2])


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_activate_group_invalid_group(mock_request):
    """Test the activation of a group with an invalid group ID.

    This test simulates the activation of a group with an invalid group ID (99)
    and expects a ConfigurationError to be raised. It uses a mock request to
    simulate the responses for login and get_configuration API calls.

    Args:
        mock_request (Mock): A mock object to simulate API responses.

    Raises:
        ConfigurationError: If an invalid group ID is provided.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            load_sample("configuration_sample.json"),
            200,
        ),  # Response for get_configuration
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.get_configuration()
        with pytest.raises(ConfigurationError):
            await diagral.activate_group([1, 2, 99])


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_activate_group_without_configured_groups(mock_request):
    """Test that a configuration without groups rejects the group instead of crashing."""
    configuration = load_sample("configuration_sample.json")
    configuration["groups"] = None
    mock_request.return_value = (configuration, 200)
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        with pytest.raises(ConfigurationError, match=r"\[1\]"):
            await diagral.activate_group([1])


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_disable_group(mock_request):
    """Test the disable_group method of the DiagralAPI class.

    This test uses a mock request to simulate API responses for login, get_configuration,
    and disable_group actions. It verifies that the disable_group method correctly disables
    the specified groups and returns the expected system status.

    Args:
        mock_request (MagicMock): A mock object to simulate API requests and responses.

    Assertions:
        - The system status returned by disable_group is an instance of SystemStatus.
        - The status of the system is "OFF".
        - The activated_groups list is empty, indicating that the groups were successfully disabled.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            load_sample("configuration_sample.json"),
            200,
        ),  # Response for get_configuration
        (
            {"status": "OFF", "activated_groups": []},
            200,
        ),  # Response for __action_group_system
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.get_configuration()
        system_status = await diagral.disable_group([1, 2])
        assert isinstance(system_status, SystemStatus)
        assert system_status.status == "OFF"
        assert system_status.activated_groups == []


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_disable_group_without_apikey(mock_request):
    """Test the `disable_group` method of the `DiagralAPI` class without providing an API key.

    This test simulates a scenario where the user attempts to disable a group of devices
    without an API key, expecting an `AuthenticationError` to be raised.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Setup:
        - Mocks the login response to return a fake access token.

    Test Steps:
        1. Create an instance of `DiagralAPI` with the provided credentials.
        2. Call the `login` method to authenticate.
        3. Attempt to disable a group of devices without an API key.
        4. Verify that an `AuthenticationError` is raised.

    Raises:
        AuthenticationError: If the `disable_group` method is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.disable_group([1, 2])


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_disable_group_without_pincode(mock_request):
    """Test the `disable_group` method of the `DiagralAPI` class without providing a pincode.

    This test mocks the request to simulate the login response and verifies that the
    `disable_group` method raises an `AuthenticationError` when attempting to disable
    groups without a pincode.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests.

    Raises:
        AuthenticationError: If the `disable_group` method is called without a pincode.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.disable_group([1, 2])


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_disable_group_invalid_group(mock_request):
    """Test the `disable_group` method with an invalid group.

    This test simulates the scenario where the `disable_group` method is called with an invalid group ID.
    It uses a mock request to simulate the responses for login and get_configuration API calls.

    Steps:
    1. Mock the responses for the login and get_configuration API calls.
    2. Create an instance of `DiagralAPI` with the provided credentials.
    3. Perform login and get_configuration operations.
    4. Attempt to disable a group with an invalid group ID and expect a `ConfigurationError` to be raised.

    Args:
        mock_request (Mock): The mock object to simulate API responses.

    Raises:
        ConfigurationError: If an invalid group ID is provided.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            load_sample("configuration_sample.json"),
            200,
        ),  # Response for get_configuration
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.get_configuration()
        with pytest.raises(ConfigurationError):
            await diagral.activate_group([1, 2, 99])


###################################
# DiagralAPI Anomalies Test Cases #
###################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_anomalies(mock_request):
    """Test the `get_anomalies` method.

    This test simulates the scenario where the `get_anomalies` method is called to retrieve anomalies from the Diagral API.
    It uses a mock request to simulate the responses for login and get_anomalies API calls.

    Steps:
    1. Mock the responses for the login and get_anomalies API calls.
    2. Create an instance of `DiagralAPI` with the provided credentials.
    3. Perform login and get_anomalies operations.
    4. Verify the structure and content of the anomalies retrieved.

    Args:
        mock_request (Mock): The mock object to simulate API responses.

    Asserts:
        - The anomalies object is an instance of `Anomalies`.
        - The central anomalies are an instance of `AnomalyDetail`.
        - The central anomaly names are an instance of `AnomalyName`.
        - The sensor anomalies are an instance of `AnomalyDetail`.
        - The sensor anomaly names are an instance of `AnomalyName`.
        - The sensor details (serial, index, group, label) match the expected values.
        - The sensor anomaly names match the expected values.
        - The central anomaly names match the expected values.

    """

    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {
                "created_at": "2025-02-16T10:15:12.625165",
                "sensors": [
                    {
                        "serial": "12345678",
                        "index": 1,
                        "group": 2,
                        "label": "Sensor Test",
                        "anomaly_names": [
                            {"id": 12345678, "name": "TestSensorAnomaly"}
                        ],
                    }
                ],
                "central": [
                    {
                        "anomaly_names": [
                            {"id": 12345678, "name": "mainPowerSupplyAlert"}
                        ]
                    }
                ],
            },
            200,
        ),  # Response for get_anomalies
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        anomalies: Anomalies = await diagral.get_anomalies()
        assert isinstance(anomalies, Anomalies)
        assert isinstance(anomalies.created_at, datetime)
        assert isinstance(anomalies.central[0], AnomalyDetail)
        assert isinstance(anomalies.central[0].anomaly_names[0], AnomalyName)
        assert isinstance(anomalies.sensors[0], AnomalyDetail)
        assert isinstance(anomalies.sensors[0].anomaly_names[0], AnomalyName)
        assert anomalies.created_at == datetime(
            2025, 2, 16, 10, 15, 12, 625165, tzinfo=UTC
        )
        assert anomalies.sensors[0].serial == "12345678"
        assert anomalies.sensors[0].index == 1
        assert anomalies.sensors[0].group == 2
        assert anomalies.sensors[0].label == "Sensor Test"
        assert anomalies.sensors[0].anomaly_names[0].id == 12345678
        assert anomalies.sensors[0].anomaly_names[0].name == "TestSensorAnomaly"
        assert anomalies.central[0].anomaly_names[0].id == 12345678
        assert anomalies.central[0].anomaly_names[0].name == "mainPowerSupplyAlert"


#############################################
# DiagralAPI calls built from the spec only #
#############################################


def _signed_client() -> DiagralAPI:
    """Return a client holding every credential, whose session needs no network."""
    diagral = DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    )
    diagral.session = SimpleNamespace(closed=False)
    return diagral


async def test_delete_anomalies(unannounced_features: None) -> None:
    """Test that the anomaly is deleted with a signed request, without the PIN code."""
    diagral = _signed_client()
    with patch.object(
        diagral, "_request", new=AsyncMock(return_value=({}, 204))
    ) as request:
        assert await diagral.delete_anomalies(42) is None

    method, endpoint = request.call_args.args
    assert (method, endpoint) == ("DELETE", f"systems/{SERIAL_ID}/anomalies/42")
    headers = request.call_args.kwargs["headers"]
    assert headers["X-APIKEY"] == API_KEY
    assert "X-PIN-CODE" not in headers


@pytest.mark.parametrize("anomaly_id", ["42", True, None], ids=["text", "bool", "none"])
async def test_delete_anomalies_rejects_a_non_integer_id(anomaly_id: object) -> None:
    """Test that an identifier that is not an integer is refused before sending."""
    diagral = _signed_client()
    with (
        patch.object(diagral, "_request", new=AsyncMock()) as request,
        pytest.raises(ConfigurationError),
    ):
        await diagral.delete_anomalies(anomaly_id)

    request.assert_not_awaited()


async def test_delete_anomalies_is_announced_as_untested_once(
    unannounced_features: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that the first call logs one warning asking for feedback."""
    diagral = _signed_client()
    with (
        patch.object(diagral, "_request", new=AsyncMock(return_value=({}, 204))),
        caplog.at_level(logging.WARNING, logger="pydiagral.api"),
    ):
        await diagral.delete_anomalies(1)
        await diagral.delete_anomalies(2)

    notices = [r for r in caplog.records if "delete_anomalies()" in r.getMessage()]
    assert len(notices) == 1
    assert ISSUES_URL in notices[0].getMessage()


@pytest.mark.parametrize(
    ("canal", "action"),
    [("RELAIS_1", "PULSE"), ("lumiere_1", "off"), ("Relais_2_Centrale", "Timer")],
)
async def test_set_automatism_action(
    unannounced_features: None, canal: str, action: str
) -> None:
    """Test that the action is posted, upper-cased, to the canal with the PIN code."""
    diagral = _signed_client()
    with patch.object(
        diagral, "_request", new=AsyncMock(return_value=({}, 204))
    ) as request:
        assert await diagral.set_automatism_action(canal, action) is None

    method, endpoint = request.call_args.args
    assert (method, endpoint) == ("POST", f"systems/{SERIAL_ID}/rudes/{canal.upper()}")
    assert request.call_args.kwargs["params"] == {"action": action.upper()}
    assert request.call_args.kwargs["headers"]["X-PIN-CODE"] == PIN_CODE


@pytest.mark.parametrize(
    ("canal", "action"),
    [
        ("RELAIS_1", "OPEN"),
        ("RELAIS_1", None),
        ("RELAIS_9", "ON"),
        ("../RELAIS_1", "ON"),
        ("", "ON"),
        (None, "ON"),
    ],
    ids=[
        "unknown-action",
        "no-action",
        "unknown-canal",
        "path-in-canal",
        "empty-canal",
        "no-canal",
    ],
)
async def test_set_automatism_action_rejects_invalid_arguments(
    canal: str | None, action: str | None
) -> None:
    """Test that an invalid canal or action is refused before anything is sent."""
    diagral = _signed_client()
    with (
        patch.object(diagral, "_request", new=AsyncMock()) as request,
        pytest.raises(ConfigurationError),
    ):
        await diagral.set_automatism_action(canal, action)

    request.assert_not_awaited()


async def test_set_automatism_action_is_announced_as_untested_once(
    unannounced_features: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that the first call logs one warning asking for feedback."""
    diagral = _signed_client()
    with (
        patch.object(diagral, "_request", new=AsyncMock(return_value=({}, 204))),
        caplog.at_level(logging.WARNING, logger="pydiagral.api"),
    ):
        await diagral.set_automatism_action("RELAIS_1", "ON")
        await diagral.set_automatism_action("RELAIS_1", "OFF")

    notices = [r for r in caplog.records if "set_automatism_action()" in r.getMessage()]
    assert len(notices) == 1
    assert ISSUES_URL in notices[0].getMessage()


@pytest.mark.parametrize("action", ["enable", "disable"])
async def test_enable_and_disable_product(
    unannounced_features: None, action: str
) -> None:
    """Test that the product action is posted with the PIN code and parsed."""
    diagral = _signed_client()
    status = {"status": "OFF", "activated_groups": []}
    with patch.object(
        diagral, "_request", new=AsyncMock(return_value=(status, 200))
    ) as request:
        result = await getattr(diagral, f"{action}_product")("SENSOR", 3)

    assert result == SystemStatus(status="OFF", activated_groups=[])
    method, endpoint = request.call_args.args
    assert (method, endpoint) == ("POST", f"systems/{SERIAL_ID}/SENSOR/3/{action}")
    assert request.call_args.kwargs["headers"]["X-PIN-CODE"] == PIN_CODE


async def test_enable_product_rejects_an_unknown_type() -> None:
    """Test that a product type the specification does not list is refused."""
    diagral = _signed_client()
    with (
        patch.object(diagral, "_request", new=AsyncMock()) as request,
        pytest.raises(ConfigurationError),
    ):
        await diagral.enable_product("CAMERA", 3)

    request.assert_not_awaited()


async def test_product_actions_are_announced_as_untested_once(
    unannounced_features: None, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that the first enable and the first disable each log one warning."""
    diagral = _signed_client()
    status = {"status": "OFF", "activated_groups": []}
    with (
        patch.object(diagral, "_request", new=AsyncMock(return_value=(status, 200))),
        caplog.at_level(logging.WARNING, logger="pydiagral.api"),
    ):
        for _ in range(2):
            await diagral.enable_product("SENSOR", 3)
            await diagral.disable_product("SENSOR", 3)

    messages = [r.getMessage() for r in caplog.records]
    assert sum("enable_product()" in m for m in messages) == 1
    assert sum("disable_product()" in m for m in messages) == 1


@pytest.mark.parametrize(
    ("rudes", "announced"),
    [([{"name": "Gate", "canal": "1", "mode": "PULSE"}], True), ([], False)],
    ids=["automatisms", "none"],
)
async def test_get_automatism_rudes_announces_automatisms_as_untested(
    unannounced_features: None,
    caplog: pytest.LogCaptureFixture,
    rudes: list,
    announced: bool,
) -> None:
    """Test that only a non-empty list, never seen yet, logs the warning."""
    diagral = _signed_client()
    with (
        patch.object(
            diagral, "_request", new=AsyncMock(return_value=({"rudes": rudes}, 200))
        ) as request,
        caplog.at_level(logging.WARNING, logger="pydiagral.api"),
    ):
        result = await diagral.get_automatism_rudes()

    assert [rude.name for rude in result.rudes] == [r["name"] for r in rudes]
    assert request.call_args.args == ("GET", f"systems/{SERIAL_ID}/rudes")
    notices = [r for r in caplog.records if "automatism" in r.getMessage().lower()]
    assert len(notices) == (1 if announced else 0)


@pytest.mark.parametrize("connected", [True, False], ids=["connected", "offline"])
async def test_get_connection_state(connected: bool) -> None:
    """Test that the connection state is read with a signed request, without the PIN code."""
    diagral = _signed_client()
    with patch.object(
        diagral, "_request", new=AsyncMock(return_value=({"connected": connected}, 200))
    ) as request:
        state = await diagral.get_connection_state()

    assert isinstance(state, ConnectionState)
    assert state.connected is connected
    method, endpoint = request.call_args.args
    assert (method, endpoint) == ("GET", f"systems/{SERIAL_ID}/connection_state")
    headers = request.call_args.kwargs["headers"]
    assert {"X-HMAC", "X-TIMESTAMP", "X-APIKEY"} <= headers.keys()
    assert "X-PIN-CODE" not in headers


async def test_get_connection_state_without_pincode() -> None:
    """Test that the connection state needs no PIN code."""
    diagral = DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    )
    diagral.session = SimpleNamespace(closed=False)
    with patch.object(
        diagral, "_request", new=AsyncMock(return_value=({"connected": True}, 200))
    ):
        state = await diagral.get_connection_state()

    assert state.connected is True


async def test_get_connection_state_without_apikey() -> None:
    """Test that a missing API key is refused before any request."""
    diagral = DiagralAPI(username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID)
    diagral.session = SimpleNamespace(closed=False)
    with (
        patch.object(diagral, "_request", new=AsyncMock()) as request,
        pytest.raises(AuthenticationError, match="get connection state"),
    ):
        await diagral.get_connection_state()

    request.assert_not_awaited()


async def test_get_connection_state_without_serial_id() -> None:
    """Test that a client created without a serial ID is refused before any request."""
    diagral = DiagralAPI(
        username=USERNAME, password=PASSWORD, apikey=API_KEY, secret_key=SECRET_KEY
    )
    diagral.session = SimpleNamespace(closed=False)
    with (
        patch.object(diagral, "_request", new=AsyncMock()) as request,
        pytest.raises(ConfigurationError, match="serial_id is required"),
    ):
        await diagral.get_connection_state()

    request.assert_not_awaited()


@pytest.mark.usefixtures("unreported_fields")
async def test_get_connection_state_reports_a_missing_field() -> None:
    """Test that an answer without `connected` leaves it None and is recorded."""
    diagral = _signed_client()
    with patch.object(diagral, "_request", new=AsyncMock(return_value=({}, 200))):
        state = await diagral.get_connection_state()

    assert state.connected is None
    assert models.unexpected_data() == [
        {"model": "ConnectionState", "field": "connected", "problem": "is missing"}
    ]


#################################
# DiagralAPI WebHook Test Cases #
#################################


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_webhook(mock_request):
    """Test the `get_webhook` method of the `DiagralAPI` class.

    This test mocks the responses for the login and webhook retrieval actions.
    It verifies that the `get_webhook` method returns a `Webhook` object with the expected attributes.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Assertions:
        - The returned object is an instance of `Webhook`.
        - The `transmitter_id` attribute of the webhook is "TRANSMITTER".
        - The `webhook_url` attribute of the webhook is `WEBHOOK_URL`.
        - The `alert` subscription of the webhook is `True`.
        - The `anomaly` subscription of the webhook is `True`.
        - The `state` subscription of the webhook is `True`.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {
                "transmitter_id": "TRANSMITTER",
                "webhook_url": WEBHOOK_URL,
                "subscriptions": {"anomaly": True, "alert": True, "state": True},
            },
            200,
        ),  # Response for __webhook_action_create_update
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        webhook = await diagral.get_webhook()
        assert isinstance(webhook, Webhook)
        assert webhook.transmitter_id == "TRANSMITTER"
        assert webhook.webhook_url == WEBHOOK_URL
        assert webhook.subscriptions.alert is True
        assert webhook.subscriptions.anomaly is True
        assert webhook.subscriptions.state is True


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_webhook_without_apikey(mock_request):
    """Test the `get_webhook` method of the `DiagralAPI` class without providing an API key.

    This test mocks the request to simulate the login response and checks if the
    `get_webhook` method raises an `AuthenticationError` when called without an API key.

    Args:
        mock_request (MagicMock): A mock object to simulate HTTP requests.

    Raises:
        AuthenticationError: If the `get_webhook` method is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.get_webhook()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_register_webhook(mock_request):
    """Test the `register_webhook` method of the `DiagralAPI` class.

    This test verifies that the `register_webhook` method correctly registers a webhook
    with the specified URL and subscriptions. It mocks the responses for the login and
    webhook registration actions to ensure the method behaves as expected.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Assertions:
        - The returned webhook object is an instance of the `Webhook` class.
        - The `transmitter_id` of the webhook matches the expected value.
        - The `webhook_url` of the webhook matches the expected value.
        - The `alert` subscription of the webhook is set to True.
        - The `anomaly` subscription of the webhook is set to True.
        - The `state` subscription of the webhook is set to True.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {
                "transmitter_id": "TRANSMITTER",
                "webhook_url": WEBHOOK_URL,
                "subscriptions": {"anomaly": True, "alert": True, "state": True},
            },
            200,
        ),  # Response for __webhook_action_create_update
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        webhook = await diagral.register_webhook(
            webhook_url=WEBHOOK_URL,
            subscribe_to_anomaly=True,
            subscribe_to_alert=True,
            subscribe_to_state=True,
        )
        assert isinstance(webhook, Webhook)
        assert webhook.transmitter_id == "TRANSMITTER"
        assert webhook.webhook_url == WEBHOOK_URL
        assert webhook.subscriptions.alert is True
        assert webhook.subscriptions.anomaly is True
        assert webhook.subscriptions.state is True


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_register_webhook_without_apikey(mock_request):
    """Test the `register_webhook` method of the `DiagralAPI` class without providing an API key.

    This test simulates the scenario where the user attempts to register a webhook without an API key.
    It mocks the request to return a fake access token upon login and then checks if the `register_webhook`
    method raises an `AuthenticationError` when called without an API key.

    Args:
        mock_request (MagicMock): A mock object to simulate HTTP requests and responses.

    Raises:
        AuthenticationError: If the `register_webhook` method is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.register_webhook(
                webhook_url=WEBHOOK_URL,
                subscribe_to_anomaly=True,
                subscribe_to_alert=True,
                subscribe_to_state=True,
            )


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_register_webhook_with_bad_url(mock_request):
    """Test the `register_webhook` method with an invalid URL format.

    This test ensures that the `register_webhook` method raises a `ValidationError`
    when provided with a webhook URL that has an incorrect format.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Setup:
        - Mocks the login response with a fake access token.

    Test Steps:
        1. Create an instance of `DiagralAPI` with the necessary credentials.
        2. Call the `login` method to authenticate.
        3. Attempt to register a webhook with an invalid URL format.
        4. Verify that a `ValidationError` is raised.

    Raises:
        ValidationError: If the webhook URL format is invalid.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(ValidationError):
            await diagral.register_webhook(
                webhook_url="htt://badurl_format",
                subscribe_to_anomaly=True,
                subscribe_to_alert=True,
                subscribe_to_state=True,
            )


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_register_webhook_subscription_already_exist(mock_request):
    """Test the `register_webhook` method when the webhook subscription already exists.

    This test simulates the scenario where the webhook subscription already exists
    by mocking the responses of the `DiagralAPI` methods. It ensures that the
    `DiagralAPIError` is raised when attempting to register a webhook that is
    already subscribed.

    Args:
        mock_request (MagicMock): Mock object to simulate API responses.

    Raises:
        DiagralAPIError: If the webhook subscription already exists.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        DiagralAPIError(
            "Subscription already exists", status_code=409
        ),  # Response for __webhook_action_create_update
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(DiagralAPIError) as caught:
            await diagral.register_webhook(
                webhook_url=WEBHOOK_URL,
                subscribe_to_anomaly=True,
                subscribe_to_alert=True,
                subscribe_to_state=True,
            )
    assert str(caught.value).startswith("Webhook subscription already exists")
    assert caught.value.status_code == 409


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_update_webhook_no_subscription_passes_through(mock_request):
    """Test that update_webhook lets the missing-subscription error through unchanged."""
    error = DiagralAPIError(
        "Diagral API error (HTTP 404): No subscription found for", status_code=404
    )
    mock_request.side_effect = [error]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        with pytest.raises(DiagralAPIError) as caught:
            await diagral.update_webhook(webhook_url=WEBHOOK_URL)
    assert caught.value is error


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_update_webhook(mock_request):
    """Test the `update_webhook` method of the `DiagralAPI` class.

    This test mocks the responses for the login and webhook update actions, and verifies
    that the webhook is correctly registered with the expected attributes.

    Args:
        mock_request (Mock): A mock object to simulate HTTP requests and responses.

    Assertions:
        - The returned webhook is an instance of the `Webhook` class.
        - The `transmitter_id` of the webhook is "TRANSMITTER".
        - The `webhook_url` of the webhook is `WEBHOOK_URL`.
        - The `alert` subscription of the webhook is `True`.
        - The `anomaly` subscription of the webhook is `True`.
        - The `state` subscription of the webhook is `True`.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        (
            {
                "transmitter_id": "TRANSMITTER",
                "webhook_url": WEBHOOK_URL,
                "subscriptions": {"anomaly": True, "alert": True, "state": True},
            },
            200,
        ),  # Response for __webhook_action_create_update
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        webhook = await diagral.register_webhook(
            webhook_url=WEBHOOK_URL,
            subscribe_to_anomaly=True,
            subscribe_to_alert=True,
            subscribe_to_state=True,
        )
        assert isinstance(webhook, Webhook)
        assert webhook.transmitter_id == "TRANSMITTER"
        assert webhook.webhook_url == WEBHOOK_URL
        assert webhook.subscriptions.alert is True
        assert webhook.subscriptions.anomaly is True
        assert webhook.subscriptions.state is True


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_delete_webhook(mock_request):
    """Test the delete_webhook method of the DiagralAPI class.

    This test simulates the deletion of a webhook by mocking the responses for the login
    and delete_webhook API calls. It verifies that the delete_webhook method is called
    successfully after logging in.

    Args:
        mock_request (MagicMock): A mock object to simulate API responses.

    Side Effects:
        Sets the side_effect attribute of mock_request to simulate API responses.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        ({}, 204),  # Response for delete_webhook
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        await diagral.delete_webhook()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_delete_webhook_failure(mock_request):
    """Test the failure scenario of deleting a webhook with insufficient permissions.

    This test simulates the process of attempting to delete a webhook using the
    DiagralAPI when the user does not have the necessary permissions. It mocks
    the responses for the login and delete_webhook requests to trigger an
    AuthenticationError.

    Args:
        mock_request (MagicMock): A mock object to simulate API requests and responses.

    Raises:
        AuthenticationError: If the user does not have the right permissions to delete the webhook.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
        AuthenticationError(
            "The user does not have the right permissions"
        ),  # Response for delete_webhook
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.delete_webhook()


@pytest.mark.asyncio
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_delete_webhook_without_apikey(mock_request):
    """Test the `delete_webhook` method of the `DiagralAPI` class without providing an API key.

    This test simulates the scenario where the `delete_webhook` method is called without an API key,
    and verifies that an `AuthenticationError` is raised.

    Args:
        mock_request (MagicMock): A mock object to simulate HTTP requests and responses.

    Setup:
        - Mocks the response for the login request with a fake access token.

    Test Steps:
        1. Create an instance of `DiagralAPI` with the provided credentials.
        2. Call the `login` method to authenticate.
        3. Attempt to call the `delete_webhook` method without an API key.
        4. Verify that an `AuthenticationError` is raised.

    Raises:
        AuthenticationError: If the `delete_webhook` method is called without an API key.

    """
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),  # Response for login
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        pincode=PIN_CODE,
    ) as diagral:
        await diagral.login()
        with pytest.raises(AuthenticationError):
            await diagral.delete_webhook()


##################################
# Regression tests: logs, errors #
##################################


class _FakeResponse:
    """Minimal stand-in for an aiohttp response used as an async context manager."""

    def __init__(self, status, body):
        """Store the status code and JSON body to return."""
        self.status = status
        self._body = body
        self.headers = {}

    async def json(self):
        """Return the JSON body."""
        return self._body

    async def text(self):
        """Return the body as text."""
        return str(self._body)

    async def __aenter__(self):
        """Enter the context manager."""
        return self

    async def __aexit__(self, *exc):
        """Exit the context manager."""
        return False


async def test_request_debug_log_redacts_secrets(caplog):
    """Test that `_request` logs the request without its credentials."""
    headers = {
        "Authorization": f"Bearer {FAKE_TOKEN}",
        "X-APIKEY": API_KEY,
        "X-PIN-CODE": PIN_CODE,
        "X-HMAC": "test_hmac_signature",
        "X-TIMESTAMP": "1700000000",
    }
    body = {"username": USERNAME, "password": PASSWORD, "serial_id": SERIAL_ID}
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with (
            patch.object(
                diagral.session, "request", return_value=_FakeResponse(200, {})
            ),
            caplog.at_level(logging.DEBUG, logger="pydiagral.api"),
        ):
            await diagral._request("POST", "users/me", headers=headers, json=body)  # noqa: SLF001

    secrets = (
        FAKE_TOKEN,
        API_KEY,
        PIN_CODE,
        PASSWORD,
        USERNAME,
        SERIAL_ID,
        "test_hmac_signature",
    )
    for secret in secrets:
        assert secret not in caplog.text
    assert "users/me" in caplog.text
    assert "1700000000" in caplog.text
    assert "**REDACTED**" in caplog.text


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_login_debug_log_redacts_access_token(mock_request, caplog):
    """Test that `login` does not log the access token it receives."""
    mock_request.side_effect = [({"access_token": FAKE_TOKEN}, 200)]
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with caplog.at_level(logging.DEBUG, logger="pydiagral"):
            await diagral.login()

    assert FAKE_TOKEN not in caplog.text


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_set_apikey_debug_log_redacts_keys(mock_request, caplog):
    """Test that creating an API key does not log the key or its secret."""
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),
        ({"api_key": API_KEY, "secret_key": SECRET_KEY}, 200),
        ({"api_keys": [{"api_key": API_KEY}]}, 200),
    ]
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with caplog.at_level(logging.DEBUG, logger="pydiagral"):
            await diagral.set_apikey()

    assert SECRET_KEY not in caplog.text
    assert API_KEY not in caplog.text


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_set_apikey_with_incomplete_response(mock_request):
    """Test that a response without keys raises APIKeyCreationError, not ValueError."""
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),
        ({"api_key": API_KEY}, 200),
    ]
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with pytest.raises(APIKeyCreationError):
            await diagral.set_apikey()


@pytest.mark.parametrize(
    ("validation_error", "delete_result"),
    [
        (ClientError("timeout"), ({}, 200)),
        (ServerError("offline", 503), ({}, 200)),
        (APIValidationError("not listed"), ServerError("offline", 503)),
    ],
    ids=["transport-deleted", "server-deleted", "rejected-delete-fails"],
)
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_set_apikey_deletes_the_key_when_validation_fails(
    mock_request, validation_error, delete_result
):
    """Test that a created key that fails validation is deleted and forgotten."""
    mock_request.side_effect = [
        ({"access_token": FAKE_TOKEN}, 200),
        ({"api_key": API_KEY, "secret_key": SECRET_KEY}, 200),
        validation_error,
        delete_result,
    ]
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with pytest.raises(type(validation_error)) as caught:
            await diagral.set_apikey()
    assert caught.value is validation_error
    method, endpoint = mock_request.call_args.args[:2]
    assert (method, endpoint) == (
        "DELETE",
        f"users/systems/{SERIAL_ID}/api_keys/{API_KEY}",
    )
    assert diagral._DiagralAPI__apikey is None  # noqa: SLF001
    assert diagral._DiagralAPI__secret_key is None  # noqa: SLF001


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_anomalies_when_none(mock_request):
    """Test that a 404 "No anomalies found" returns an empty dict (hass-diagral relies on it)."""
    mock_request.side_effect = [
        DiagralAPIError("API error: 404 - No anomalies found", status_code=404)
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        assert await diagral.get_anomalies() == {}


@pytest.mark.parametrize(
    "error",
    [
        DiagralAPIError("API error: 404 - Not Found", status_code=404),
        DiagralAPIError("API error: 502 - Bad Gateway", status_code=502),
    ],
    ids=["404-other-message", "502"],
)
@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_get_anomalies_reraises_other_errors(mock_request, error):
    """Test that `get_anomalies` re-raises errors it does not handle."""
    mock_request.side_effect = [error]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        with pytest.raises(DiagralAPIError) as exc_info:
            await diagral.get_anomalies()
    assert exc_info.value is error


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_register_webhook_reraises_other_errors(mock_request):
    """Test that webhook registration re-raises errors it does not translate."""
    error = DiagralAPIError("API error: 502 - Bad Gateway", status_code=502)
    mock_request.side_effect = [error]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        with pytest.raises(DiagralAPIError) as exc_info:
            await diagral.register_webhook(
                webhook_url=WEBHOOK_URL, subscribe_to_state=True
            )
    assert exc_info.value is error


@pytest.mark.parametrize(
    "build",
    [
        lambda: ApiKeyWithSecret(api_key="", secret_key=SECRET_KEY),
        lambda: ApiKeyWithSecret(api_key=API_KEY, secret_key=""),
    ],
    ids=["empty-api-key", "empty-secret-key"],
)
def test_model_validation_raises_diagral_api_error(build):
    """Test that model validation errors derive from DiagralAPIError and stay ValueError."""
    with pytest.raises(DiagralAPIError) as exc_info:
        build()
    assert isinstance(exc_info.value, ValueError)


def test_generate_hmac_signature_uses_given_timestamp():
    """Test that the signature is computed from the timestamp sent in X-TIMESTAMP."""
    timestamp = "1700000000"
    expected = hmac.new(
        SECRET_KEY.encode(),
        f"{timestamp}.{SERIAL_ID}.{API_KEY}".encode(),
        hashlib.sha256,
    ).hexdigest()

    assert (
        generate_hmac_signature(
            timestamp=timestamp,
            serial_id=SERIAL_ID,
            api_key=API_KEY,
            secret_key=SECRET_KEY,
        )
        == expected
    )


def test_redact_walks_nested_data():
    """Test that redaction matches keys case-insensitively, recursively, without mutating the input."""
    data = {
        "X-APIKEY": API_KEY,
        "keys": [{"api_key": API_KEY, "label": "kept"}],
        "api_keys": [API_KEY],
        "nested": {"Password": PASSWORD, "Serial_ID": SERIAL_ID, "label": "kept"},
    }

    assert redact(data) == {
        "X-APIKEY": "**REDACTED**",
        "keys": [{"api_key": "**REDACTED**", "label": "kept"}],
        "api_keys": "**REDACTED**",
        "nested": {
            "Password": "**REDACTED**",
            "Serial_ID": "**REDACTED**",
            "label": "kept",
        },
    }
    assert data["X-APIKEY"] == API_KEY


async def test_delete_apikey_debug_log_redacts_key_in_url(caplog):
    """Test that the API key in the DELETE URL does not reach the debug log."""
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        with (
            patch.object(
                diagral.session,
                "request",
                side_effect=[
                    _FakeResponse(200, {"access_token": FAKE_TOKEN}),
                    _FakeResponse(200, {}),
                ],
            ) as mock_session_request,
            caplog.at_level(logging.DEBUG, logger="pydiagral.api"),
        ):
            await diagral.delete_apikey()

    assert API_KEY not in caplog.text
    assert SERIAL_ID not in caplog.text
    assert f"api_keys/{API_KEY}" in mock_session_request.call_args.args[1]


async def test_request_debug_log_redacts_the_serial_in_the_url(caplog):
    """Test that the central serial in a request URL does not reach the debug log."""
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with (
            patch.object(
                diagral.session, "request", return_value=_FakeResponse(200, {})
            ) as mock_session_request,
            caplog.at_level(logging.DEBUG, logger="pydiagral.api"),
        ):
            await diagral._request("GET", f"systems/{SERIAL_ID}/status")  # noqa: SLF001

    assert SERIAL_ID not in caplog.text
    assert f"systems/{REDACTED}/status" in caplog.text
    assert f"systems/{SERIAL_ID}/status" in mock_session_request.call_args.args[1]


def test_parsing_debug_log_redacts_serial_numbers(caplog):
    """Test that the box, central and device serials of a configuration are redacted."""
    configuration = load_sample("configuration_sample.json")
    with caplog.at_level(logging.DEBUG, logger="pydiagral.models"):
        parsed = AlarmConfiguration.from_dict(configuration)

    serials = [parsed.alarm.box.serial, parsed.alarm.central.serial]
    serials += [device.serial for device in parsed.sensors + parsed.sirens]
    assert all(serials)
    for serial in serials:
        assert serial not in caplog.text
    assert "SENSOR1" in caplog.text


def test_parsing_debug_log_redacts_the_webhook_transmitter_id(caplog):
    """Test that the transmitter ID, the central's serial, is redacted from the log."""
    payload = {
        "transmitter_id": SERIAL_ID,
        "webhook_url": WEBHOOK_URL,
        "subscriptions": {"anomaly": True, "alert": True, "state": True},
    }
    with caplog.at_level(logging.DEBUG, logger="pydiagral.models"):
        webhook = Webhook.from_dict(payload)

    assert webhook.transmitter_id == SERIAL_ID
    assert SERIAL_ID not in caplog.text


@patch("pydiagral.DiagralAPI._request", new_callable=AsyncMock)
async def test_webhook_url_path_redacted_in_debug_log(mock_request, caplog):
    """Test that the webhook id in the webhook URL path does not reach the debug log."""
    secret_url = "https://hook.example.com/api/webhook/test_secret_webhook_id"
    mock_request.side_effect = [
        (
            {
                "transmitter_id": "12345",
                "webhook_url": secret_url,
                "subscriptions": {
                    "anomaly": True,
                    "alert": True,
                    "state": True,
                },
            },
            200,
        ),
    ]
    async with DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    ) as diagral:
        with caplog.at_level(logging.DEBUG, logger="pydiagral"):
            await diagral.register_webhook(
                webhook_url=secret_url, subscribe_to_state=True
            )

    assert "test_secret_webhook_id" not in caplog.text


async def test_request_debug_log_redacts_webhook_url_path(caplog):
    """Test that `_request` logs the webhook URL host but not its path."""
    body = {
        "webhook_url": "https://hook.example.com/api/webhook/test_secret_webhook_id"
    }
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID
    ) as diagral:
        with (
            patch.object(
                diagral.session, "request", return_value=_FakeResponse(200, {})
            ),
            caplog.at_level(logging.DEBUG, logger="pydiagral.api"),
        ):
            await diagral._request("POST", "webhooks/x/subscription", json=body)  # noqa: SLF001

    assert "test_secret_webhook_id" not in caplog.text
    assert "https://hook.example.com/**REDACTED**" in caplog.text


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("not-a-url", "**REDACTED**"),
        (
            "https://user:secret@hook.example.com:8123/api/webhook/id",
            "https://hook.example.com:8123/**REDACTED**",
        ),
    ],
    ids=["not-a-url", "credentials-and-port"],
)
def test_redact_webhook_url_edge_cases(url, expected):
    """Test that webhook_url redaction never keeps credentials or a non-URL value."""
    assert redact({"webhook_url": url}) == {"webhook_url": expected}


#############################
# Request timeout ceiling   #
#############################


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [({}, 30), ({"request_timeout": 60}, 60), ({"request_timeout": 0.5}, 0.5)],
    ids=["default", "custom", "fractional"],
)
async def test_request_timeout_is_passed_to_aiohttp(kwargs, expected):
    """Test that each request uses the client's request timeout, 30 s by default."""
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID, **kwargs
    ) as diagral:
        with patch.object(
            diagral.session, "request", return_value=_FakeResponse(200, {})
        ) as mock_session_request:
            await diagral._request("GET", "users/me")  # noqa: SLF001

    assert mock_session_request.call_args.kwargs["timeout"] == aiohttp.ClientTimeout(
        total=expected
    )
    assert diagral.request_timeout == expected


async def test_per_call_timeout_overrides_request_timeout():
    """Test that an explicit timeout passed to `_request` wins over the client ceiling."""
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID, request_timeout=60
    ) as diagral:
        with patch.object(
            diagral.session, "request", return_value=_FakeResponse(200, {})
        ) as mock_session_request:
            await diagral._request("GET", "users/me", timeout=10)  # noqa: SLF001

    assert mock_session_request.call_args.kwargs["timeout"] == aiohttp.ClientTimeout(
        total=10
    )


@pytest.mark.parametrize(
    "value",
    [0, -1, float("nan"), float("inf"), "60", True, None],
    ids=["zero", "negative", "nan", "inf", "string", "bool", "none"],
)
def test_invalid_request_timeout_is_rejected(value):
    """Test that a request timeout that is not a positive number raises ConfigurationError."""
    with pytest.raises(ConfigurationError):
        DiagralAPI(
            username=USERNAME,
            password=PASSWORD,
            serial_id=SERIAL_ID,
            request_timeout=value,
        )


def test_request_timeout_is_keyword_only():
    """Test that adding request_timeout did not change the positional signature."""
    with pytest.raises(TypeError):
        DiagralAPI(USERNAME, PASSWORD, SERIAL_ID, None, None, None, 60)


@pytest.mark.parametrize(
    ("call", "purpose"),
    [
        (lambda api: api.get_configuration(), "get configuration"),
        (lambda api: api.get_system_details(), "get system details"),
        (lambda api: api.start_system(), "do system action start"),
        (lambda api: api.activate_group([1]), "activate group [1]"),
        (lambda api: api.get_anomalies(), "get anomalies"),
        (lambda api: api.get_webhook(), "get webhook"),
        (lambda api: api.delete_webhook(), "delete webhook"),
    ],
    ids=[
        "configuration",
        "details",
        "action",
        "group",
        "anomalies",
        "webhook",
        "delete",
    ],
)
async def test_missing_keys_error_names_the_operation(call, purpose):
    """Test that a missing API key is reported for the operation that needs it."""
    api = DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID, pincode=PIN_CODE
    )
    with pytest.raises(
        AuthenticationError,
        match=f"^API key and secret key required to {re.escape(purpose)}$",
    ):
        await call(api)


async def test_missing_pin_error_names_the_operation():
    """Test that a missing PIN code is reported for the operation that needs it."""
    api = DiagralAPI(
        username=USERNAME,
        password=PASSWORD,
        serial_id=SERIAL_ID,
        apikey=API_KEY,
        secret_key=SECRET_KEY,
    )
    with pytest.raises(
        AuthenticationError, match="^PIN code required to do system action stop$"
    ):
        await api.stop_system()


def test_api_key_errors_are_exported():
    """Test that the API key errors public methods raise import from the package."""
    import pydiagral  # noqa: PLC0415

    assert pydiagral.APIKeyCreationError is APIKeyCreationError
    assert pydiagral.APIValidationError is APIValidationError
    assert {"APIKeyCreationError", "APIValidationError"} <= set(pydiagral.__all__)


def test_pin_code_error_is_an_exported_authentication_error():
    """Test that `PinCodeError` imports from the package and is an `AuthenticationError`."""
    import pydiagral  # noqa: PLC0415

    assert pydiagral.PinCodeError is PinCodeError
    assert "PinCodeError" in pydiagral.__all__
    assert issubclass(PinCodeError, AuthenticationError)


#####################
# Session lifecycle #
#####################


async def test_request_after_exit_raises_session_error():
    """Test that a request on a closed client raises SessionError, not RuntimeError."""
    diagral = DiagralAPI(username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID)
    async with diagral:
        pass
    assert diagral.session is None
    with pytest.raises(SessionError):
        await diagral._request("GET", "users/me")  # noqa: SLF001


async def test_entering_twice_keeps_the_open_session():
    """Test that a second enter reuses the session instead of orphaning it."""
    diagral = DiagralAPI(username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID)
    async with diagral:
        first = diagral.session
        await diagral.__aenter__()
        assert diagral.session is first
    assert first.closed


async def test_client_reopens_its_session_after_exit():
    """Test that an owned session is recreated when the client is entered again."""
    diagral = DiagralAPI(username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID)
    async with diagral:
        pass
    async with diagral:
        assert diagral.session is not None
        assert not diagral.session.closed


async def test_injected_session_is_used_and_left_open():
    """Test that a caller's session carries the requests and is not closed on exit."""
    async with aiohttp.ClientSession() as session:
        async with DiagralAPI(
            username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID, session=session
        ) as diagral:
            assert diagral.session is session
            with patch.object(
                session, "request", return_value=_FakeResponse(200, {})
            ) as mock_session_request:
                await diagral._request("GET", "users/me")  # noqa: SLF001
        mock_session_request.assert_called_once()
        assert diagral.session is session
        assert not session.closed


async def test_closed_injected_session_raises_session_error():
    """Test that a caller's closed session is reported, not replaced."""
    session = aiohttp.ClientSession()
    await session.close()
    async with DiagralAPI(
        username=USERNAME, password=PASSWORD, serial_id=SERIAL_ID, session=session
    ) as diagral:
        assert diagral.session is session
        with pytest.raises(SessionError):
            await diagral._request("GET", "users/me")  # noqa: SLF001


class Response:
    """Supply the asynchronous response context consumed by ``_request``."""

    def __init__(
        self,
        status: int = 200,
        payload: Any = None,
        error: Exception | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        """Set the HTTP status, headers and simulated JSON response."""
        self.status = status
        self.headers = headers or {}
        self.json = AsyncMock(return_value=payload, side_effect=error)

    async def __aenter__(self) -> Self:
        """Enter the response context."""
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> bool:
        """Keep exceptions raised while handling the response visible."""
        return False


@pytest.fixture
def api() -> DiagralAPI:
    """Create a client with synthetic credentials and no network session."""
    return DiagralAPI(
        "audit@example.com",
        "private-password",
        "FACADE00C0FFEE",
        "private-api-key",
        "private-secret-key",
        "1234",
    )


def install_response(
    api: DiagralAPI,
    status: int = 200,
    payload: Any = None,
    error: Exception | None = None,
    headers: dict[str, str] | None = None,
) -> Response:
    """Provide a response without constructing a real HTTP connection."""
    response = Response(status, payload, error, headers)
    api.session = SimpleNamespace(closed=False, request=Mock(return_value=response))
    return response


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "exception"),
    [
        (401, AuthenticationError),
        (403, AuthenticationError),
        (422, ValidationError),
        (500, ServerError),
        (502, ServerError),
        (503, ServerError),
        (504, ServerError),
        (400, DiagralAPIError),
        (404, DiagralAPIError),
        (423, SystemBusyError),
        (429, SystemBusyError),
    ],
)
async def test_http_status_determines_error_even_with_non_json_body(
    api: DiagralAPI, status: int, exception: type[DiagralAPIError]
) -> None:
    """Recognize proxy HTML errors without masking their HTTP status."""
    response = install_response(
        api, status, error=aiohttp.ContentTypeError(None, (), message="HTML")
    )
    with pytest.raises(exception) as caught:
        await api._request("GET", "fake")  # noqa: SLF001 - exercise the transport boundary.
    assert caught.value.status_code == status
    assert "Diagral" in str(caught.value)
    assert f"(HTTP {status})" in str(caught.value)
    # "service error" would read as an outage for a request Diagral refused.
    assert ("service error" in str(caught.value)) is (status >= 500)
    if status in (403, 423, 429):
        response.json.assert_not_awaited()
    assert caught.value.detail is None


@pytest.mark.parametrize(
    ("status", "detail"),
    [(423, "System is busy, retry later."), (429, "Too many requests")],
    ids=["busy", "command-in-progress"],
)
async def test_busy_system_is_a_retryable_server_error(
    api: DiagralAPI, status: int, detail: str
) -> None:
    """Test that a busy system raises SystemBusyError, which callers retry as a ServerError."""
    install_response(api, status, {"detail": detail})
    with pytest.raises(ServerError) as caught:
        await api.get_system_status()
    assert type(caught.value) is SystemBusyError
    assert caught.value.status_code == status
    assert str(caught.value) == f"Diagral system busy, retry later (HTTP {status})"


def test_system_busy_error_is_exported_by_the_package() -> None:
    """Test that SystemBusyError can be imported from the package root."""
    import pydiagral  # noqa: PLC0415

    assert pydiagral.SystemBusyError is SystemBusyError
    assert "SystemBusyError" in pydiagral.__all__


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [204, 205])
async def test_empty_success_does_not_parse_json(api: DiagralAPI, status: int) -> None:
    """Accept successful responses with no body."""
    response = install_response(api, status, error=AssertionError("No body"))
    assert await api._request("DELETE", "fake") == ({}, status)  # noqa: SLF001
    response.json.assert_not_awaited()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload", [[], None, "text"])
async def test_success_requires_valid_object(api: DiagralAPI, payload: Any) -> None:
    """Reject JSON responses which cannot be mapped to API models."""
    install_response(api, 200, payload)
    with pytest.raises(ValidationError) as caught:
        await api._request("GET", "fake")  # noqa: SLF001
    assert caught.value.status_code == 200
    assert "Diagral" in str(caught.value)
    assert "(HTTP 200)" in str(caught.value)


@pytest.mark.asyncio
async def test_success_rejects_malformed_json(api: DiagralAPI) -> None:
    """Report invalid JSON separately from HTTP and network failures."""
    install_response(api, 200, error=ValueError("invalid JSON"))
    with pytest.raises(ValidationError) as caught:
        await api._request("GET", "fake")  # noqa: SLF001
    assert caught.value.status_code == 200
    assert "Diagral" in str(caught.value)
    assert "(HTTP 200)" in str(caught.value)


async def test_list_body_accepts_a_json_list(api: DiagralAPI) -> None:
    """Test that a request expecting a list returns the list Diagral sent."""
    install_response(api, 200, [{"serial_id": "FACADE00C0FFEE"}])
    assert await api._request("GET", "users/systems", list_body=True) == (  # noqa: SLF001
        [{"serial_id": "FACADE00C0FFEE"}],
        200,
    )


@pytest.mark.parametrize("payload", [{}, None, "text"], ids=["object", "null", "text"])
async def test_list_body_rejects_anything_but_a_list(
    api: DiagralAPI, payload: Any
) -> None:
    """Test that a request expecting a list rejects any other JSON value."""
    install_response(api, 200, payload)
    with pytest.raises(ValidationError, match=r"Expected a JSON list from Diagral"):
        await api._request("GET", "users/systems", list_body=True)  # noqa: SLF001


async def test_ping_calls_the_unversioned_root_without_credentials(
    api: DiagralAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that ping reads the cloud status from the root, at the current BASE_URL."""
    monkeypatch.setattr("pydiagral.api.BASE_URL", "http://fake-cloud")
    install_response(api, 200, {"status": "we're alive"})
    ping = await api.ping()
    assert ping.status == "we're alive"
    request = api.session.request  # type: ignore[union-attr]
    assert request.call_args.args == ("GET", "http://fake-cloud/")
    assert request.call_args.kwargs["headers"] == {}


async def test_versioned_requests_keep_the_api_version(
    api: DiagralAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that other requests still go under the API version, at the current BASE_URL."""
    monkeypatch.setattr("pydiagral.api.BASE_URL", "http://fake-cloud")
    install_response(api, 200, {})
    await api._request("GET", "users/me")  # noqa: SLF001
    request = api.session.request  # type: ignore[union-attr]
    assert request.call_args.args == ("GET", "http://fake-cloud/v1/users/me")


def freeze_clock(monkeypatch: pytest.MonkeyPatch, sent_at: float, round_trip: float):
    """Make `_request` see a fixed send time and round trip, without touching the loop."""
    monkeypatch.setattr(
        api_module,
        "time",
        SimpleNamespace(
            time=Mock(return_value=sent_at),
            monotonic=Mock(side_effect=[100.0, 100.0 + round_trip]),
        ),
    )


# The server's Date names 22:26:00; the round trip's middle is 22:27:00.5 local.
SERVER_DATE = "Tue, 22 Dec 2026 22:26:00 GMT"
LOCAL_SENT_AT = datetime(2026, 12, 22, 22, 27, 0, 300000, tzinfo=UTC).timestamp()


def test_clock_offset_is_unknown_before_any_response(api: DiagralAPI) -> None:
    """Test that no clock offset is reported before Diagral has answered."""
    assert api.clock_offset is None


@pytest.mark.parametrize(
    "date",
    [SERVER_DATE, "Tue, 22 Dec 2026 22:26:00 -0000", "Tue, 22 Dec 2026 23:26:00 +0100"],
    ids=["gmt", "no-zone", "offset-zone"],
)
async def test_ping_measures_the_clock_offset(
    api: DiagralAPI, monkeypatch: pytest.MonkeyPatch, date: str
) -> None:
    """Test that the offset compares the round trip's middle with the Date header."""
    freeze_clock(monkeypatch, LOCAL_SENT_AT, round_trip=0.4)
    install_response(api, 200, {"status": "we're alive"}, headers={"Date": date})
    await api.ping()
    # Local 22:27:00.5 against the middle of Diagral's second, 22:26:00.5.
    assert api.clock_offset == pytest.approx(60.0)


async def test_clock_offset_is_measured_on_a_rejected_request(
    api: DiagralAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that a 401 still reports the clock offset, the cause it may reveal."""
    freeze_clock(monkeypatch, LOCAL_SENT_AT, round_trip=0.4)
    install_response(api, 401, {}, headers={"Date": SERVER_DATE})
    with pytest.raises(AuthenticationError):
        await api.get_system_status()
    assert api.clock_offset == pytest.approx(60.0)


@pytest.mark.parametrize(
    "headers",
    [{}, {"Date": "not a date"}, {"Date": ""}],
    ids=["missing", "unreadable", "empty"],
)
async def test_clock_offset_ignores_a_response_without_a_readable_date(
    api: DiagralAPI, monkeypatch: pytest.MonkeyPatch, headers: dict[str, str]
) -> None:
    """Test that a missing or unreadable Date keeps the last offset, without error."""
    freeze_clock(monkeypatch, LOCAL_SENT_AT, round_trip=0.4)
    install_response(api, 200, {"status": "we're alive"}, headers={"Date": SERVER_DATE})
    await api.ping()

    freeze_clock(monkeypatch, LOCAL_SENT_AT, round_trip=0.4)
    install_response(api, 200, {"status": "we're alive"}, headers=headers)
    await api.ping()
    assert api.clock_offset == pytest.approx(60.0)


async def test_clock_offset_ignores_a_slow_response(
    api: DiagralAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Test that a slow answer, whose Date may sit anywhere in it, keeps the last offset."""
    freeze_clock(monkeypatch, LOCAL_SENT_AT, round_trip=30.0)
    install_response(api, 200, {"status": "we're alive"}, headers={"Date": SERVER_DATE})
    await api.ping()
    assert api.clock_offset is None

    freeze_clock(monkeypatch, LOCAL_SENT_AT, round_trip=0.4)
    await api.ping()
    freeze_clock(monkeypatch, LOCAL_SENT_AT, round_trip=30.0)
    await api.ping()
    assert api.clock_offset == pytest.approx(60.0)


async def test_ping_reports_an_unavailable_cloud(api: DiagralAPI) -> None:
    """Test that ping raises ServerError when the cloud answers with a 5xx status."""
    install_response(api, 503, {"detail": "maintenance"})
    with pytest.raises(ServerError):
        await api.ping()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "error", [aiohttp.ClientConnectionError("offline"), TimeoutError()]
)
async def test_network_and_timeout_are_not_authentication_errors_or_retried(
    api: DiagralAPI, error: Exception
) -> None:
    """Classify transport failure without repeating a command."""
    request = Mock(side_effect=error)
    api.session = SimpleNamespace(closed=False, request=request)
    with pytest.raises(ClientError):
        await api._request("POST", "fake-command")  # noqa: SLF001
    request.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [ServerError("offline", 503), ClientError("timeout")])
async def test_login_preserves_transient_error_category(
    api: DiagralAPI, error: DiagralAPIError
) -> None:
    """Do not turn a cloud outage into an invalid-credentials error."""
    api.session = SimpleNamespace(closed=False)
    with (
        patch.object(api, "_request", new=AsyncMock(side_effect=error)),
        pytest.raises(type(error)) as caught,
    ):
        await api.login()
    assert caught.value is error


@pytest.mark.asyncio
async def test_no_anomalies_and_subscription_conflict_are_preserved(
    api: DiagralAPI,
) -> None:
    """Preserve recognized protocol details while removing private suffixes."""
    install_response(api, 404, {"detail": "No anomalies found for private-serial"})
    assert await api.get_anomalies() == {}
    install_response(
        api, 409, {"detail": "Subscription already exists for private-serial"}
    )
    with pytest.raises(DiagralAPIError, match="subscription already exists") as caught:
        await api.register_webhook("https://example.com/hook", subscribe_to_state=True)
    assert caught.value.status_code == 409
    assert caught.value.detail == "Subscription already exists"
    assert "private-serial" not in str(caught.value)


@pytest.mark.parametrize(
    ("status", "detail", "kept"),
    [
        (
            500,
            (
                "could not establish connection to system SOAP fault occurred: "
                "The TTV FACADE00C0FFEE was not found"
            ),
            "could not establish connection to system",
        ),
        (
            503,
            "SOAP service temporarily unavailable.",
            "SOAP service temporarily unavailable.",
        ),
        (500, "Internal failure for FACADE00C0FFEE", None),
    ],
    ids=["box-unreachable", "box-not-answering", "unknown"],
)
async def test_server_error_keeps_why_the_box_was_not_reached(
    api: DiagralAPI, status: int, detail: str, kept: str | None
) -> None:
    """Test that a 5xx keeps Diagral's known reason, never the serial after it."""
    install_response(api, status, {"detail": detail})
    with pytest.raises(ServerError) as caught:
        await api.get_system_status()
    assert caught.value.status_code == status
    assert caught.value.detail == kept
    assert str(caught.value).startswith(f"Diagral service error (HTTP {status})")
    assert "FACADE00C0FFEE" not in str(caught.value)


def test_diagral_api_error_detail_defaults_to_none() -> None:
    """Test that an error raised without a Diagral detail reports none."""
    error = DiagralAPIError("Diagral API error (HTTP 400)", 400)
    assert error.detail is None
    assert DiagralAPIError("x", detail="No anomalies found").detail == (
        "No anomalies found"
    )


@pytest.mark.parametrize(
    ("status", "body"),
    [(400, {"detail": "Unknown about private-serial"}), (404, "not json")],
    ids=["unknown-detail", "non-object-body"],
)
async def test_unknown_or_missing_detail_is_none(
    api: DiagralAPI, status: int, body: Any
) -> None:
    """Test that `detail` is None when Diagral sent no known message."""
    install_response(api, status, body)
    with pytest.raises(DiagralAPIError) as caught:
        await api.get_configuration()
    assert caught.value.detail is None


@pytest.mark.parametrize(
    ("body", "logged"),
    [
        ("Key not allowed anymore", "JSON str: Key not allowed anymore"),
        ({"detail": "Key not allowed"}, "JSON object: Key not allowed"),
        ({"message": "some text"}, "JSON object: {'message': '<str:9>'}"),
        (["some text"], "JSON list: ['<str:9>']"),
        (None, "JSON NoneType: None"),
    ],
    ids=["string", "detail", "no-detail", "list", "null"],
)
async def test_unknown_error_body_is_logged(
    api: DiagralAPI, caplog: pytest.LogCaptureFixture, body: Any, logged: str
) -> None:
    """Test that an unrecognized error body reaches the debug log, not the exception."""
    install_response(api, 401, body)
    with (
        caplog.at_level(logging.DEBUG, logger="pydiagral"),
        pytest.raises(AuthenticationError) as caught,
    ):
        await api.get_configuration()
    assert f"Unrecognized Diagral error (HTTP 401), {logged}" in caplog.text
    assert str(caught.value) == "Diagral authentication error (HTTP 401)"
    assert caught.value.detail is None


@pytest.mark.parametrize(
    "error",
    [aiohttp.ContentTypeError(None, (), message="HTML"), ValueError("bad JSON")],
    ids=["html", "malformed"],
)
async def test_unreadable_error_body_is_logged_as_not_json(
    api: DiagralAPI, caplog: pytest.LogCaptureFixture, error: Exception
) -> None:
    """Test that an error page that is not JSON is not logged as an empty object."""
    install_response(api, 502, error=error)
    with (
        caplog.at_level(logging.DEBUG, logger="pydiagral"),
        pytest.raises(ServerError),
    ):
        await api.get_configuration()
    assert "Unrecognized Diagral error (HTTP 502), not JSON" in caplog.text
    assert "JSON object" not in caplog.text


async def test_unknown_error_body_is_not_processed_without_debug(
    api: DiagralAPI, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that the error text is neither masked nor logged when DEBUG is off."""
    install_response(api, 401, "Key not allowed anymore")
    with (
        caplog.at_level(logging.INFO, logger="pydiagral.api"),
        patch.object(api_module, "mask_text") as mask,
        pytest.raises(AuthenticationError),
    ):
        await api.get_configuration()
    mask.assert_not_called()
    assert "Unrecognized" not in caplog.text


async def test_unknown_error_log_masks_identifiers(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Test that the logged text of an unknown error holds no credential."""
    secrets = [USERNAME, "secretword", SERIAL_ID, "keyword", "hmacword", PIN_CODE]
    api = DiagralAPI(
        username=USERNAME,
        password="secretword",
        serial_id=SERIAL_ID,
        apikey="keyword",
        secret_key="hmacword",
        pincode=PIN_CODE,
    )
    install_response(api, 401, f"Refused {' '.join(secrets)} {SERIAL_ID.lower()}")
    with (
        caplog.at_level(logging.DEBUG, logger="pydiagral"),
        pytest.raises(AuthenticationError),
    ):
        await api.get_configuration()
    line = next(m for m in caplog.messages if m.startswith("Unrecognized"))
    assert "Refused" in line
    for secret in secrets:
        assert secret.lower() not in line.lower()


async def test_known_error_is_not_logged_as_unrecognized(
    api: DiagralAPI, caplog: pytest.LogCaptureFixture
) -> None:
    """Test that a recognized reason adds no line to the log."""
    install_response(api, 401, {"detail": "Invalid API key for this system"})
    with (
        caplog.at_level(logging.DEBUG, logger="pydiagral"),
        pytest.raises(AuthenticationError),
    ):
        await api.get_configuration()
    assert "Unrecognized" not in caplog.text


@pytest.mark.parametrize(
    ("text", "masked"),
    [
        ("Field serial_id isn't valid.", "Field serial_id isn't valid."),
        ("Unknown 'FACADE00C0FFEE'!", f"Unknown {REDACTED}"),
        ("See https://a.example/token", f"See {REDACTED}"),
        ("User bob@example.com", f"User {REDACTED}"),
        ("Hidden, HIDDEN", f"{REDACTED} , {REDACTED}"),
        ("Key some-secret-key", f"Key {REDACTED}"),
        (f"Token {'a' * 21}", f"Token {REDACTED}"),
        ("word " * 100, f"{('word ' * 40)[:200]}..."),
        ("", ""),
    ],
    ids=[
        "words",
        "serial",
        "url",
        "email",
        "secret",
        "hyphens",
        "long-word",
        "long",
        "empty",
    ],
)
def test_mask_text(text: str, masked: str) -> None:
    """Test that only plain words survive in a masked text."""
    assert mask_text(text, ["hidden", None, ""]) == masked


async def test_rejected_pin_raises_pin_code_error(api: DiagralAPI) -> None:
    """Test that Diagral's "Invalid PIN code" raises PinCodeError on any call."""
    install_response(api, 401, {"detail": "Invalid PIN code"})
    with pytest.raises(PinCodeError) as caught:
        await api.get_system_status()
    assert str(caught.value) == "Diagral rejected the PIN code (HTTP 401)"
    assert caught.value.status_code == 401
    assert caught.value.detail == "Invalid PIN code"


@pytest.mark.parametrize(
    ("detail", "kept"),
    [
        ("Invalid API key for this system", "Invalid API key for this system"),
        ("Timestamp is too old or invalid", "Timestamp is too old or invalid"),
        ("Authentication failed. Please provide valid credentials.", None),
        (None, None),
    ],
    ids=["key-lost-access", "timestamp", "generic", "no-detail"],
)
async def test_other_401_stays_an_authentication_error(
    api: DiagralAPI, detail: str | None, kept: str | None
) -> None:
    """Test that a 401 other than the PIN is not reported as a PIN error."""
    install_response(api, 401, {"detail": detail})
    with pytest.raises(AuthenticationError) as caught:
        await api.get_system_status()
    assert type(caught.value) is AuthenticationError
    assert caught.value.detail == kept
    expected = "Diagral authentication error (HTTP 401)"
    assert str(caught.value) == (f"{expected}: {kept}" if kept else expected)


@pytest.mark.parametrize(
    "url",
    ["http://hook.example.com/webhook", "ftp://hook.example.com", "hook.example.com"],
    ids=["http", "ftp", "no-scheme"],
)
@pytest.mark.parametrize("action", ["register", "update"])
async def test_webhook_url_must_use_https(
    api: DiagralAPI, action: str, url: str
) -> None:
    """Test that a webhook URL without https is refused before anything is sent."""
    install_response(api, 200, {})
    method = getattr(api, f"{action}_webhook")
    with pytest.raises(ValidationError) as caught:
        await method(url, subscribe_to_state=True)
    assert str(caught.value) == "Invalid webhook URL. Must start with https://"
    assert "hook.example.com" not in str(caught.value)
    api.session.request.assert_not_called()


async def test_webhook_url_scheme_is_case_insensitive(api: DiagralAPI) -> None:
    """Test that an upper-case https scheme is accepted, as URL schemes are."""
    install_response(
        api,
        201,
        {
            "transmitter_id": "FACADE00C0FFEE",
            "webhook_url": "HTTPS://hook.example.com/webhook",
            "subscriptions": {"anomaly": False, "alert": False, "state": True},
        },
    )
    webhook = await api.register_webhook(
        "HTTPS://hook.example.com/webhook", subscribe_to_state=True
    )
    assert webhook is not None
    api.session.request.assert_called_once()


@pytest.mark.parametrize(
    "reason",
    [
        "Webhook endpoint answered 500",
        "Webhook endpoint did not answer within 3 s",
        "Webhook endpoint could not be reached",
        "Webhook host could not be resolved",
        "Webhook URL must point to a public address",
        "Webhook URL must use https",
    ],
    ids=["non-2xx", "timeout", "unreachable", "dns", "private-address", "http"],
)
@pytest.mark.parametrize("action", ["register", "update"])
async def test_webhook_refusal_keeps_diagral_reason(
    api: DiagralAPI, action: str, reason: str
) -> None:
    """Test that a webhook Diagral could not verify says why, so users can fix it."""
    install_response(api, 422, {"detail": reason})
    method = getattr(api, f"{action}_webhook")
    with pytest.raises(ValidationError) as caught:
        await method("https://example.com/hook", subscribe_to_state=True)
    assert str(caught.value) == f"Diagral request validation error (HTTP 422): {reason}"
    assert caught.value.status_code == 422
    assert caught.value.detail == reason


@pytest.mark.parametrize(
    "detail",
    [
        "Something else about private-serial",
        [{"loc": ["body", "webhook_url"], "input": "https://private.example/hook"}],
        None,
    ],
    ids=["unknown-text", "fastapi-validation-list", "no-detail"],
)
async def test_unknown_validation_detail_is_not_echoed(
    api: DiagralAPI, detail: Any
) -> None:
    """Test that a 422 detail outside the known messages stays out of the error."""
    install_response(api, 422, {"detail": detail})
    with pytest.raises(ValidationError) as caught:
        await api.register_webhook("https://example.com/hook", subscribe_to_state=True)
    assert str(caught.value) == "Diagral request validation error (HTTP 422)"
    assert caught.value.detail is None
    assert "private" not in str(caught.value)


async def test_invalid_serial_keeps_diagral_reason(api: DiagralAPI) -> None:
    """Test that a serial Diagral refuses says what a serial must look like."""
    install_response(
        api, 400, {"detail": "serial_id must be 14 hexadecimal characters."}
    )
    with pytest.raises(DiagralAPIError) as caught:
        await api.get_configuration()
    assert str(caught.value) == (
        "Diagral API error (HTTP 400): serial_id must be 14 hexadecimal characters."
    )
    assert caught.value.status_code == 400
    assert caught.value.detail == "serial_id must be 14 hexadecimal characters."


@pytest.mark.parametrize("action", ["update_webhook", "delete_webhook"])
async def test_missing_subscription_keeps_hass_diagral_signal(
    api: DiagralAPI, action: str
) -> None:
    """Test that PUT and DELETE without a subscription keep "No subscription found for"."""
    install_response(api, 404, {"detail": "No subscription found for private-serial"})
    method = getattr(api, action)
    args = ("https://example.com/hook",) if action == "update_webhook" else ()
    with pytest.raises(DiagralAPIError) as caught:
        await method(*args)
    assert (
        str(caught.value) == "Diagral API error (HTTP 404): No subscription found for"
    )
    assert caught.value.status_code == 404
    assert caught.value.detail == "No subscription found for"


async def test_former_missing_subscription_message_is_not_kept(
    api: DiagralAPI,
) -> None:
    """Test that the message Diagral no longer sends is not treated as a known one."""
    install_response(
        api, 400, {"detail": "There is no subscription for private-serial"}
    )
    with pytest.raises(DiagralAPIError) as caught:
        await api.update_webhook("https://example.com/hook")
    assert str(caught.value) == "Diagral API error (HTTP 400)"


@pytest.mark.parametrize(
    ("detail", "missing_subscription"),
    [
        ("No subscription found for private-serial", True),
        ("Unknown endpoint for private-serial", False),
    ],
    ids=["missing-subscription", "unrelated-404"],
)
async def test_get_webhook_preserves_missing_subscription_without_private_detail(
    api: DiagralAPI, detail: str, missing_subscription: bool
) -> None:
    """Keep HA's no-subscription signal through the real HTTP error handler."""
    install_response(api, 404, {"detail": detail})
    with pytest.raises(DiagralAPIError) as caught:
        await api.get_webhook()
    message = str(caught.value)
    assert ("No subscription found for" in message) is missing_subscription
    assert caught.value.status_code == 404
    assert message.startswith("Diagral API error (HTTP 404)")
    assert "private-serial" not in message
    assert "private-api-key" not in message
    api.session.request.assert_called_once()
    method, url = api.session.request.call_args.args
    assert method == "GET"
    assert url.endswith("/webhooks/FACADE00C0FFEE/subscription")


@pytest.mark.asyncio
async def test_secrets_do_not_appear_in_debug_logs_or_error_messages(
    api: DiagralAPI, caplog: pytest.LogCaptureFixture
) -> None:
    """Exclude credentials, payloads and URLs from diagnostics."""
    caplog.set_level(logging.DEBUG, logger="pydiagral")
    install_response(api, 200, {"access_token": "private-bearer-token"})
    await api.login()
    ApiKeyWithSecret.from_dict(
        {"api_key": "private-new-key", "secret_key": "private-new-secret"}
    )
    install_response(api, 400, {"detail": "private-password private-new-secret"})
    with pytest.raises(DiagralAPIError) as caught:
        await api._request(  # noqa: SLF001
            "DELETE",
            "users/systems/FACADE00C0FFEE/api_keys/private-url-key",
            headers={"X-PIN-CODE": "1234", "Authorization": "private-bearer-token"},
            log_endpoint=f"users/systems/FACADE00C0FFEE/api_keys/{REDACTED}",
        )
    output = caplog.text + str(caught.value)
    for secret in (
        "private-password",
        "private-api-key",
        "private-secret-key",
        "private-bearer-token",
        "private-new-key",
        "private-new-secret",
        "private-url-key",
        "1234",
    ):
        assert secret not in output
    assert "audit@example.com" not in caplog.text
    assert "**REDACTED**" in caplog.text


@pytest.mark.asyncio
async def test_webhook_callback_url_is_redacted(
    api: DiagralAPI, caplog: pytest.LogCaptureFixture
) -> None:
    """Keep the callback's capability secret in redacted request/model logs."""
    caplog.set_level(logging.DEBUG, logger="pydiagral")
    callback_url = "https://example.com/api/webhook/private-callback-token"
    install_response(api, 200, {})
    await api._request(  # noqa: SLF001
        "POST",
        "webhooks/FACADE00C0FFEE/subscription",
        json={"webhook_url": callback_url},
    )
    assert callback_url not in caplog.text
    assert "private-callback-token" not in caplog.text
    assert f"https://example.com/{REDACTED}" in caplog.text
    assert f"webhooks/{REDACTED}/subscription" in caplog.text
    assert "FACADE00C0FFEE" not in caplog.text


@pytest.mark.asyncio
async def test_ephemeral_keys_are_cleared_after_success() -> None:
    """Remove deleted temporary keys from both the result and client memory."""
    api = DiagralAPI("audit@example.com", "password", SERIAL_ID, pincode="1234")
    api.session = SimpleNamespace(closed=False)
    with patch.object(
        api,
        "_request",
        new=AsyncMock(
            side_effect=[
                ({"access_token": "token"}, 200),
                ({"api_key": "key", "secret_key": "secret"}, 200),
                ({"api_keys": [{"api_key": "key"}]}, 200),
                ({}, 200),
                ({}, 204),
            ]
        ),
    ):
        result = await api.try_connection(ephemeral=True)
    assert result.result
    assert result.keys is None
    assert api._DiagralAPI__apikey is None  # noqa: SLF001 - verify secret cleanup.
    assert api._DiagralAPI__secret_key is None  # noqa: SLF001


@pytest.mark.asyncio
@pytest.mark.parametrize("cleanup_error", [None, ClientError("cleanup unavailable")])
async def test_ephemeral_cleanup_preserves_original_connection_failure(
    cleanup_error: DiagralAPIError | None,
) -> None:
    """Attempt temporary-key deletion without masking the failed status read."""
    api = DiagralAPI("audit@example.com", "password", SERIAL_ID, pincode="1234")
    api.session = SimpleNamespace(closed=False)
    original_error = ServerError("status unavailable", 503)
    with (
        patch.object(
            api,
            "_request",
            new=AsyncMock(
                side_effect=[
                    ({"access_token": "token"}, 200),
                    ({"api_key": "key", "secret_key": "secret"}, 200),
                    ({"api_keys": [{"api_key": "key"}]}, 200),
                    original_error,
                    cleanup_error or ({}, 204),
                ]
            ),
        ) as request,
        pytest.raises(ServerError) as caught,
    ):
        await api.try_connection(ephemeral=True)
    assert caught.value is original_error
    assert request.await_count == 5
    assert request.call_args.args[0] == "DELETE"
    if cleanup_error is None:
        assert api._DiagralAPI__apikey is None  # noqa: SLF001 - verify successful deletion.
        assert api._DiagralAPI__secret_key is None  # noqa: SLF001


@pytest.mark.parametrize("ephemeral", [True, False], ids=["ephemeral", "kept"])
async def test_try_connection_reports_a_rejected_pin_on_a_created_key(
    ephemeral: bool,
) -> None:
    """Test that a rejected PIN reaches the caller and the created key is deleted."""
    api = DiagralAPI("audit@example.com", "password", SERIAL_ID, pincode="1234")
    api.session = SimpleNamespace(closed=False)
    rejected = PinCodeError(
        "Diagral rejected the PIN code (HTTP 401)", 401, detail="Invalid PIN code"
    )
    with (
        patch.object(
            api,
            "_request",
            new=AsyncMock(
                side_effect=[
                    ({"access_token": "token"}, 200),
                    ({"api_key": "key", "secret_key": "secret"}, 200),
                    ({"api_keys": [{"api_key": "key"}]}, 200),
                    rejected,
                    ({}, 204),
                ]
            ),
        ) as request,
        pytest.raises(PinCodeError) as caught,
    ):
        await api.try_connection(ephemeral=ephemeral)
    assert caught.value is rejected
    assert request.call_args.args[0] == "DELETE"
    assert api._DiagralAPI__apikey is None  # noqa: SLF001 - the key is not handed over.


@pytest.mark.parametrize(
    ("keys_given", "error"),
    [
        (True, AuthenticationError("Diagral authentication error (HTTP 401)", 401)),
        (False, AuthenticationError("Diagral authentication error (HTTP 401)", 401)),
        (False, AuthenticationError("Diagral authentication error (HTTP 403)", 403)),
    ],
    ids=["given-keys-401", "created-key-401", "created-key-403"],
)
async def test_try_connection_keeps_other_authentication_errors(
    keys_given: bool, error: AuthenticationError
) -> None:
    """Test that a refusal the PIN cannot be singled out for stays an `AuthenticationError`."""
    keys = {"apikey": "key", "secret_key": "secret"} if keys_given else {}
    api = DiagralAPI("audit@example.com", "password", SERIAL_ID, pincode="1234", **keys)
    api.session = SimpleNamespace(closed=False)
    responses: list = (
        [error]
        if keys_given
        else [
            ({"access_token": "token"}, 200),
            ({"api_key": "key", "secret_key": "secret"}, 200),
            ({"api_keys": [{"api_key": "key"}]}, 200),
            error,
            ({}, 204),
        ]
    )
    with (
        patch.object(api, "_request", new=AsyncMock(side_effect=responses)),
        pytest.raises(AuthenticationError) as caught,
    ):
        await api.try_connection()
    assert caught.value is error
    assert not isinstance(caught.value, PinCodeError)


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [ServerError("offline", 503), ClientError("timeout")])
async def test_key_creation_preserves_transient_error_category(
    api: DiagralAPI, error: DiagralAPIError
) -> None:
    """Keep cloud/transport failures distinguishable from a rejected API key."""
    api.session = SimpleNamespace(closed=False)
    with (
        patch.object(
            api,
            "_request",
            new=AsyncMock(
                side_effect=[
                    ({"access_token": "token"}, 200),
                    error,
                ]
            ),
        ),
        pytest.raises(type(error)) as caught,
    ):
        await api.set_apikey()
    assert caught.value is error


@pytest.mark.asyncio
async def test_transport_exception_traceback_does_not_expose_private_url(
    api: DiagralAPI,
) -> None:
    """Suppress transport exception context which can contain secret URLs."""
    api.session = SimpleNamespace(
        closed=False,
        request=Mock(side_effect=aiohttp.ClientConnectionError("private-url-key")),
    )
    with pytest.raises(ClientError) as caught:
        await api._request("DELETE", "fake")  # noqa: SLF001
    rendered = "".join(traceback.format_exception(caught.value))
    assert "private-url-key" not in rendered


@pytest.fixture
def notification() -> dict[str, Any]:
    """Supply the required notification fields with no optional objects."""
    return {
        "transmitter_id": "FACADE00C0FFEE",
        "alarm_code": "3401",
        "date_time": "2026-10-22T10:00:00Z",
    }


@pytest.mark.parametrize(
    "additional", [{}, {"detail": None, "user": None, "group_index": None}]
)
def test_optional_fields_can_be_absent_or_null(
    notification: dict[str, Any], additional: dict[str, Any]
) -> None:
    """Accept notifications with absent or explicitly null optional data."""
    data = WebHookNotification.from_dict({**notification, **additional})
    assert data.alarm_type == "STATUS"
    assert data.detail.device_type is None
    assert data.detail.device_index is None
    assert data.user is None
    assert data.group_index is None


def test_numeric_indexes_and_unknown_code_are_preserved(
    notification: dict[str, Any],
) -> None:
    """Normalize numeric indexes while preserving unknown event codes."""
    data = WebHookNotification.from_dict(
        {
            **notification,
            "alarm_code": 9999,
            "group_index": 2,
            "detail": {"device_index": 3},
        }
    )
    assert (
        data.alarm_type,
        data.alarm_code,
        data.group_index,
        data.detail.device_index,
    ) == (
        "UNKNOWN",
        "9999",
        "2",
        "3",
    )


@pytest.mark.parametrize(
    "replacement",
    [
        {"transmitter_id": None},
        {"alarm_code": None},
        {"alarm_code": True},
        {"alarm_code": "wrong"},
        {"alarm_code": "²"},
        {"alarm_code": "1" * 5000},
        {"date_time": None},
        {"date_time": "not-a-date"},
        {"detail": []},
        {"user": "bad"},
        {"group_index": []},
        {"detail": {"device_index": {}}},
        {"user": {"username": []}},
    ],
)
def test_invalid_notification_field_raises_value_error(
    notification: dict[str, Any], replacement: dict[str, Any]
) -> None:
    """Reject malformed fields with a consistent, safe validation error."""
    with pytest.raises(ModelValidationError) as caught:
        WebHookNotification.from_dict({**notification, **replacement})
    assert isinstance(caught.value, ValueError)


@pytest.mark.parametrize("payload", [None, [], "bad", {}])
def test_invalid_notification_raises_value_error(payload: Any) -> None:
    """Reject non-object or incomplete notifications predictably."""
    with pytest.raises(ModelValidationError) as caught:
        WebHookNotification.from_dict(payload)
    assert isinstance(caught.value, ValueError)


def test_invalid_notification_date_does_not_expose_payload(
    notification: dict[str, Any],
) -> None:
    """Keep the parser's raw input out of a logged validation traceback."""
    payload = {**notification, "date_time": "private-value"}
    with pytest.raises(ModelValidationError) as caught:
        WebHookNotification.from_dict(payload)
    assert "private-value" not in "".join(traceback.format_exception(caught.value))


############################
# Model payload validation #
############################

_ANOMALY_DEVICE = {"serial": "SN1", "anomaly_names": [{"id": 1, "name": "Low Battery"}]}


def test_anomalies_payload_that_is_not_an_object_is_rejected():
    """Test that only a payload which is not an object at all is refused."""
    with pytest.raises(ModelValidationError, match=r"Invalid Anomalies payload"):
        Anomalies.from_dict([])


@pytest.mark.parametrize(
    ("payload", "problem"),
    [
        ({}, "is missing"),
        ({"created_at": "private-date"}, "is not an ISO date"),
        ({"created_at": 1739700912}, "is not an ISO date"),
    ],
    ids=["no-created-at", "bad-date", "numeric-date"],
)
@pytest.mark.usefixtures("unreported_fields")
def test_anomalies_without_a_readable_date_warn_once(caplog, payload, problem):
    """Test that a missing or unreadable `created_at` reads as None, with one warning."""
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        first = Anomalies.from_dict(payload)
        Anomalies.from_dict(payload)
    assert first.created_at is None
    warnings = [r.getMessage() for r in caplog.records]
    assert len(warnings) == 1
    assert "created_at" in warnings[0]
    assert problem in warnings[0]
    assert "private-date" not in caplog.text


@pytest.mark.usefixtures("unreported_fields")
def test_anomalies_skip_malformed_entries_and_keep_the_rest(caplog):
    """Test that a malformed entry is dropped with a warning, not the whole answer."""
    payload = {
        "created_at": "2025-02-16T10:15:12",
        "sensors": [None, _ANOMALY_DEVICE, "private-entry"],
        "sirens": "private-list",
        "commands": [
            {"serial": "SN3", "anomaly_names": [1, {"id": 2, "name": "Tamper"}]}
        ],
        "badges": [{"serial": "SN4", "anomaly_names": "private-names"}],
    }
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        anomalies = Anomalies.from_dict(payload)

    assert [device.serial for device in anomalies.sensors] == ["SN1"]
    assert anomalies.sirens == []
    assert anomalies.commands[0].anomaly_names == [AnomalyName(id=2, name="Tamper")]
    assert anomalies.badges[0].anomaly_names == []
    assert {
        (e["model"], e["field"], e["problem"]) for e in models.unexpected_data()
    } == {
        ("Anomalies", "sensors", "has an entry that is not an object"),
        ("Anomalies", "sirens", "is not a list"),
        ("AnomalyDetail", "anomaly_names", "has an entry that is not an object"),
        ("AnomalyDetail", "anomaly_names", "is not a list"),
    }
    assert "private" not in caplog.text


async def test_get_anomalies_keeps_the_rest_of_a_malformed_answer() -> None:
    """Test that a malformed anomaly no longer makes `get_anomalies()` fail."""
    diagral = _signed_client()
    body = {"sensors": [None, _ANOMALY_DEVICE]}
    with patch.object(diagral, "_request", new=AsyncMock(return_value=(body, 200))):
        anomalies = await diagral.get_anomalies()

    assert anomalies.created_at is None
    assert [device.serial for device in anomalies.sensors] == ["SN1"]


def test_anomalies_accept_null_device_lists_and_names():
    """Test that null device lists and anomaly names read as empty."""
    anomalies = Anomalies.from_dict(
        {
            "created_at": "2025-02-16T10:15:12",
            "sensors": None,
            "sirens": [{"serial": "SN2", "anomaly_names": None}],
        }
    )
    assert anomalies.sensors == []
    assert anomalies.sirens[0].anomaly_names == []


def test_anomaly_names_ignore_unknown_keys():
    """Test that an extra key in an anomaly name does not break parsing."""
    device = {**_ANOMALY_DEVICE, "anomaly_names": [{"id": 1, "name": "x", "new": 2}]}
    anomalies = Anomalies.from_dict(
        {"created_at": "2025-02-16T10:15:12", "sensors": [device]}
    )
    assert anomalies.sensors[0].anomaly_names == [AnomalyName(id=1, name="x")]


@pytest.mark.parametrize(
    ("created_at", "expected"),
    [
        ("2025-02-16T10:15:12", datetime(2025, 2, 16, 10, 15, 12, tzinfo=UTC)),
        ("2025-02-16T10:15:12+02:00", datetime(2025, 2, 16, 8, 15, 12, tzinfo=UTC)),
    ],
    ids=["naive-is-utc", "offset-converted"],
)
def test_anomalies_created_at_is_utc(created_at, expected):
    """Test that `created_at` is UTC, converting an explicit offset."""
    anomalies = Anomalies.from_dict({"created_at": created_at})
    assert anomalies.created_at == expected
    assert anomalies.created_at.utcoffset().total_seconds() == 0


def test_api_keys_ignore_unknown_keys_and_missing_list():
    """Test that API key entries may carry extra keys and the list may be absent."""
    keys = ApiKeys.from_dict({"api_keys": [{"api_key": "k", "created_at": "x"}]})
    assert [key.api_key for key in keys.api_keys] == ["k"]
    assert ApiKeys.from_dict({}).api_keys == []


@pytest.mark.parametrize(
    "payload",
    [None, [], {"status": "START", "activated_groups": [{"index": 1}]}],
    ids=["null", "list", "object-in-int-list"],
)
def test_generic_models_raise_model_validation_error(payload):
    """Test that the generic parser reports a payload of the wrong shape."""
    with pytest.raises(ModelValidationError, match="Invalid SystemStatus payload"):
        SystemStatus.from_dict(payload)


def test_model_validation_error_does_not_quote_the_payload():
    """Keep payload values out of the parser error and its traceback."""
    payload = {"status": "OFF", "activated_groups": [{"private-value": 1}]}
    with pytest.raises(ModelValidationError) as caught:
        SystemStatus.from_dict(payload)
    assert "private-value" not in "".join(traceback.format_exception(caught.value))


###################
# Response shapes #
###################


def test_shape_keeps_the_structure_and_technical_values_only():
    """Test that text a user may have typed is replaced, and technical values kept."""
    payload = {
        "name": "Home",
        "serial": "SAMPLEBOXSERIAL",
        "IpAddress": "192.168.1.10",
        "index": 3,
        "inhibited": False,
        "label": None,
        "mode": "TIMER",
        "status": "OFF",
        "DeviceType": "PLUG_IP~DIAGRAL",
        "vendor": "diagral",
        "FirmwareVersion": "2.1.0",
        "firmwares": {"BOX": "1.6.0", "PLUGKNX": "1.4.2"},
        "IsAlarmFilePresent": "False",
        "rudes": [{"canal": "relais_1", "mode": "PULSE"}, {"canal": "garage door"}],
        "type": "x" * 40,
        "activated_groups": [1, 2],
        "ratio": 0.5,
    }
    assert shape(payload) == {
        "name": "<str:4>",
        "serial": "<str:15>",
        "IpAddress": "<str:12>",
        "index": 3,
        "inhibited": False,
        "label": None,
        "mode": "TIMER",
        "status": "OFF",
        "DeviceType": "PLUG_IP~DIAGRAL",
        "vendor": "diagral",
        "FirmwareVersion": "2.1.0",
        "firmwares": {"BOX": "1.6.0", "PLUGKNX": "1.4.2"},
        "IsAlarmFilePresent": "False",
        "rudes": [{"canal": "relais_1", "mode": "PULSE"}, {"canal": "<str:11>"}],
        "type": "<str:40>",
        "activated_groups": [1, 2],
        "ratio": 0.5,
    }


def test_shape_hides_any_value_under_a_sensitive_key():
    """Test that a serial or a phone number sent as a number is hidden too."""
    payload = {
        "serial": 234,
        "transmitter_id": 12345678,
        "FirstVocalContact": "0612345678",
        "phoneNumber": 612345678,
        "contact_id": True,
        "serial_id": 1.5,
        "username": None,
        "api_keys": [7, "key"],
        "boxSerial": {"value": 99},
    }
    assert shape(payload) == {
        "serial": "<int>",
        "transmitter_id": "<int>",
        "FirstVocalContact": "<str:10>",
        "phoneNumber": "<int>",
        "contact_id": "<bool>",
        "serial_id": "<float>",
        "username": None,
        "api_keys": ["<int>", "<str:3>"],
        "boxSerial": {"value": "<int>"},
    }


def test_shape_hides_integers_longer_than_six_digits():
    """Test that identifiers and timestamps are hidden, counters and indexes kept."""
    payload = {"index": 3, "count": 999999, "created": 1700000000, "id": -12345678}
    assert shape(payload) == {
        "index": 3,
        "count": 999999,
        "created": "<int:10>",
        "id": "<int:8>",
    }


def test_shape_shows_the_product_reference():
    """Test that refCode, a catalogue reference such as 900B, stays readable."""
    assert shape({"refCode": "900B", "label": "900B"}) == {
        "refCode": "900B",
        "label": "<str:4>",
    }


def test_shape_numbers_the_keys_that_may_be_identifiers():
    """Test that a dict indexed by serials keeps one entry per key, none readable."""
    payload = {"18139037029D91": {"mode": "ON"}, "ABCDEF12AB34CD": {"mode": "OFF"}}
    assert shape(payload) == {"<key:1>": {"mode": "ON"}, "<key:2>": {"mode": "OFF"}}


@pytest.mark.parametrize(
    ("value", "expected"),
    [("private", "<str:7>"), ([], []), (None, None), (b"x", "<bytes>")],
    ids=["text", "list", "none", "other"],
)
def test_shape_of_a_bare_value(value, expected):
    """Test that a payload which is not an object is described too."""
    assert shape(value) == expected


_READS = {
    "get_configuration": lambda: load_sample("configuration_sample.json"),
    "get_system_details": lambda: load_sample("system_details_sample.json"),
    "get_system_status": lambda: {"status": "OFF", "activated_groups": [1]},
    "get_anomalies": lambda: {"created_at": "2025-02-16T10:15:12", "sensors": []},
    "get_automatism_rudes": lambda: {"rudes": []},
    "get_connection_state": lambda: {"connected": True},
    "get_webhook": lambda: {
        "transmitter_id": SERIAL_ID,
        "webhook_url": WEBHOOK_URL,
        "subscriptions": {"anomaly": True, "alert": True, "state": True},
    },
}


@pytest.mark.parametrize("method", list(_READS))
async def test_reads_keep_the_shape_of_their_response(method: str) -> None:
    """Test that each read keeps the shape of the last response it received."""
    diagral = _signed_client()
    body = _READS[method]()
    assert diagral.response_shapes() == {}
    with patch.object(diagral, "_request", new=AsyncMock(return_value=(body, 200))):
        await getattr(diagral, method)()

    assert diagral.response_shapes() == {method: shape(body)}


async def test_response_shapes_hold_no_serial_or_name() -> None:
    """Test that the configuration shape shows neither serials nor device labels."""
    diagral = _signed_client()
    body = load_sample("configuration_sample.json")
    with patch.object(diagral, "_request", new=AsyncMock(return_value=(body, 200))):
        await diagral.get_configuration()

    text = str(diagral.response_shapes())
    for private in ("SAMPLEBOXSERIAL", "SENSOR1SERIAL", "SENSOR1", "SIREN1"):
        assert private not in text


async def test_response_shapes_skip_the_no_anomalies_answer() -> None:
    """Test that the 404 meaning "no anomalies" leaves no shape behind."""
    diagral = _signed_client()
    error = DiagralAPIError("No anomalies found", status_code=404)
    with patch.object(diagral, "_request", new=AsyncMock(side_effect=error)):
        assert await diagral.get_anomalies() == {}

    assert diagral.response_shapes() == {}


async def test_response_shapes_returns_a_copy() -> None:
    """Test that changing the returned shapes leaves the client's untouched."""
    diagral = _signed_client()
    body = {"status": "OFF", "activated_groups": []}
    with patch.object(diagral, "_request", new=AsyncMock(return_value=(body, 200))):
        await diagral.get_system_status()

    diagral.response_shapes()["get_system_status"]["status"] = "changed"
    assert diagral.response_shapes()["get_system_status"]["status"] == "OFF"


#########################
# Generic model parsing #
#########################


@pytest.fixture
def unreported_fields(monkeypatch: pytest.MonkeyPatch) -> None:
    """Forget which fields were already reported, so each test sees its warning."""
    monkeypatch.setattr(models, "_REPORTED_FIELDS", set())
    monkeypatch.setattr(models, "_UNEXPECTED_DATA", {})


VERIFICATION_CALL = {
    "event": "webhook.verification",
    "transmitter_id": "FACADE00C0FFEE",
}


def test_verification_event_constant_matches_diagral() -> None:
    """Test that the constant names the event Diagral sends to check a webhook URL."""
    assert WEBHOOK_VERIFICATION_EVENT == "webhook.verification"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (VERIFICATION_CALL, True),
        ({"event": "webhook.verification"}, True),
        ({"event": "other"}, False),
        ({"transmitter_id": "FACADE00C0FFEE", "alarm_code": "1130"}, False),
        ({"event": ["webhook.verification"]}, False),
        (None, False),
        ([VERIFICATION_CALL], False),
        ("webhook.verification", False),
    ],
    ids=[
        "verification",
        "without-transmitter",
        "other-event",
        "notification",
        "event-not-text",
        "none",
        "list",
        "text",
    ],
)
def test_is_verification_recognises_only_the_test_call(
    unreported_fields: None, payload: Any, expected: bool
) -> None:
    """Test that the test call is recognised, anything else is not, and nothing is recorded."""
    assert WebHookNotification.is_verification(payload) is expected
    assert models.unexpected_data() == []


def test_from_dict_refuses_the_verification_call_without_recording_it(
    unreported_fields: None,
) -> None:
    """Test that parsing the test call fails clearly and leaves the diagnostics alone."""
    with pytest.raises(ModelValidationError, match="verification call") as caught:
        WebHookNotification.from_dict(VERIFICATION_CALL)
    assert "FACADE00C0FFEE" not in str(caught.value)
    assert models.unexpected_data() == []


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("partialGroup1", "partialGroup1"),
        ("IsMJPEGArchiveVideoSupported", "IsMJPEGArchiveVideoSupported"),
        ("RELAIS_1_CENTRALE", "RELAIS_1_CENTRALE"),
        ("18139037029D91", "<key>"),
        ("ABCDEF12AB34CD", "<key>"),
        ("123e4567-e89b-12d3", "<key>"),
        ("a b", "<key>"),
        ("", "<key>"),
        ("x" * 65, "<key>"),
    ],
)
def test_schema_key_masks_what_may_be_an_identifier(key, expected):
    """Test that field names are kept and serial-like or UUID-like keys are masked."""
    assert schema_key(key) == expected


@pytest.mark.usefixtures("unreported_fields")
def test_unexpected_data_lists_undeclared_keys_by_name_only(caplog):
    """Test that a key the model does not declare is recorded once, without a warning."""
    payload = {"name": "Day", "index": 1, "newField": "private-value"}
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        Group.from_dict(payload)
        Group.from_dict(payload)
    assert models.unexpected_data() == [
        {"model": "Group", "field": "newField", "problem": "is not declared"}
    ]
    assert "private-value" not in str(models.unexpected_data())
    assert not caplog.records


@pytest.mark.usefixtures("unreported_fields")
def test_unexpected_data_masks_keys_that_look_like_identifiers():
    """Test that a key holding digits or punctuation is not recorded as is."""
    FirmwareModel.from_dict({"BOX": "1.0", "18139037029D91": "2.0", "a-b": "3.0"})
    assert models.unexpected_data() == [
        {"model": "FirmwareModel", "field": "<key>", "problem": "is not declared"}
    ]


@pytest.mark.usefixtures("unreported_fields")
def test_unexpected_data_lists_missing_and_unparsable_fields_without_values():
    """Test that the warned problems are recorded, never with a free value."""
    SystemStatus.from_dict({"activated_groups": []})
    CentralInformation.from_dict({"hasPlug": "private-flag"})
    assert models.unexpected_data() == [
        {"model": "SystemStatus", "field": "status", "problem": "is missing"},
        {
            "model": "CentralInformation",
            "field": "has_plug",
            "problem": "is not a boolean",
        },
    ]
    assert "private-flag" not in str(models.unexpected_data())


@pytest.mark.usefixtures("unreported_fields")
def test_unexpected_data_keeps_the_value_of_a_documented_mode():
    """Test that an unknown mode, from a closed list, is recorded with its value."""
    Rude(name="Gate", canal="RELAIS_1", mode="OFF")
    Rude(name="Door", canal="RELAIS_2", mode="OFF")
    Rude(name="Light", canal="LUMIERE_1", mode="X" * 40)
    assert models.unexpected_data() == [
        {
            "model": "Rude",
            "field": "mode",
            "problem": "is not a documented mode",
            "value": "OFF",
        },
        {
            "model": "Rude",
            "field": "mode",
            "problem": "is not a documented mode",
            "value": "<str>",
        },
    ]


@pytest.mark.usefixtures("unreported_fields")
def test_unexpected_data_covers_the_models_with_their_own_parser():
    """Test that Anomalies, ApiKeys and webhook notifications record undeclared keys."""
    Anomalies.from_dict(
        {
            "created_at": "2025-02-16T10:15:12",
            "badges2": [],
            "sensors": [{"index": 1, "zone": "private-zone", "anomaly_names": []}],
        }
    )
    ApiKeys.from_dict({"api_keys": [], "count": 0})
    WebHookNotification.from_dict(
        {
            "transmitter_id": "12345",
            "alarm_code": "1130",
            "date_time": "2023-10-01T12:00:00Z",
            "area": "private-area",
            "detail": {"device_type": "SENSOR", "device_room": "private-room"},
            "user": {"username": "private-user", "email": "private@example.com"},
        }
    )
    assert {(e["model"], e["field"]) for e in models.unexpected_data()} == {
        ("Anomalies", "badges2"),
        ("AnomalyDetail", "zone"),
        ("ApiKeys", "count"),
        ("WebHookNotification", "area"),
        ("WebHookNotificationDetail", "device_room"),
        ("WebHookNotificationUser", "email"),
    }
    assert "private" not in str(models.unexpected_data())


@pytest.mark.usefixtures("unreported_fields")
def test_unexpected_data_is_bounded():
    """Test that a payload full of new keys, as a forged webhook could send, is capped."""
    Group.from_dict(
        {f"key_{letter}{other}": 1 for letter in "abcdefghij" for other in "abcdefghij"}
        | {"name": "Day"}
    )
    Group.from_dict({"zz_last": 1})
    entries = models.unexpected_data()
    assert len(entries) == MAX_UNEXPECTED_DATA
    assert {
        "model": "Group",
        "field": "zz_last",
        "problem": "is not declared",
    } not in entries


@pytest.mark.usefixtures("unreported_fields")
def test_unexpected_data_returns_a_copy():
    """Test that changing the returned list leaves the registry untouched."""
    Group.from_dict({"newField": 1})
    models.unexpected_data().clear()
    models.unexpected_data()[0]["field"] = "changed"
    assert models.unexpected_data()[0]["field"] == "newField"


def test_to_dict_uses_aliases_and_nested_models():
    """Test that `to_dict()` converts names, aliases and nested models."""
    assert LoginResponse(access_token="token").to_dict() == {"accessToken": "token"}
    configuration = AlarmConfiguration(
        groups=[Group(name="Day", index=1, input_delay=30)]
    )
    assert configuration.to_dict() == {
        "groups": [{"name": "Day", "index": 1, "inputDelay": 30}]
    }


def test_from_dict_matches_aliases_case_insensitively():
    """Test that keys match a field's alias or name whatever their case."""
    group = Group.from_dict({"NAME": "Night", "Index": 2, "INPUTDELAY": 15})
    assert group == Group(name="Night", index=2, input_delay=15)


def test_iso_strings_become_datetimes():
    """Test that a field annotated as datetime is parsed from its ISO string."""
    configuration = AlarmConfiguration.from_dict(
        {"readingDate": "2024-01-01T10:00:00Z"}
    )
    assert configuration.reading_date == datetime(2024, 1, 1, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    ("value", "expected"),
    [("True", True), ("False", False), ("true", True), (True, True), (False, False)],
    ids=["true-string", "false-string", "lowercase", "true", "false"],
)
def test_boolean_strings_become_booleans(value, expected):
    """Test that a field annotated as bool reads Diagral's "True" / "False" strings."""
    information = CentralInformation.from_dict({"hasPlug": value})
    assert information.has_plug is expected


@pytest.mark.usefixtures("unreported_fields")
def test_unparsable_boolean_is_reported_once_and_read_as_none(caplog):
    """Test that a string that is not a boolean warns once instead of failing the parse."""
    payload = {"hasPlug": "private-flag"}
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        first = CentralInformation.from_dict(payload)
        CentralInformation.from_dict(payload)
    assert first.has_plug is None
    warnings = [r for r in caplog.records if "has_plug" in r.getMessage()]
    assert len(warnings) == 1
    assert "is not a boolean" in warnings[0].getMessage()
    assert "private-flag" not in caplog.text


@pytest.mark.usefixtures("unreported_fields")
def test_unknown_rude_mode_is_reported_once_and_kept(caplog):
    """Test that a mode the specification does not list warns once and stays readable."""
    payload = {"rudes": [{"name": "Gate", "canal": "1", "mode": "OFF"}]}
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        first = Rudes.from_dict(payload)
        Rudes.from_dict(payload)
    assert first.rudes[0].mode == "OFF"
    warnings = [r for r in caplog.records if "mode" in r.getMessage()]
    assert len(warnings) == 1
    assert "Rude" in warnings[0].getMessage()


@pytest.mark.parametrize("mode", ["ON", "PULSE", "SWITCH", "TIMER"])
@pytest.mark.usefixtures("unreported_fields")
def test_documented_rude_modes_are_not_reported(caplog, mode):
    """Test that the four modes of the specification parse without a warning."""
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        rude = Rude(name="Gate", canal="1", mode=mode)
    assert rude.mode == mode
    assert not caplog.records


@pytest.mark.usefixtures("unreported_fields")
def test_unparsable_date_is_reported_once_and_read_as_none(caplog):
    """Test that an unknown date format warns once instead of failing the parse."""
    payload = {"readingDate": "private-date"}
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        first = AlarmConfiguration.from_dict(payload)
        AlarmConfiguration.from_dict(payload)
    assert first.reading_date is None
    warnings = [r for r in caplog.records if "reading_date" in r.getMessage()]
    assert len(warnings) == 1
    assert "is not an ISO date" in warnings[0].getMessage()
    assert "private-date" not in caplog.text


@pytest.mark.usefixtures("unreported_fields")
@pytest.mark.parametrize(
    "payload",
    [{"activated_groups": [1]}, {"status": None, "activated_groups": [1]}],
    ids=["missing", "null"],
)
def test_missing_required_field_is_reported_once(caplog, payload):
    """Test that a required field without a value warns once and still parses."""
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        first = SystemStatus.from_dict(payload)
        SystemStatus.from_dict(payload)
    assert first == SystemStatus(status=None, activated_groups=[1])
    warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
    assert len(warnings) == 1
    message = warnings[0].getMessage()
    assert "SystemStatus" in message
    assert "status field is missing" in message
    assert "github.com/mguyard/pydiagral/issues" in message


@pytest.mark.usefixtures("unreported_fields")
def test_optional_fields_are_not_reported(caplog):
    """Test that absent optional or defaulted fields stay silent."""
    with caplog.at_level(logging.WARNING, logger="pydiagral.models"):
        AlarmConfiguration.from_dict({})
        Group.from_dict({})
    assert not caplog.records


def test_parsing_logs_one_redacted_debug_line(caplog):
    """Test that a parse logs the payload once, redacted, not once per field."""
    configuration = load_sample("configuration_sample.json")
    with caplog.at_level(logging.DEBUG, logger="pydiagral.models"):
        AlarmConfiguration.from_dict(configuration)
    assert len(caplog.records) == 1
    assert caplog.records[0].getMessage().startswith("Parsing AlarmConfiguration")
