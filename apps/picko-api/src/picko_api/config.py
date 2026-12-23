from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env", "../../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "DSH-RH / Picko"
    environment: str = "local"
    api_port: int = 8002

    picko_database_url: str = "postgresql+psycopg://dsh:dsh_local_dev@localhost:5432/picko"
    picko_app_database_url: str = "postgresql+psycopg://dsh_app:dsh_app_dev@localhost:5432/picko"
    picko_db_echo: bool = False

    picko_jwt_secret: str = "picko_local_dev_change_me"
    picko_bootstrap_secret: str = "picko_local_bootstrap"
    picko_access_token_ttl_seconds: int = 3600
    picko_refresh_token_ttl_seconds: int = 2592000
    picko_secret_key: str = "picko_local_encryption_key"

    dsh_api_base_url: str = "http://localhost:8001"
    dsh_api_token: str = ""

    temporal_host: str = "localhost:7233"
    temporal_namespace: str = "default"
    temporal_task_queue: str = "picko-workflow"

    # 工具运行时出站安全：默认禁止访问本机/内网/元数据地址
    picko_tool_allow_private: bool = False

    @model_validator(mode="after")
    def _reject_local_defaults_outside_local(self) -> "Settings":
        if self.environment in ("local", "test", "ci"):
            return self
        weak = {
            "PICKO_JWT_SECRET": self.picko_jwt_secret == "picko_local_dev_change_me",
            "PICKO_BOOTSTRAP_SECRET": self.picko_bootstrap_secret == "picko_local_bootstrap",
            "PICKO_SECRET_KEY": self.picko_secret_key == "picko_local_encryption_key",
        }
        exposed = [name for name, is_default in weak.items() if is_default]
        if exposed:
            raise ValueError(f"非本地环境禁止使用默认密钥：{', '.join(exposed)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
