from __future__ import annotations

import os

from pydantic_settings import BaseSettings


class Settings(BaseSettings):
    aws_region: str = "eu-north-1"
    s3_bucket: str = ""
    upload_bucket: str = ""
    nova_pro_model: str = "us.amazon.nova-pro-v1:0"
    max_context_tokens: int = 300000
    context_warning_threshold: float = 0.8
    max_history_messages: int = 20
    history_summary_threshold: int = 10
    max_history_tokens: int = 2000
    max_file_size: int = 10 * 1024 * 1024  # 10MB
    allowed_extensions: set[str] = {"pdf", "docx", "txt"}

    conversations_table: str = "decipher-conversations"
    mel_plans_table: str = "decipher-mel-plans"

    cognito_user_pool_id: str = ""
    cognito_client_id: str = ""

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()

if not settings.upload_bucket:
    settings.upload_bucket = settings.s3_bucket

_env = os.environ.get("ENVIRONMENT", "production")
_dev_bypass = os.environ.get("ENABLE_DEV_AUTH_BYPASS", "false").lower() == "true" and _env != "production"
if not settings.cognito_user_pool_id and not _dev_bypass:
    import sys
    print(
        "FATAL: COGNITO_USER_POOL_ID is not set and dev auth bypass is disabled. "
        "Set the env var or enable ENABLE_DEV_AUTH_BYPASS=true (non-production only).",
        file=sys.stderr,
    )
