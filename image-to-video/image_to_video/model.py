import io
import time

import httpx
from fireworks import Fireworks
from PIL import Image

from image_to_video.config import BFL_API_KEY, FIREWORKS_API_KEY
from image_to_video.file import encode_image

CHAT_MODEL = "accounts/fireworks/routers/glm-5p3-flash-ultrafast"

BFL_IMAGE_URL = "https://api.bfl.ai/v1/flux-2-pro"
BFL_VIDEO_URL = "https://api.bfl.ai/v1/flux-3.1-video"
BFL_PENDING_STATUSES = {"Pending", "Reasoning", "Generating"}
BFL_POLL_INTERVAL_SECONDS = 2
BFL_IMAGE_TIMEOUT_SECONDS = 300
BFL_VIDEO_TIMEOUT_SECONDS = 1800

# Video settings. All of these except the aspect ratio affect the cost.
VIDEO_SECONDS = 20  # 5 to 20
VIDEO_RESOLUTION = "hd"  # hd (cheapest), fhd, qhd or uhd
VIDEO_MODE = "quality"  # quality or fast (cheaper)
VIDEO_ASPECT_RATIO = "1:1"  # matches the square images generated below


def completion_llm(messages, **args):
    client = Fireworks(api_key=FIREWORKS_API_KEY)
    response = client.chat.completions.create(
        model=CHAT_MODEL,
        max_tokens=4096,
        top_p=1,
        top_k=40,
        presence_penalty=0,
        frequency_penalty=0,
        temperature=0.5,
        # Reasoning tokens count towards max_tokens, so keep them low
        reasoning_effort="low",
        messages=messages,
        **args,
    )
    return response


def generate_image(prompt, seed=1, input_image=None):
    """Create an image, or edit input_image (a file path) if one is given."""
    payload = {
        "prompt": prompt,
        "width": 1024,
        "height": 1024,
        "seed": seed,
        "output_format": "jpeg",
        # Use our prompt as written instead of letting the API rewrite it
        "disable_pup": True,
    }
    if input_image:
        payload["input_image"] = encode_image(input_image)
    content = _run_bfl_task(BFL_IMAGE_URL, payload, BFL_IMAGE_TIMEOUT_SECONDS)
    return Image.open(io.BytesIO(content))


def generate_video(prompt, image_paths, duration=VIDEO_SECONDS):
    """Return an MP4 with sound.

    One image becomes the exact first frame. Several images are references that
    the prompt can call "image 1", "image 2" and so on.
    """
    images = [f"data:image/jpeg;base64,{encode_image(path)}" for path in image_paths]
    if len(images) == 1:
        inputs = {"start_frame": images[0]}
    else:
        inputs = {"references": [{"type": "image", "base64": i} for i in images]}

    payload = {
        "prompt": prompt,
        "duration": duration,
        "resolution": VIDEO_RESOLUTION,
        "mode": VIDEO_MODE,
        "aspect_ratio": VIDEO_ASPECT_RATIO,
        **inputs,
    }
    return _run_bfl_task(BFL_VIDEO_URL, payload, BFL_VIDEO_TIMEOUT_SECONDS)


class BFLError(Exception):
    """BFL did not return a file. The message says why, in plain words."""


def _run_bfl_task(url, payload, timeout_seconds):
    """Submit a BFL task, wait for it to finish and return the generated file."""
    if not BFL_API_KEY:
        raise BFLError("BFL_API_KEY is not set")

    headers = {"x-key": BFL_API_KEY}

    try:
        with httpx.Client(timeout=60) as client:
            response = client.post(url, headers=headers, json=payload)
            polling_url = _bfl_json(response)["polling_url"]

            deadline = time.monotonic() + timeout_seconds
            while True:
                result = _bfl_json(client.get(polling_url, headers=headers))
                status = result["status"]
                if status == "Ready":
                    break
                if status not in BFL_PENDING_STATUSES:
                    details = result.get("details") or {}
                    reasons = details.get("Moderation Reasons")
                    if reasons:
                        raise BFLError(
                            f"rejected by BFL's content filter ({', '.join(reasons)})"
                        )
                    raise BFLError(f"{status} {details or ''}".strip())
                if time.monotonic() > deadline:
                    raise BFLError(f"not ready after {timeout_seconds} seconds")
                time.sleep(BFL_POLL_INTERVAL_SECONDS)

            # The result is a signed URL on another host, so don't send the API key
            file_response = client.get(result["result"]["sample"])
            file_response.raise_for_status()
    except httpx.HTTPError as error:
        raise BFLError(f"connection problem ({type(error).__name__})") from error

    return file_response.content


def _bfl_json(response):
    if response.is_error:
        raise BFLError(f"BFL API error {response.status_code}: {response.text}")
    return response.json()
