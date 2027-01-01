from abc import ABC, abstractmethod

from PIL import Image


class GenerationError(Exception):
    """Nothing usable was returned. The message says why, in plain words."""


class TextBackend(ABC):
    """A service that writes text."""

    @abstractmethod
    def generate_text(self, prompt: str, temperature: float = 1.0) -> str:
        """Answer the prompt. A low temperature stays closer to it."""


class Backend(ABC):
    """A service that creates the images and the video."""

    max_images: int  # how many images a video can be made from
    seconds_range: tuple[int, int]  # shortest and longest video
    max_clip_seconds: int  # longer videos are joined from several clips
    has_sound: bool = False
    # False: an edit rewrites the image prompt and creates the image again
    can_edit_images: bool = False

    @abstractmethod
    def generate_image(self, prompt: str, seed: int = 1) -> Image.Image:
        """Create an image from text."""

    def edit_image(self, prompt: str, image_path: str) -> Image.Image:
        """Change an existing image. Needed when can_edit_images is True."""
        raise NotImplementedError

    @abstractmethod
    def generate_video(
        self, prompt: str, image_paths: list[str], seconds: float
    ) -> bytes:
        """Return an MP4 made from the images."""

    def extend_video(
        self, prompt: str, video_path: str, seconds: float, seed: int
    ) -> bytes:
        """Return an MP4 with only the new part that follows the video.

        Needed when max_clip_seconds is shorter than the longest video.
        """
        raise NotImplementedError
