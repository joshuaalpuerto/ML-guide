from textwrap import dedent

STORYBOARD_PROMPT = dedent(
    """
  Think like a cinematographer planning a single {duration}-second video of the plot below.

  Write two things:

  1. "images": exactly {image_count} image prompt(s) that set the look of the video.
  {image_instructions}
  Describe appearance, clothing, setting, lighting and style in one detailed paragraph per image.

  2. "scenes": exactly {scene_count} scenes in chronological order, about {seconds_per_scene} seconds each.
  The images already show how everything looks, so only describe what happens: how the subject moves, what changes around them, how the camera moves and what we hear.
  Each scene must visibly move the story forward from the previous one, and be short enough to happen in its time. Use one or two literal, precise sentences per scene.

  Output only JSON in this format:
  {{"images": ["..."], "scenes": ["...", "..."]}}

  Plot:
  {plot}
  """
)

# Keyed by the number of images
IMAGE_INSTRUCTIONS = {
    1: "It is the opening frame of the video: the main character in the setting, just before the action starts.",
    2: "The first shows only the main character, full body, on a plain neutral background. The second shows only the environment, with no people in it.",
}

IMAGE_ROLES = {
    1: "The video starts exactly on the provided image.",
    2: "Image 1 is the main character. Image 2 is the environment. Show the character from image 1 inside the environment from image 2, not on the plain background of image 1.",
}

EXPAND_EDIT_PROMPT = dedent(
    """
  An image editing model will change an existing image. Turn the user's request into a clear, detailed instruction for it.

  Original description of the image:
  {image_prompt}

  Edits already applied to it:
  {previous_edits}

  User's request:
  {change}

  Rules:
  - Do exactly what the user asks. Make it specific (colors, materials, position, lighting), but do not add changes they did not ask for.
  - Say what must stay the same: the character's identity, pose, framing, background and style, except where the request changes them.
  - Write one paragraph of at most 80 words.

  Output only JSON in this format:
  {{"instruction": "..."}}
  """
)

# Used as is when the request could not be expanded
IMAGE_EDIT_PROMPT = "{change}. Keep everything else in the image exactly the same."

VIDEO_PROMPT = dedent(
    """
  {image_roles}

  {plot}

  Single continuous shot, no cuts:
  {timeline}

  Natural motion and synchronized sound. No on-screen text.
  """
)
