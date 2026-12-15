import re
from typing import Literal

from pydantic import ConfigDict, Field, field_validator

from src.i18n import DEFAULT_LOCALE, Locale
from src.models import CustomModel

ChatRole = Literal["system", "user", "assistant"]

MAX_TEXT_PART_CHARS = 400_000
MAX_IMAGE_DATA_URL_CHARS = 8_000_000
MAX_IMAGES_PER_REQUEST = 4

_DATA_URL_PATTERN = re.compile(r"^data:image/(?:png|jpeg|jpg|webp|gif);base64,[A-Za-z0-9+/=]+$")


class ChatTextPart(CustomModel):
    """Plain text portion of a multimodal message."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["text"]
    text: str = Field(min_length=1, max_length=MAX_TEXT_PART_CHARS)


class ChatImageUrl(CustomModel):
    """Inline image reference; only base64 data URLs are accepted."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(min_length=1, max_length=MAX_IMAGE_DATA_URL_CHARS)

    @field_validator("url")
    @classmethod
    def _must_be_image_data_url(cls, value: str) -> str:
        if not _DATA_URL_PATTERN.match(value):
            raise ValueError("image_url must be a base64 data URL of a supported image type")
        return value


class ChatImagePart(CustomModel):
    """Image portion of a multimodal message, sent to vision-capable models."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["image_url"]
    image_url: ChatImageUrl


ChatContentPart = ChatTextPart | ChatImagePart


class ChatMessage(CustomModel):
    """A single chat turn: plain text, or text and image parts."""

    role: ChatRole
    content: str | list[ChatContentPart] = Field(min_length=1)

    @property
    def image_count(self) -> int:
        """Number of image parts in this message."""
        if isinstance(self.content, str):
            return 0
        return sum(1 for part in self.content if isinstance(part, ChatImagePart))

    def to_openai(self) -> dict[str, object]:
        """Serialize to the OpenAI chat-completions message shape."""
        if isinstance(self.content, str):
            return {"role": self.role, "content": self.content}
        return {"role": self.role, "content": [part.model_dump() for part in self.content]}


class ChatStreamRequest(CustomModel):
    """Request payload for a streamed chat completion."""

    messages: list[ChatMessage] = Field(min_length=1, max_length=60)
    temperature: float = Field(default=0.6, ge=0.0, le=2.0)
    locale: Locale = DEFAULT_LOCALE


class ChatStatusResponse(CustomModel):
    """Whether the chat backend has a usable LLM configuration."""

    configured: bool
    model: str
