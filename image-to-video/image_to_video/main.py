import argparse
import json
import math
import os
import re
import random
import sys
import textwrap

from typing import Literal, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt

from image_to_video.prompts import (
    CONTINUE_ROLE,
    EXPAND_EDIT_PROMPT,
    IMAGE_EDIT_PROMPT,
    IMAGE_INSTRUCTIONS,
    IMAGE_PROMPT,
    IMAGE_ROLES,
    REWRITE_IMAGE_PROMPT,
    SCENES_PROMPT,
    SETTING_PROMPT,
    UPDATE_STORY_PROMPT,
    VIDEO_PROMPT,
)
from image_to_video.backends.base import GenerationError
from image_to_video.config import BACKEND, DEFAULT_SECONDS, missing_api_keys
from image_to_video.model import backend, text_backend
from image_to_video.file import get_file_relative_location, join_videos
from image_to_video.logger import add_log_file, logger, remove_log_file


class Review(TypedDict):
    action: Literal["approve", "regenerate", "edit", "stop"]
    image_index: int  # which image to regenerate or edit, starting at 0
    change: str  # only used by "edit"


class AgentState(TypedDict):
    plot: str
    seconds: int
    # 1: the character in their setting, used as the first frame
    # 2: the character and the environment as separate references
    image_count: int
    scene_count: int
    image_prompts: list[str]
    scenes: list[str]
    image_paths: list[str]
    seeds: list[int]  # per image
    review: Review
    revision: int
    applied_edits: list[list[str]]  # per image, since it was last generated
    notice: str  # result of the last update, shown above the next question


