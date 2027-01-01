"""Picks the services. The agent doesn't need to know which ones are behind these."""

from image_to_video.backends.base import Backend, TextBackend
from image_to_video.backends.bfl import BFLBackend
from image_to_video.backends.comfyui.backend import ComfyUIBackend
from image_to_video.backends.fireworks import FireworksBackend
from image_to_video.config import BACKEND

backend: Backend
text_backend: TextBackend

if BACKEND == "api":
    backend = BFLBackend()
    text_backend = FireworksBackend()
else:
    backend = text_backend = ComfyUIBackend()
