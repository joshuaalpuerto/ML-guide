"""Fireworks.ai: paid, text only."""

from fireworks import Fireworks, FireworksError

from image_to_video.backends.base import GenerationError, TextBackend
from image_to_video.config import FIREWORKS_API_KEY

CHAT_MODEL = "accounts/fireworks/routers/glm-5p3-flash-ultrafast"


class FireworksBackend(TextBackend):
    def generate_text(self, prompt: str, temperature: float = 1.0) -> str:
        try:
            client = Fireworks(api_key=FIREWORKS_API_KEY)
            response = client.chat.completions.create(
                model=CHAT_MODEL,
                max_tokens=4096,
                top_p=1,
                top_k=40,
                temperature=temperature,
                # Reasoning tokens count towards max_tokens, so keep them low
                reasoning_effort="low",
                messages=[{"role": "user", "content": prompt}],
            )
        except FireworksError as error:
            raise GenerationError(f"Fireworks could not write the text: {error}") from error
        return response.choices[0].message.content or ""
