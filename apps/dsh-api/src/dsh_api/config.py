from functools import lru_cache

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """运行期配置，全部来自环境变量或工程根目录 .env。"""

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env", "../../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = "DSH-RH / DSH"
    environment: str = "local"
    api_host: str = "0.0.0.0"
    api_port: int = 8001

    dsh_database_url: str = "postgresql+psycopg://dsh:dsh_local_dev@localhost:5432/dsh"
    dsh_app_database_url: str = "postgresql+psycopg://dsh_app:dsh_app_dev@localhost:5432/dsh"
    dsh_db_echo: bool = False
    dsh_db_schema: str = "dsh"

    dsh_jwt_secret: str = "dsh_local_dev_change_me"
    dsh_bootstrap_secret: str = "dsh_local_bootstrap"
    dsh_access_token_ttl_seconds: int = 3600
    dsh_refresh_token_ttl_seconds: int = 2592000
    # 时间流/每日笔记的“自然日”按该时区切分
    dsh_timezone: str = "Asia/Shanghai"

    dsh_embedding_base_url: str = "http://localhost:8000/v1"
    dsh_embedding_model: str = "BAAI/bge-m3"
    dsh_embedding_api_key: str = ""
    dsh_embedding_dim: int = 1024
    dsh_embedding_timeout_seconds: float = 60.0
    # 写入时自动建立文本投影并尽力补向量；vLLM 不可用/超时不影响记忆保存
    dsh_auto_project_on_write: bool = True
    dsh_embedding_auto_timeout_seconds: float = 5.0
    # 到期归档后台巡检间隔（秒）；<=0 关闭
    dsh_lifecycle_interval_seconds: int = 300
    dsh_chat_base_url: str = "http://localhost:8000/v1"
    dsh_chat_model: str = "Qwen/Qwen3-8B"
    dsh_chat_api_key: str = ""
    dsh_chat_timeout_seconds: float = 90.0

    s3_endpoint: str = "http://localhost:9000"
    s3_region: str = "us-east-1"
    s3_access_key: str = "dsh_minio"
    s3_secret_key: str = "dsh_minio_dev"
    s3_bucket_dsh_multimodal: str = "dsh-multimodal"
    s3_use_path_style: bool = True
    dsh_asset_dir: str = "./data/assets"
    dsh_max_upload_bytes: int = 26214400

    redis_url: str = "redis://localhost:6379/0"
    celery_dsh_broker_url: str = "amqp://dsh:dsh_local_dev@localhost:5672//"
    celery_dsh_result_backend: str = "redis://localhost:6379/1"

    otel_exporter_otlp_endpoint: str = "http://localhost:4317"
    otel_service_name: str = "dsh-api"
    otel_sdk_disabled: bool = True

    # Webhook 出站安全：默认禁止访问本机/内网/元数据地址；仅本地可信联调时打开
    dsh_webhook_allow_private: bool = False

    @model_validator(mode="after")
    def _reject_local_defaults_outside_local(self) -> "Settings":
        if self.environment in ("local", "test", "ci"):
            return self
        weak = {
            "DSH_JWT_SECRET": self.dsh_jwt_secret == "dsh_local_dev_change_me",
            "DSH_BOOTSTRAP_SECRET": self.dsh_bootstrap_secret == "dsh_local_bootstrap",
        }
        exposed = [name for name, is_default in weak.items() if is_default]
        if exposed:
            raise ValueError(f"非本地环境禁止使用默认密钥：{', '.join(exposed)}")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
