"""Project exceptions, all in one place."""


class ConfigError(Exception):
    """Settings or environment are missing or invalid (for example no API key)."""


class DataError(Exception):
    """Market data is missing, too short or invalid."""


class BrokerError(Exception):
    """The broker refused a request or could not be reached."""
