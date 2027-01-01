"""Black Forest Labs: paid, with sound."""

import io
import time

import httpx
from PIL import Image

from image_to_video.backends.base import Backend, GenerationError
from image_to_video.config import (
    BFL_API_KEY,
    BFL_VIDEO_MODE,
    BFL_VIDEO_RESOLUTION,
)
from image_to_video.file import encode_image

IMAGE_URL = "https://api.bfl.ai/v1/flux-2-pro"
VIDEO_URL = "https://api.bfl.ai/v1/flux-3.1-video"
PENDING_STATUSES = {"Pending", "Reasoning", "Generating"}
POLL_INTERVAL_SECONDS = 2
IMAGE_TIMEOUT_SECONDS = 300
VIDEO_TIMEOUT_SECONDS = 1800

IMAGE_SIZE = (1280, 704)
VIDEO_ASPECT_RATIO = "16:9"  # matches IMAGE_SIZE


class BFLError(GenerationError):
    pass


class BFLBackend(Backend):
    max_images = 2
    seconds_range = (5, 20)
    max_clip_seconds = 20
    has_sound = True
    can_edit_images = True

    def generate_image(self, prompt: str, seed: int = 1) -> Image.Image:
        return self._create_image(prompt, seed)

    def edit_image(self, prompt: str, image_path: str) -> Image.Image:
        return self._create_image(prompt, 1, input_image=encode_image(image_path))

    def _create_image(self, prompt: str, seed: int, **inputs: str) -> Image.Image:
        width, height = IMAGE_SIZE
        payload = {
            "prompt": prompt,
            "width": width,
            "height": height,
            "seed": seed,
            "output_format": "jpeg",
            # Use our prompt as written instead of letting the API rewrite it
            "disable_pup": True,
            **inputs,
        }
        content = _run_task(IMAGE_URL, payload, IMAGE_TIMEOUT_SECONDS)
        return Image.open(io.BytesIO(content))

    def generate_video(
        self, prompt: str, image_paths: list[str], seconds: float
    ) -> bytes:
        """One image becomes the exact first frame. Several images are references
        that the prompt can call "image 1", "image 2" and so on.
        """
        images = [f"data:image/jpeg;base64,{encode_image(path)}" for path in image_paths]
        if len(images) == 1:
            inputs = {"start_frame": images[0]}
        else:
            inputs = {"references": [{"type": "image", "base64": i} for i in images]}

        payload = {
            "prompt": prompt,
            "duration": round(seconds),  # the API only takes whole seconds
            "resolution": BFL_VIDEO_RESOLUTION,
            "mode": BFL_VIDEO_MODE,
            "aspect_ratio": VIDEO_ASPECT_RATIO,
            **inputs,
        }
        return _run_task(VIDEO_URL, payload, VIDEO_TIMEOUT_SECONDS)


def _run_task(url: str, payload: dict, timeout_seconds: int) -> bytes:
    """Submit a task, wait for it to finish and return the generated file."""
    if not BFL_API_KEY:
        raise BFLError("BFL_API_KEY is not set")

    headers = {"x-key": BFL_API_KEY}

    try:
        with httpx.Client(timeout=60) as client:
            response = client.post(url, headers=headers, json=payload)
            polling_url = _read_json(response)["polling_url"]

            deadline = time.monotonic() + timeout_seconds
            while True:
                result = _read_json(client.get(polling_url, headers=headers))
                status = result["status"]
                if status == "Ready":
                    break
                if status not in PENDING_STATUSES:
                    details = result.get("details") or {}
                    reasons = details.get("Moderation Reasons")
                    if reasons:
                        raise BFLError(
                            f"rejected by BFL's content filter ({', '.join(reasons)})"
                        )
                    raise BFLError(f"{status} {details or ''}".strip())
                if time.monotonic() > deadline:
                    raise BFLError(f"not ready after {timeout_seconds} seconds")
                time.sleep(POLL_INTERVAL_SECONDS)

            # The result is a signed URL on another host, so don't send the API key
            file_response = client.get(result["result"]["sample"])
            file_response.raise_for_status()
    except httpx.HTTPError as error:
        raise BFLError(f"connection problem ({type(error).__name__})") from error

    return file_response.content


def _read_json(response: httpx.Response) -> dict:
    if response.is_error:
        raise BFLError(f"BFL API error {response.status_code}: {response.text}")
    return response.json()
