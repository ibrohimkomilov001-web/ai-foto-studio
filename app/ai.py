from dataclasses import dataclass
from typing import Protocol

@dataclass(frozen=True)
class ImageRequest:
    prompt: str
    source: bytes | None = None

@dataclass(frozen=True)
class ImageResult:
    data: bytes
    mime_type: str

class ImageProvider(Protocol):
    async def generate(self, request: ImageRequest) -> ImageResult: ...

class ProviderUnavailable(RuntimeError):
    pass

class DisabledProvider:
    async def generate(self, request: ImageRequest) -> ImageResult:
        raise ProviderUnavailable("AI provider is not configured")
