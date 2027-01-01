from textwrap import dedent

IMAGE_PROMPT = dedent(
    """
  You are an art director. Write the prompt for a text-to-image model. The user only gives a short plot, so you decide every other visual detail. Make the image rich, specific and believable.

  Plot:
  {plot}

  What this image shows:
  {image_instruction}

  Before you write, picture the frozen moment: where each character is, which way they face and where all the hands are. Choose a simple, natural pose.

  Write one paragraph of 90 to 130 words, in this order:
  1. First sentence: how many characters there are, what they are doing and where, with the same action as the plot. If they do not hold each other, add that they are visible from head to knees.
  2. Each character in turn, one sentence each and all in the same detail: position (on the left, on the right or in the center, but leave this out if they hold each other), body shape, hair or fur, one item of clothing or accessory with its color, and an expression that suits the plot. Animals only wear what the plot says. Give each one a different hair and clothing color, unless the plot says otherwise.
  3. The pose, in one or two sentences for all characters together: how they stand, sit or lean, which way they face, and what their hands or paws do. If there is an object in the action, such as a ball, say who holds it. If they hold each other in a pose with an everyday name, such as a hug, holding hands or a waltz hold, name it and do not list the hands, because the image model already knows that pose. If they touch in another way, say once which hand or body part is on which part of the other.
  4. Setting: two specific objects that fit this place, with their color, behind or beside the characters.
  5. Light: where it comes from, its color and the time of day.
  6. Camera and style: angle, focus, a medium shot with all faces in the picture if they hold each other, and one visual style that suits the plot, for example a realistic photograph or a soft 3D animation.

  Rules:
  - The image model forgets details in long texts. If space is short, leave out details of the setting, never a character's position, look or hands.
  - Keep everything the plot says exactly as it is, including numbers, colors and positions. Add to it, never change it.
  - Show the action itself, not the moment before it: if the plot says they hug, they are already hugging. Do not write "about to", "preparing to" or "beginning to", unless the plot does.
  - Describe only the characters that this image shows, and describe the look of each one only once, or the model draws it twice. To refer back to someone, use their clothing, for example "the man in the white jersey".
  - Nobody has more than two hands, and each hand is in one place only. Write "one hand" and "the other hand", not "left hand" or "right hand", unless the plot does.
  - Keep each whole character inside the picture. Only use a close-up if the plot asks for one.
  - Describe one frozen moment. Only name things a camera can see: no story, no sounds, no thoughts, and nothing that is absent. Do not write about anatomy, mistakes or what to avoid.
  - Use concrete words instead of praise such as "beautiful", "stunning" or "masterpiece".
  - Describe the style in your own words. Do not name studios, brands, artists or existing characters, and do not use the words "film", "movie" or "cinematic", which add black bars to the image.

  Output only the paragraph, without a title, a list or quotes.
  """
)

# What the first image shows, keyed by the number of images
IMAGE_INSTRUCTIONS = {
    1: "The opening frame of the video: every character of the plot in the setting, already doing what the plot says.",
    2: "Only the main character, full body, in front of a plain light grey background. For point 4, describe only that background.",
}

# The second image, if there are two
SETTING_PROMPT = dedent(
    """
  You are a set designer. Write the prompt for a text-to-image model that shows an empty place. Nobody is there: no people, no animals, no characters.

  Read this plot only to find out where it happens:
  {plot}

  Write one paragraph of 70 to 100 words, in this order:
  1. First sentence: "An empty" followed by the place.
  2. The ground or floor, the walls or landscape, and what is in the distance.
  3. Three or four objects that belong there, with their color, material and position.
  4. The light, the depth of field and the style, the same as in this text: {style}

  Do not mention anyone from the plot, what they do or that they are absent.

  Output only the paragraph, without a title, a list or quotes.
  """
)

