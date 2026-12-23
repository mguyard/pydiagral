"""Module defining custom exceptions for the Diagral API."""


class DiagralAPIError(Exception):
    """Base exception for Diagral API errors.

    Attributes:
        message (str): The error message.
        status_code (int | None): The HTTP status Diagral answered, if any.
        detail (str | None): The message Diagral gave, when it is a known one, such
            as `Webhook URL must use https`: the matched text alone, without the
            serial or anything the request sent. None for any other answer.

    """

    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        *,
        detail: str | None = None,
    ) -> None:
        """Initialize the DiagralAPIError.

        Args:
            message (str): The error message.
            status_code (int | None): The status code of the error, if any.
            detail (str | None): The known message Diagral gave, if any.

        """
        self.message: str = message
        self.status_code: int | None = status_code
        self.detail: str | None = detail
        super().__init__(self.message)


class ConfigurationError(DiagralAPIError):
    """Raised when configuration is invalid."""


class SessionError(DiagralAPIError):
    """Raised when session is invalid."""


class AuthenticationError(DiagralAPIError):
    """Raised when authentication fails."""


class PinCodeError(AuthenticationError):
    """Raised when Diagral rejects the PIN code.

    Diagral answers a wrong PIN with the same 401 as any other credential, so
    this is inferred: only `try_connection()` raises it, when the API key it
    has just created and validated is refused on the first call sending the PIN.
    """


class ValidationError(DiagralAPIError):
    """Raised when validation fails."""


class ModelValidationError(ValidationError, ValueError):
    """Raised when data does not satisfy a model's constraints.

    Also a ValueError, which is what model validation raised before.
    """


class ServerError(DiagralAPIError):
    """Raised when Diagral cannot serve the request for now.

    A 5xx answer raises it, and a busy system raises its subclass
    `SystemBusyError`: both may succeed when retried later.
    """


class SystemBusyError(ServerError):
    """Raised when the system is busy: retry later.

    Diagral answers 423 when it cannot open a session with the system, during a
    video capture for instance, and 429 while another command, or a configuration
    refresh, runs on the same system. It used to answer 500 in the first case, so
    this is a `ServerError`, which code that retries an outage already catches.
    """


class ClientError(DiagralAPIError):
    """Raised when client returns error."""


class APIKeyCreationError(DiagralAPIError):
    """Raised when API key creation fails."""


class APIValidationError(DiagralAPIError):
    """Raised when API validation fails."""