class Agent:
    def __init__(self):
        graph_builder = StateGraph(AgentState)
        graph_builder.add_node("generate_storyboard", self.generate_storyboard)
        graph_builder.add_node("generate_scene_images", self.generate_scene_images)
        graph_builder.add_node("review_images", self.review_images)
        graph_builder.add_node("update_image", self.update_image)
        graph_builder.add_node("generate_scene_video", self.generate_scene_video)

        graph_builder.add_edge(START, "generate_storyboard")
        graph_builder.add_edge("generate_storyboard", "generate_scene_images")
        graph_builder.add_edge("generate_scene_images", "review_images")
        # review_images chooses the next node itself
        graph_builder.add_edge("update_image", "review_images")
        graph_builder.add_edge("generate_scene_video", END)

        # The checkpointer keeps the state while the graph waits for the review
        self.graph = graph_builder.compile(checkpointer=InMemorySaver())

    def execute(self, state: AgentState, config):
        self.thread_id = config["configurable"]["thread_id"]

        log_file = add_log_file(get_file_relative_location("run.log", self.thread_id))
        try:
            self.run_graph(state, config)
        except Exception as error:
            logger.error(f"Run stopped. {type(error).__name__}: {error}")
            raise
        finally:
            remove_log_file(log_file)

    def run_graph(self, state: AgentState, config):
        logger.info(f"thread_id: {self.thread_id}")

        graph_input = state
        while graph_input is not None:
            question = None
            for event in self.graph.stream(graph_input, config):
                if "__interrupt__" in event:
                    question = event["__interrupt__"][0].value
                    continue
                for value in event.values():
                    logger.info(value)

            # No interrupt means the graph has finished
            graph_input = (
                Command(resume=ask_for_review(**question)) if question else None
            )

    def generate_storyboard(self, state: AgentState):
        image_count = state["image_count"]
        scene_count = state["scene_count"]

        if image_count not in IMAGE_INSTRUCTIONS:
            raise ValueError("image_count must be 1 or 2")
        if image_count > backend.max_images:
            raise ValueError(
                f"image_count can be at most {backend.max_images} with BACKEND={BACKEND}"
            )

        logger.info("Writing the image description and the scenes")

        image_prompts = [
            describe_image(
                IMAGE_PROMPT.format(
                    plot=state["plot"],
                    image_instruction=IMAGE_INSTRUCTIONS[image_count],
                )
            )
        ]
        if image_count == 2:
            # A description ends with its light, camera and style
            style = ". ".join(image_prompts[0].rstrip(".").split(". ")[-2:])
            image_prompts.append(
                describe_image(SETTING_PROMPT.format(plot=state["plot"], style=style))
            )

        scenes = write_scenes(
            SCENES_PROMPT.format(
                plot=state["plot"],
                image_prompt="\n\n".join(image_prompts),
                duration=state["seconds"],
                scene_count=scene_count,
                seconds_per_scene=round(state["seconds"] / scene_count, 1),
                sound=", what we hear" if backend.has_sound else "",
                scene_slots=scene_slots(scene_count),
            ),
            scene_count,
        )

        return {"image_prompts": image_prompts, "scenes": scenes[:scene_count]}

    def generate_scene_images(self, state: AgentState):
        image_paths = []
        seeds = [new_seed() for _ in state["image_prompts"]]
        for index, prompt in enumerate(state["image_prompts"], start=1):
            image_path = get_file_relative_location(f"{index}.jpg", self.thread_id)
            try:
                image = backend.generate_image(prompt, seeds[index - 1])
            except GenerationError as error:
                raise GenerationError(
                    f"Image {index} was not created: {error}"
                ) from error
            image.save(image_path)
            image_paths.append(image_path)

        return {"image_paths": image_paths, "seeds": seeds}

    def review_images(
        self, state: AgentState
    ) -> Command[Literal["generate_scene_video", "update_image", "__end__"]]:
        # LangGraph reruns this node from the top on resume, so don't put
        # anything with a side effect before the interrupt
        review = interrupt(
            {
                "image_paths": state["image_paths"],
                "seconds": state["seconds"],
                "timeline": build_timeline(state["scenes"], state["seconds"]),
                "notice": state.get("notice", ""),
            }
        )

        next_node = {"approve": "generate_scene_video", "stop": END}
        if review["action"] in next_node:
            self.save_review(state, review)

        return Command(
            goto=next_node.get(review["action"], "update_image"),
            update={"review": review},
        )

    def save_review(self, state: AgentState, review: Review, **result):
        """Keep every decision: these labels could later test an automatic check."""
        record = {
            "image_prompts": state["image_prompts"],
            "image_paths": state["image_paths"],
            **review,
            **result,
        }
        reviews_path = get_file_relative_location("reviews.jsonl", self.thread_id)
        with open(reviews_path, "a") as reviews_file:
            reviews_file.write(json.dumps(record) + "\n")

    def update_image(self, state: AgentState):
        review = state["review"]
        index = review["image_index"]
        image_paths = list(state["image_paths"])
        image_prompts = list(state["image_prompts"])
        seeds = list(state["seeds"])
        revision = state.get("revision", 1) + 1
        applied_edits = [
            list(edits) for edits in state.get("applied_edits") or [[] for _ in image_paths]
        ]

        old_look = describe_looks(image_prompts, applied_edits)
        edits_image = review["action"] == "edit" and backend.can_edit_images
        if edits_image:
            name = "Edit"
            prompt = expand_edit(
                review["change"], image_prompts[index], applied_edits[index]
            )
            applied_edits[index].append(review["change"])
        elif review["action"] == "edit":
            name = "Edit"
            # Keep the seed, so that the new image stays close to the old one
            prompt = rewrite_image_prompt(review["change"], image_prompts[index])
            image_prompts[index] = prompt
        else:
            name = "New image"
            prompt = image_prompts[index]
            # The same seed would return the same image
            seeds[index] = new_seed()
            applied_edits[index] = []

        logger.info(f"{name} prompt: {prompt}")

        # A new image from the same description doesn't change the story
        story = {}
        look = describe_looks(image_prompts, applied_edits)
        if look != old_look:
            story = update_story(state["plot"], state["scenes"], old_look, look)

        try:
            if edits_image:
                image = backend.edit_image(prompt, image_paths[index])
            else:
                image = backend.generate_image(prompt, seeds[index])
        except GenerationError as error:
            # Go back to the review instead of losing the images already paid for
            notice = f"FAILED ({name.lower()}): {error}. Your current image is unchanged."
            logger.error(notice)
            self.save_review(state, review, prompt=prompt, error=str(error))
            return {"notice": notice}

        image_path = get_file_relative_location(
            f"{index + 1}-v{revision}.jpg", self.thread_id
        )
        image.save(image_path)
        self.save_review(state, review, prompt=prompt, new_image_path=image_path)
        image_paths[index] = image_path

        notice = f"DONE ({name.lower()}): saved. Prompt used: {prompt}"
        if story is None:
            notice += (
                "\n>>> WARNING: the scenes could not be updated, "
                "so check that they still match the image"
            )
        logger.info(notice)

        return {
            "image_paths": image_paths,
            "image_prompts": image_prompts,
            "seeds": seeds,
            "revision": revision,
            "applied_edits": applied_edits,
            "notice": notice,
            **(story or {}),
        }

    def generate_scene_video(self, state: AgentState):
        clips = plan_clips(state["scenes"], state["seconds"])
        clip_paths = []

        for number, (scenes, seconds) in enumerate(clips, start=1):
            if clip_paths:
                # A clip only sees the last frames, so repeat how things look
                edits = (state.get("applied_edits") or [[]])[0]
                look = describe_look(state["image_prompts"][0], edits)
                role = CONTINUE_ROLE.format(image_prompt=look)
            else:
                role = IMAGE_ROLES[state["image_count"]]
            video_prompt = VIDEO_PROMPT.format(
                image_roles=role,
                plot=state["plot"],
                timeline=build_timeline(scenes, seconds),
            )

            logger.debug(f"video_prompt: {video_prompt}")
            logger.info(
                f"Generating clip {number} of {len(clips)}, "
                "each one can take several minutes"
            )

            try:
                if clip_paths:
                    video = backend.extend_video(
                        video_prompt, clip_paths[-1], seconds, seed=number
                    )
                else:
                    video = backend.generate_video(
                        video_prompt, state["image_paths"], seconds
                    )
            except GenerationError as error:
                kept = f". Finished clips: {', '.join(clip_paths)}" if clip_paths else ""
                raise GenerationError(
                    f"Clip {number} of {len(clips)} was not created: {error}{kept}"
                ) from error

            clip_path = get_file_relative_location(f"clip-{number}.mp4", self.thread_id)
            with open(clip_path, "wb") as clip_file:
                clip_file.write(video)
            clip_paths.append(clip_path)

        video_path = get_file_relative_location("sample-video.mp4", self.thread_id)
        if len(clip_paths) == 1:
            os.replace(clip_paths[0], video_path)
        else:
            join_videos(clip_paths, video_path)
            for clip_path in clip_paths:
                os.remove(clip_path)

        logger.info(f"Video created: {video_path}")


