"""Exceptions raised by llm-core."""


class LLMError(Exception):
    """A call to the LLM provider failed."""


class LLMConfigError(LLMError):
    """The client is missing configuration, such as an API key."""


class UnknownModelError(LLMError):
    """No price is configured for the requested model."""
