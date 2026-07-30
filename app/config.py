"""Application configuration, loaded from environment / .env file."""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

 
    app_name: str = "DocAssist"
    debug: bool = False

   
    database_url: str = (
        "postgresql+asyncpg://docassist:docassist_dev@localhost:5432/docassist"
    )

    # cloudflare r2
    r2_account_id: str = ""            
    r2_access_key_id: str = ""
    r2_secret_access_key: str = ""
    r2_bucket: str = "docassist-documents"
    r2_secure: bool = True           
    r2_region: str = "auto"  

    # Auth
    jwt_secret: str = "change-me-in-production"
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 60 * 24

    # Embeddings
    openai_api_key: str = ""
    embedding_model: str = "text-embedding-3-small"

    # LLM
    llm_model: str = "gpt-4o-mini"

    similarity_threshold: float = 0.3

    max_context_tokens: int = 3000

    redis_url: str = "redis://localhost:6379/0"


@lru_cache
def get_settings() -> Settings:
    return Settings()