def new_seed():
    return random.randint(1, 2**31 - 1)


def describe_image(prompt):
    image_prompt = text_backend.generate_text(prompt).strip()
    if not image_prompt:
        raise GenerationError("The LLM did not describe the image")
    return image_prompt


def describe_look(image_prompt, edits):
    """Return what an image shows, including the edits its description lacks."""
    return f"{image_prompt} Then changed: {'; '.join(edits)}." if edits else image_prompt


def describe_looks(image_prompts, applied_edits):
    """Return what all images show together."""
    return "\n\n".join(map(describe_look, image_prompts, applied_edits))


def scene_slots(scene_count):
    """Return the example scenes for the JSON format in a prompt."""
    return ", ".join(f'"scene {n}"' for n in range(1, scene_count + 1))


def read_scenes(reply, scene_count):
    """Return the scenes in the LLM's JSON, or None if the number is wrong."""
    scenes = reply.get("scenes")
    if not isinstance(scenes, list):
        return None
    # Smaller models sometimes put several scenes in one text, as paragraphs
    lines = [line.strip() for scene in scenes for line in str(scene).splitlines()]
    scenes = [line for line in lines if line]
    return scenes if len(scenes) == scene_count else None


def write_scenes(prompt, scene_count, attempts=3):
    """Return the scenes. Asks again if the reply doesn't have the right number."""
    for _ in range(attempts):
        output = text_backend.generate_text(prompt)
        logger.debug(f"scenes: {output}")
        if scenes := read_scenes(parse_json_object(output), scene_count):
            return scenes
    raise GenerationError(f"The LLM did not return {scene_count} scenes")