SCENES_PROMPT = dedent(
    """
  You are a film director planning one {duration}-second video without cuts.

  Plot:
  {plot}

  The first frame of the video:
  {image_prompt}

  Write exactly {scene_count} scenes in chronological order, about {seconds_per_scene} seconds each.

  Rules:
  - The first scene starts from the pose and the objects in the first frame.
  - The frame already shows how everything looks, so only describe what happens: how the subject moves and what changes around it{sound}.
  - Each scene has one small, visible movement that a person or animal can finish calmly in its time, for example reaching for something, turning the head or leaning closer. The next scene continues from the pose where the last one ended. Do not repeat a movement.
  - If the action of the plot is too big for {duration} seconds, show only its first part.
  - Everyone in the first frame stays in the picture, in full view and at about the same distance, until the end. Nobody leaves, enters, falls, runs, spins or turns their back, unless the plot says so.
  - With several characters, say in every scene what each of them does. One makes the movement, the others stay where they are and only react a little.
  - The camera stays still, unless the plot asks for a camera movement. Say in every scene what the camera does, because each scene can become its own clip.
  - Only use objects that are in the first frame or in the plot.
  - Use one or two literal, precise sentences per scene, in the present tense.

  Output only JSON in this format, with every scene as its own text:
  {{"scenes": [{scene_slots}]}}
  """
)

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

# For backends that can't edit: the image is created again from the new description
REWRITE_IMAGE_PROMPT = dedent(
    """
  An image was created from the description below. Rewrite the description so that a new image includes the user's change.

  Description:
  {image_prompt}

  User's change:
  {change}

  Rules:
  - Do exactly what the user asks. Make it specific (colors, materials, position, lighting), but do not add changes they did not ask for.
  - If the change is about one character, such as "he" or "the defender", change only that character and leave the others as they are.
  - Remove or replace anything in the description that contradicts the change.
  - Every character needs one full sentence of their own with their position (on the left, on the right or in the center), body shape, hair, clothing color and expression, and each one looks different. Write that sentence for a character that the change adds, and for one that the description only mentions.
  - Say what the hands of every character do. Nobody has more than two hands. If characters touch, say once which part of the body touches which part of the other.
  - With several characters, write "the man in the white jersey" instead of "he", "the primary subject" or "the other man".
  - Copy everything else word for word and in the same order, such as the setting, the light and the style, so that the new image stays close to the old one.
  - Describe only what is visible. Do not mention the change, the old version or what is missing.

  Output only JSON in this format:
  {{"description": "..."}}
  """
)

# After the image changed, so that the video doesn't follow the old one
UPDATE_STORY_PROMPT = dedent(
    """
  The first frame of a planned video was changed. Update the plot and the scenes so that they match the new frame.

  The first frame before:
  {old_image_prompt}

  The first frame now:
  {image_prompt}

  Plot:
  {plot}

  Scenes:
  {scenes}

  Rules:
  - First find what is different between the two frames. The new frame is always right. Replace everything in the plot and the scenes that contradicts it: who is there and how many, their clothes and colors, the objects, the place, the light and the weather.
  - Each character keeps their role and actions. Work out who is who from their position and hair in both frames, then refer to them with words that fit the new frame, for example their new clothing. Never use the same words for two characters.
  - The first scene starts from the pose and the objects in the first frame. If the change makes an action impossible or gives a character a new action, rewrite that action as one small, calm movement, and make the later scenes follow from it. Everyone stays in the picture.
  - Copy everything else word for word. If nothing contradicts the first frame, copy the plot and the scenes unchanged.
  - Do not add the look of the first frame to the plot or the scenes, and do not mention that something was changed.
  - Keep exactly {scene_count} scenes, in the same order.

  Output only JSON in this format, with every scene as its own text:
  {{"plot": "...", "scenes": [{scene_slots}]}}
  """
)

# Used as is when the request could not be expanded
IMAGE_EDIT_PROMPT = "{change}. Keep everything else in the image exactly the same."

# Used instead of IMAGE_ROLES when a clip continues the previous one
CONTINUE_ROLE = (
    "The video continues the movement of the provided frames without a break. "
    "Everything keeps the look it had at the start: {image_prompt}"
)

VIDEO_PROMPT = dedent(
    """
  {image_roles}

  {plot}

  Single continuous shot, no cuts:
  {timeline}

  Natural motion and synchronized sound. No on-screen text.
  """
)
