from __future__ import annotations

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

    cognito_user_pool_id: str = "eu-north-1_ke6PRRqAv"
    cognito_client_id: str = "719teq1lf9015behmc0gr06nms"

    model_config = {"env_file": ".env", "extra": "ignore"}


settings = Settings()

if not settings.upload_bucket:
    settings.upload_bucket = settings.s3_bucket