def update_story(plot, scenes, old_look, look, attempts=3):
    """Make the plot and the scenes match a changed image, or return None."""
    prompt = UPDATE_STORY_PROMPT.format(
        old_image_prompt=old_look,
        image_prompt=look,
        plot=plot,
        scenes=json.dumps(scenes, ensure_ascii=False, indent=2),
        scene_count=len(scenes),
        scene_slots=scene_slots(len(scenes)),
    )
    for _ in range(attempts):
        try:
            # A low temperature, so that it only changes what has to change
            reply = parse_json_object(text_backend.generate_text(prompt, 0.2))
        except GenerationError as error:
            logger.error(f"The scenes could not be updated. {error}")
            return None
        new_plot = reply.get("plot")
        new_scenes = read_scenes(reply, len(scenes))
        if isinstance(new_plot, str) and new_plot.strip() and new_scenes:
            return {"plot": new_plot.strip(), "scenes": new_scenes}
    logger.error("The LLM did not return a usable update of the scenes")
    return None


def expand_edit(change, image_prompt, previous_edits):
    """Turn a short request into a detailed instruction for the image model."""
    prompt = EXPAND_EDIT_PROMPT.format(
        image_prompt=image_prompt,
        previous_edits="\n".join(f"- {edit}" for edit in previous_edits) or "None",
        change=change,
    )
    return ask_llm(prompt, "instruction") or IMAGE_EDIT_PROMPT.format(change=change)


def rewrite_image_prompt(change, image_prompt):
    """Put a change into the description that the image is created from."""
    prompt = REWRITE_IMAGE_PROMPT.format(image_prompt=image_prompt, change=change)
    return ask_llm(prompt, "description") or f"{image_prompt} {change}."


def ask_llm(prompt, key):
    """Return one text from the LLM's JSON reply, or None if that fails."""
    try:
        # A low temperature, so that it only changes what was asked
        text = parse_json_object(text_backend.generate_text(prompt, 0.2)).get(key)
    except GenerationError as error:
        logger.error(f"The edit could not be written. {error}")
        text = None

    if not isinstance(text, str) or not text.strip():
        logger.warning("Using your own words for the edit, without the extra detail")
        return None

    return text.strip()


def ask_for_review(image_paths, seconds, timeline, notice) -> Review:
    """Ask in the terminal what to do with the images before paying for a video."""
    if notice:
        print(f"\n>>> {notice}")
    print("\nWhat will happen in the video:")
    for scene in timeline.splitlines():
        print(
            textwrap.fill(
                scene, width=100, initial_indent="  ", subsequent_indent="      "
            )
        )
    print("\nReview before generating the video:")
    for number, path in enumerate(image_paths, start=1):
        print(f"  Image {number}: {path}")

    edit_label = (
        "edit this image" if backend.can_edit_images else "change it and draw it again"
    )
    try:
        action = ask_choice(
            f"[y] make the {seconds}-second video, [r] new image, "
            f"[e] {edit_label}, [n] stop: ",
            {"y": "approve", "r": "regenerate", "e": "edit", "n": "stop"},
        )
        review = {"action": action, "image_index": 0, "change": ""}

        if action in ("regenerate", "edit") and len(image_paths) > 1:
            choices = {str(i + 1): i for i in range(len(image_paths))}
            review["image_index"] = ask_choice(
                f"Which image? [{'/'.join(choices)}]: ", choices
            )

        while action == "edit" and not review["change"]:
            review["change"] = input("What should change? ").strip()
    except EOFError:
        # Nobody is there to answer, so don't spend money
        print("No answer, stopping.")
        review = {"action": "stop", "image_index": 0, "change": ""}

    return review


