"""Constants for the Diagral API integration."""

BASE_URL = "https://appv3.tt-monitor.com/emerald"
API_VERSION = "v1"

# A serial ID as Diagral accepts it on every route; it keys systems upper-cased.
SERIAL_ID_PATTERN = r"[0-9A-Fa-f]{14}"

# A webhook URL pydiagral sends to Diagral: https only, the scheme in any case.
WEBHOOK_URL_PATTERN = r"(?i)https://"

# The `event` of the call Diagral sends to a webhook URL before saving a
# subscription; the endpoint must answer it with any 2xx status within 3 seconds.
WEBHOOK_VERIFICATION_EVENT = "webhook.verification"

# Brands sharing the Emerald cloud, as the login endpoint names them.
VENDORS = ("DIAGRAL", "DAITEM", "EDAITEM", "LOGISTYALMA", "DISTRIBUTION")
DEFAULT_VENDOR = "DIAGRAL"

# From the OpenAPI specification: the mode an automatism is configured with, the
# actions it accepts (they add OFF; how the two relate is not documented), and the
# canals that address it.
AUTOMATISM_MODES = ("ON", "PULSE", "SWITCH", "TIMER")
AUTOMATISM_ACTIONS = ("PULSE", "OFF", "ON", "SWITCH", "TIMER")
AUTOMATISM_CANALS = (
    "LUMIERE_1",
    "RELAIS_1",
    "RELAIS_2",
    "RELAIS_3",
    "RELAIS_4",
    "RELAIS_1_CENTRALE",
    "RELAIS_2_CENTRALE",
)

# Patterns of the error details an exception message may repeat, matched as
# regular expressions: only the matched text is kept. A detail may also carry the
# serial or echo what the request sent, so anything else stays out of messages.
KEPT_ERROR_DETAILS = (
    r"No anomalies found",
    r"Subscription already exists",
    r"No subscription found for",
    r"serial_id must be 14 hexadecimal characters\.",
    # Why Diagral refused a signed request (401).
    r"Invalid PIN code",
    r"Invalid API key for this system",
    r"Timestamp is too old or invalid",
    # Why Diagral refused a webhook URL, after calling it to check it.
    r"Webhook endpoint answered \d{3}",
    r"Webhook endpoint did not answer within \d+ s",
    r"Webhook endpoint could not be reached",
    r"Webhook host could not be resolved",
    r"Webhook URL must point to a public address",
    r"Webhook URL must use https",
    # Why Diagral could not reach the alarm box (5xx): offline, or not answering yet.
    r"could not establish connection to system",
    r"SOAP service temporarily unavailable\.",
)

# Longest unknown error text a debug line shows, and its longest unmasked word: a
# longer one is more likely an identifier than a word.
MAX_LOGGED_ERROR_LENGTH = 200
MAX_LOGGED_WORD_LENGTH = 20

# The 401 detail that singles out a wrong PIN code among refused credentials.
PIN_REJECTED_DETAIL = "Invalid PIN code"

# HTTP statuses of a busy system: 423 when Diagral cannot open a session with it,
# 429 while another command or a configuration refresh runs on it.
SYSTEM_BUSY_STATUSES = frozenset({423, 429})

# Seconds allowed for a whole request (connection, sending, response).
DEFAULT_REQUEST_TIMEOUT = 30

# Seconds: the HTTP Date header carries whole seconds.
DATE_HEADER_RESOLUTION = 1
# Longest round trip, in seconds, whose Date header measures the clock offset: the
# header may be set anywhere in the round trip, so it bounds the error to half of it.
MAX_CLOCK_ROUND_TRIP = 2

# Where the models ask users to report a payload they do not fit.
ISSUES_URL = "https://github.com/mguyard/pydiagral/issues"

# Entries `models.unexpected_data()` keeps: webhooks are external input, and a
# forged one must not grow the registry without bound.
MAX_UNEXPECTED_DATA = 100
# Longest value from a documented list that the registry copies as is.
MAX_LISTED_VALUE_LENGTH = 32
# Keys whose text values `utils.shape()` shows: states, device types and
# versions, never text a user typed. Compared lowercase.
SHAPE_VISIBLE_KEYS = frozenset(
    {
        "box",
        "boxradio",
        "central",
        "centralradio",
        "devicetype",
        "firmwareversion",
        "ipodaversion",
        "mode",
        "plug",
        "plugknx",
        "refcode",
        "status",
        "type",
        "vendor",
    }
)
# Besides SENSITIVE_KEYS, key fragments whose values `utils.shape()` hides whatever
# their type: the raw JSON may send a serial or a phone number as a number.
SHAPE_HIDDEN_KEY_PARTS = ("serial", "phone", "vocal", "contact")
# Longest integer `utils.shape()` shows: indexes, groups, delays and counters fit,
# identifiers, timestamps and phone numbers do not.
MAX_SHAPE_INT_DIGITS = 6

# Header and field names whose values are replaced by REDACTED in debug logs.
# Compared lowercase.
SENSITIVE_KEYS = frozenset(
    {
        "access_token",
        "api_key",
        "api_keys",
        "authorization",
        "password",
        "pincode",
        "secret_key",
        "serial",
        "serial_id",
        "transmitter_id",
        "username",
        "x-apikey",
        "x-hmac",
        "x-pin-code",
    }
)
# URL fields whose path is a secret (a webhook id lets anyone post forged
# events): the scheme and host are kept, the path is replaced by REDACTED.
SENSITIVE_URL_PATH_KEYS = frozenset({"webhook_url"})
REDACTED = "**REDACTED**"
