"""Shopify connection settings, read from environment variables or a `.env` file."""

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class ShopifySettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    shopify_shop: str = ""
    shopify_client_id: str = ""
    shopify_client_secret: SecretStr = SecretStr("")
    # Released quarterly, supported for 12 months: https://shopify.dev/docs/api/usage/versioning
    shopify_api_version: str = "2026-10"
    shopify_timeout_s: float = 30.0
    shopify_max_retries: int = Field(default=4, ge=0)