def ask_choice(question, choices):
    while True:
        answer = input(question).strip().lower()
        if answer in choices:
            return choices[answer]
        print(f"Please answer one of: {', '.join(choices)}")


def parse_json_object(output):
    """Return the JSON object in the LLM's reply, or {} if there is none."""
    match = re.search(r"\{.*\}", output or "", re.DOTALL)
    try:
        return json.loads(match.group(0)) if match else {}
    except json.JSONDecodeError:
        return {}


def plan_clips(scenes, seconds):
    """Split the video into (scenes, seconds) for each clip to generate."""
    count = math.ceil(seconds / backend.max_clip_seconds)
    clips = []
    for index in range(count):
        start = index * len(scenes) // count
        end = (index + 1) * len(scenes) // count
        # If the LLM wrote too few scenes, a scene lasts for several clips
        clips.append((scenes[start : max(end, start + 1)], seconds / count))
    return clips


def build_timeline(scenes, duration):
    seconds_per_scene = duration / len(scenes)
    lines = []
    for index, scene in enumerate(scenes):
        start = index * seconds_per_scene
        end = start + seconds_per_scene
        lines.append(f"{start:.1f}-{end:.1f}s: {scene}")
    return "\n".join(lines)


class Arguments(argparse.Namespace):
    """What can be passed on the command line."""

    plot: str
    seconds: int


def parse_arguments() -> Arguments:
    shortest, longest = backend.seconds_range
    parser = argparse.ArgumentParser(
        description="Generate a video from a plot.",
        epilog='example: python -m image_to_video.main "A fox in the snow" --seconds 10',
    )
    parser.add_argument("plot", help="what happens in the video, in quotes")
    parser.add_argument(
        "--seconds",
        type=int,
        default=DEFAULT_SECONDS,
        help=f"length of the video, {shortest} to {longest} with BACKEND={BACKEND} "
        "(default: %(default)s)",
    )
    args = parser.parse_args(namespace=Arguments())
    args.plot = args.plot.strip()
    if not args.plot:
        parser.error("plot must not be empty")
    if not shortest <= args.seconds <= longest:
        parser.error(
            f"--seconds must be from {shortest} to {longest} with BACKEND={BACKEND}"
        )
    if missing := missing_api_keys():
        parser.error(f"BACKEND={BACKEND} needs {' and '.join(missing)} in .env")
    return args


if __name__ == "__main__":
    args = parse_arguments()

    # Example of a detailed plot. BFL blocks this one because it names a
    # copyrighted character, so describe an original character instead.
    # user_prompt = "An awe-inspiring depiction of a powerful warrior resembling Goku from Dragon Ball Z, that is about to transformed into Super Saiyan 3. He stands in a dramatic pose, surrounded by an intense, glowing aura of golden light, with energy bolts crackling around him"

    # Generate a random 4-digit number
    random_number = random.randint(1, 9999)

    # Format to ensure it's always 4 digits (padded with zeros if needed)
    thread_id = f"{random_number:04}"

    config = {"configurable": {"thread_id": thread_id}}

    agent = Agent()
    try:
        agent.execute(
            {
                "plot": args.plot,
                "seconds": args.seconds,
                "image_count": 1,
                # About 5 seconds each, which also gives each ComfyUI clip its own
                "scene_count": max(2, math.ceil(args.seconds / 5)),
            },
            config,
        )
    except GenerationError as error:
        # The reason is all that matters here, so skip the traceback
        sys.exit(f"\n>>> FAILED: {error}")
