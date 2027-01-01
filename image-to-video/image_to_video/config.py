"""Every setting of the project. Secrets and addresses come from .env."""

import os
from typing import Literal, cast, get_args

from dotenv import load_dotenv

load_dotenv()

BackendName = Literal["comfyui", "api"]


def _read_backend() -> BackendName:
    name = (os.getenv("BACKEND") or "comfyui").strip().lower()
    if name not in get_args(BackendName):
        options = " or ".join(get_args(BackendName))
        raise ValueError(f"BACKEND in .env must be {options}, not {name!r}")
    return cast(BackendName, name)


# What writes the text and creates the images and the video.
# comfyui: everything on your own computer, free, but silent
# api: paid third-party services, Fireworks for the text and BFL for the rest
BACKEND: BackendName = _read_backend()

# Length of the video when --seconds is not given
DEFAULT_SECONDS: int = 5

FIREWORKS_API_KEY: str | None = os.getenv("FIREWORKS_API_KEY")
LLM_DEBUG: bool = os.getenv("LLM_DEBUG") == "True"

# ComfyUI
COMFYUI_URL: str = (os.getenv("COMFYUI_URL") or "http://127.0.0.1:8188").rstrip("/")
# Only needed to delete files from ComfyUI after using them: videos are in its output
# folder, images and start images in its temp folder
COMFYUI_OUTPUT_DIR: str | None = os.getenv("COMFYUI_OUTPUT_DIR")
COMFYUI_TEMP_DIR: str | None = os.getenv("COMFYUI_TEMP_DIR")

# BFL. The resolution, the mode and the length affect the cost of a video.
BFL_API_KEY: str | None = os.getenv("BFL_API_KEY")
BFL_VIDEO_RESOLUTION: Literal["hd", "fhd", "qhd", "uhd"] = "hd"
BFL_VIDEO_MODE: Literal["quality", "fast"] = "quality"


def missing_api_keys() -> list[str]:
    """Return the keys that the chosen backend needs but .env doesn't have."""
    if BACKEND != "api":
        return []
    keys = {"FIREWORKS_API_KEY": FIREWORKS_API_KEY, "BFL_API_KEY": BFL_API_KEY}
    return [name for name, value in keys.items() if not value]
