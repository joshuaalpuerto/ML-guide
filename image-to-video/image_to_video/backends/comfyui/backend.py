"""ComfyUI: local and free, but silent."""

import io
import json
import random
import uuid
from pathlib import Path

from PIL import Image

from image_to_video.backends.base import Backend, TextBackend
from image_to_video.backends.comfyui.client import (
    run_text_workflow,
    run_workflow,
    uploaded,
)

# Exported from ComfyUI in API format. The IDs below are the keys in those files,
# so update them if you export a different workflow.
WORKFLOWS_DIR = Path(__file__).parent / "workflows"

TEXT_WORKFLOW = "text_generation.json"
TEXT_GENERATE_NODE = "2"
TEXT_OUTPUT_NODE = "3"
TEXT_TIMEOUT_SECONDS = 600  # the first run also loads the model

IMAGE_WORKFLOW = "text_to_image.json"
IMAGE_PROMPT_NODE = "5"
IMAGE_SAMPLER_NODE = "14"
IMAGE_OUTPUT_NODE = "16"
IMAGE_TIMEOUT_SECONDS = 600  # the first run also loads the model

VIDEO_WORKFLOW = "image_to_video.json"
VIDEO_PROMPT_NODE = "6"
VIDEO_SAMPLER_NODE = "3"
VIDEO_START_IMAGE_NODE = "60"
VIDEO_LATENT_NODE = "55"
VIDEO_CREATE_NODE = "57"
VIDEO_OUTPUT_NODE = "58"
VIDEO_TIMEOUT_SECONDS = 1800

# How many frames of the previous clip a new clip starts from. Wan 2.2 14B is made to
# start from one image: with 5 frames, every clip got darker and harsher than the last.
# Other models may need more, which has to be 1 plus a multiple of 4.
OVERLAP_FRAMES = 1


class ComfyUIBackend(Backend, TextBackend):
    max_images = 1
    seconds_range = (5, 50)
    max_clip_seconds = 5  # what Wan 2.2 is made for

    def generate_text(self, prompt: str, temperature: float = 1.0) -> str:
        workflow = _load_workflow(TEXT_WORKFLOW)
        workflow[TEXT_GENERATE_NODE]["inputs"].update(
            {
                "prompt": prompt,
                "sampling_mode.temperature": temperature,
                # The same seed would return the same text
                "sampling_mode.seed": random.randint(1, 2**31 - 1),
            }
        )
        return run_text_workflow(workflow, TEXT_OUTPUT_NODE, TEXT_TIMEOUT_SECONDS)

    def generate_image(self, prompt: str, seed: int = 1) -> Image.Image:
        workflow = _load_workflow(IMAGE_WORKFLOW)
        workflow[IMAGE_PROMPT_NODE]["inputs"]["prompt"] = prompt
        workflow[IMAGE_SAMPLER_NODE]["inputs"]["seed"] = seed
        # ComfyUI ignores this input, but it makes each request different. Otherwise
        # it could answer a repeated one from its cache with a deleted image.
        workflow[IMAGE_OUTPUT_NODE]["inputs"]["request_id"] = uuid.uuid4().hex
        content = run_workflow(workflow, IMAGE_OUTPUT_NODE, IMAGE_TIMEOUT_SECONDS)
        # Qwen adds a transparency channel, which can't be saved as JPEG
        return Image.open(io.BytesIO(content)).convert("RGB")

    def generate_video(
        self, prompt: str, image_paths: list[str], seconds: float
    ) -> bytes:
        """The image becomes the exact first frame."""
        workflow = _load_workflow(VIDEO_WORKFLOW)
        with uploaded(image_paths[0]) as name:
            workflow[VIDEO_START_IMAGE_NODE]["inputs"]["image"] = name
            return _run_video_workflow(workflow, prompt, seconds, start_frames=1)

    def extend_video(
        self, prompt: str, video_path: str, seconds: float, seed: int
    ) -> bytes:
        workflow = _load_workflow(VIDEO_WORKFLOW)
        workflow[VIDEO_SAMPLER_NODE]["inputs"]["noise_seed"] = seed
        with uploaded(video_path) as name:
            _start_from_video(workflow, name)
            return _run_video_workflow(
                workflow, prompt, seconds, start_frames=OVERLAP_FRAMES
            )


def _load_workflow(file_name: str) -> dict:
    return json.loads((WORKFLOWS_DIR / file_name).read_text(encoding="utf-8"))


def _start_from_video(workflow: dict, video_name: str) -> None:
    """Start the workflow from the end of a video instead of an image.

    Changing the image workflow, instead of keeping a second file, makes sure that
    every clip is made with the same settings.
    """
    create_inputs = workflow[VIDEO_CREATE_NODE]["inputs"]

    del workflow[VIDEO_START_IMAGE_NODE]
    workflow["previous_clip"] = {
        "class_type": "LoadVideo",
        "inputs": {"file": video_name},
    }
    workflow["previous_frames"] = {
        "class_type": "GetVideoComponents",
        "inputs": {"video": ["previous_clip", 0]},
    }
    workflow["last_frames"] = {
        "class_type": "ImageFromBatch",
        "inputs": {
            "image": ["previous_frames", 0],
            "batch_index": -OVERLAP_FRAMES,
            "length": OVERLAP_FRAMES,
        },
    }
    # The result repeats those frames at the start, so remove them again
    workflow["new_frames"] = {
        "class_type": "ImageFromBatch",
        "inputs": {
            "image": create_inputs["images"],
            "batch_index": OVERLAP_FRAMES,
            "length": 4096,  # the most this node allows, so all of the rest
        },
    }

    workflow[VIDEO_LATENT_NODE]["inputs"]["start_image"] = ["last_frames", 0]
    create_inputs["images"] = ["new_frames", 0]


def _run_video_workflow(
    workflow: dict, prompt: str, seconds: float, start_frames: int
) -> bytes:
    fps = workflow[VIDEO_CREATE_NODE]["inputs"]["fps"]
    workflow[VIDEO_PROMPT_NODE]["inputs"]["text"] = prompt
    # Wan needs a multiple of 4 new frames
    workflow[VIDEO_LATENT_NODE]["inputs"]["length"] = (
        round(seconds * fps / 4) * 4 + start_frames
    )
    # A new name each time, or ComfyUI could answer a repeated request from its
    # cache with a video that was already deleted
    workflow[VIDEO_OUTPUT_NODE]["inputs"]["filename_prefix"] += f"-{uuid.uuid4().hex}"
    return run_workflow(workflow, VIDEO_OUTPUT_NODE, VIDEO_TIMEOUT_SECONDS)
