from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    claimwise_model_id: str = "ClaimWise-SLM"
    claimwise_model_version: str = ""
    claimwise_model_endpoint: str = ""
    claimwise_model_api_key: str = ""
    claimwise_model_timeout: float = 30
    claimwise_model_enabled: bool = False
    claimwise_model_test_mode: bool = False
    app_env: str = "development"
    cors_allowed_origins: str = "http://localhost:5173"
    tesseract_cmd: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]


settings = Settings()
