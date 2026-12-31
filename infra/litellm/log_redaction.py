"""Masks the configured provider keys in every LiteLLM log line.

LiteLLM redacts secrets by known key formats and misses newer ones. Gemini keys
travel in the request URL, so a provider error writes such a key to the container
log. This filter masks the configured values themselves, whatever their format.

Loaded through ``litellm_settings.callbacks`` in ``config.yaml``; importing the
module installs the filter.
"""

import logging
import os

from litellm.integrations.custom_logger import CustomLogger

_LOGGERS = ("LiteLLM", "LiteLLM Proxy", "LiteLLM Router")
_SECRET_SUFFIXES = ("_API_KEY", "_MASTER_KEY")


class KeyRedactionFilter(logging.Filter):
    _formatter = logging.Formatter()

    def __init__(self, secrets: list[str]) -> None:
        super().__init__()
        self._secrets = secrets

    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = self._mask(record.getMessage())
        record.args = None
        if record.exc_info:
            record.exc_text = self._mask(
                record.exc_text or self._formatter.formatException(record.exc_info)
            )
        return True

    def _mask(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "REDACTED")
        return text


def _install() -> None:
    secrets = [
        value
        for name, value in os.environ.items()
        if name.endswith(_SECRET_SUFFIXES) and value
    ]
    redaction = KeyRedactionFilter(secrets)
    handlers = {h for name in _LOGGERS for h in logging.getLogger(name).handlers}
    if not handlers:
        raise RuntimeError("no LiteLLM log handler found, keys would be logged unmasked")
    for handler in handlers:
        handler.addFilter(redaction)


_install()
callback = CustomLogger()
