"""llm-core: a small provider-agnostic LLM client with token and cost tracking."""

from .anthropic_client import AnthropicClient
from .client import LLMClient
from .errors import LLMConfigError, LLMError, UnknownModelError
from .fake import FakeLLM
from .pricing import PriceTable
from .settings import AnthropicSettings
from .structured import strict_json_schema
from .tracking import BudgetExceededError, CostTracker
from .types import LLMResponse, Message, ToolCall, Usage

__all__ = [
    "AnthropicClient",
    "AnthropicSettings",
    "BudgetExceededError",
    "CostTracker",
    "FakeLLM",
    "LLMClient",
    "LLMConfigError",
    "LLMError",
    "LLMResponse",
    "Message",
    "PriceTable",
    "ToolCall",
    "UnknownModelError",
    "Usage",
    "strict_json_schema",
]
