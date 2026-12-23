from pydantic_settings import BaseSettings
import os

CITY_COORDS: dict[str, tuple[float, float]] = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Pune": (18.5204, 73.8567),
    "Chennai": (13.0827, 80.2707),
}

DEFAULT_CITY_ADDRESSES: dict[str, str] = {
    "Bengaluru": "12 MG Road, Indiranagar, Bengaluru",
    "Mumbai": "402 Linking Road, Bandra West, Mumbai",
    "Delhi": "18 Connaught Place, New Delhi",
    "Hyderabad": "55 Jubilee Hills, Road No. 36, Hyderabad",
    "Pune": "24 FC Road, Shivajinagar, Pune",
    "Chennai": "14 Anna Salai, T. Nagar, Chennai",
}


class Settings(BaseSettings):
    database_url: str = "sqlite+aiosqlite:///./twiggy.db"
    jwt_secret: str = "change-me-in-production-twiggy-2026"
    jwt_algorithm: str = "HS256"
    jwt_expire_hours: int = 72
    high_value_threshold: int = 2000
    confirmation_ttl_seconds: int = 300
    simulator_step_seconds: int = 12
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    mcp_server_url: str = f"http://127.0.0.1:{os.getenv('PORT', '8000')}/mcp"

    class Config:
        env_file = ".env"
        extra = "ignore"


settings = Settings()