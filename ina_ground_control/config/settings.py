"""
settings.py - Configuration settings for the Ground Control API application.

This module provides environment loading functionalities using `dotenv` and
manages structured application settings using Pydantic's `BaseSettings`.
It includes definitions for the database connection, application metadata,
and Azure OpenAI deployment details.
"""

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Manages configuration settings for the Ground Control API application.
    """

    # Base settings
    application: str = "Ground Control API"
    version: str = "1.0.0"
    description: str = (
        "Ground Control API designed for secure communication between clients and a backend system."
    )
    # Server
    server_host: str = "0.0.0.0"
    server_port: int = 8000
    ssl_cert_file: str = ""
    api_docs_path: str = "/docs"

    # Logs
    log_level: str = "info"
    debug: bool = False

    # Deployment environment (local, test, staging, production)
    environment: str = "unknown"

    # Observability (OpenTelemetry / Prometheus)
    # The OTLP endpoint comes from the standard OTEL_EXPORTER_OTLP_TRACES_ENDPOINT
    # / OTEL_EXPORTER_OTLP_ENDPOINT variables (fallback http://localhost:4318).
    otel_traces_enabled: bool = False
    otel_service_name: str = "ground-control-backend"
    # `project` label of the fastapi_http_* metrics (Grafana dashboard 25040)
    otel_project: str = "ground-control"
    # Ratio of the root traces kept (ParentBased(TraceIdRatioBased)). Each sampled
    # request also computes the completeness span attributes (extra DB queries):
    # 10 % by default, 1.0 in .env.local.example for the local stack.
    otel_traces_sampler_ratio: float = Field(default=0.1, ge=0.0, le=1.0)
    # Direct Loki push of the events / request logs, for the local stack only
    # (no log collector there; Fluent Bit reads stdout in deployed environments).
    # e.g. http://localhost:3100/loki/api/v1/push — left empty in a cluster.
    loki_url: str = ""
    loki_disabled: bool = False

    # Database settings
    db_server: str = "postgresql+psycopg2"
    db_hostname: str = "localhost"
    db_database: str = "ground_control_db"
    db_username: str = "postgres"
    db_password: str = ""
    db_port: int = 5432

    # Plugin secret encryption (Fernet key — generate with:
    # python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())")
    secret_encryption_key: str = ""

    # SSO settings
    sso_url: str = "http://localhost:9080"
    sso_realm: str = "ground_control"
    sso_client_id: str = "internal"
    sso_client_secret: str = "internal"
    sso_audience: str = "ground-control-backend"
    sso_verify_aud: bool = False

    # CORS settings
    cors_allow_credentials: bool = True
    cors_allow_methods: list[str] = ["*"]
    cors_allow_headers: list[str] = ["*"]
    cors_expose_headers: list[str] = [
        "Authorization",
        "Link",
        "X-Total-Count",
        "Highlighted",
        "Content-Disposition",
    ]  # Field
    cors_allow_origins: list[str] = [
        "http://localhost",
        "http://localhost:3000",
    ]

    # Model configuration
    model_config = SettingsConfigDict(
        env_prefix="gc_",
        extra="ignore",
        env_file=(".env", ".env.local", ".env.prod"),
    )

    def get_db_connection_string(self) -> str:
        """
        Constructs and returns the database connection string.
        """
        return f"{self.db_server}://{self.db_username}:{self.db_password}@{self.db_hostname}:{self.db_port}/{self.db_database}"
