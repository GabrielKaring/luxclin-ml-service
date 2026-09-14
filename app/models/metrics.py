from pydantic import BaseModel


class ServiceMetrics(BaseModel):
    service: str
    version: str
    environment: str
    uptime_seconds: float
