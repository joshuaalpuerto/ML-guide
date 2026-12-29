import argparse
import json
import re
import random
import sys
import textwrap

from typing import Literal, TypedDict

from fireworks import FireworksError
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import StateGraph, START, END
from langgraph.types import Command, interrupt

from image_to_video.prompts import (
    EXPAND_EDIT_PROMPT,
    IMAGE_EDIT_PROMPT,
    IMAGE_INSTRUCTIONS,
    IMAGE_ROLES,
    STORYBOARD_PROMPT,
    VIDEO_PROMPT,
)
from image_to_video.model import (
    VIDEO_SECONDS,
    BFLError,
    completion_llm,
    generate_image,
    generate_video,
)
from image_to_video.file import get_file_relative_location
from image_to_video.logger import add_log_file, logger, remove_log_file


class Review(TypedDict):
    action: Literal["approve", "regenerate", "edit", "stop"]
    image_index: int  # which image to regenerate or edit, starting at 0
    change: str  # only used by "edit"


class AgentState(TypedDict):
    plot: str
    # 1: the character in their setting, used as the first frame
    # 2: the character and the environment as separate references
    image_count: int
    scene_count: int
    image_prompts: list[str]
    scenes: list[str]
    image_paths: list[str]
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

        response = completion_llm(
            messages=[
                {
                    "role": "user",
                    "content": STORYBOARD_PROMPT.format(
                        plot=state["plot"],
                        duration=VIDEO_SECONDS,
                        image_count=image_count,
                        image_instructions=IMAGE_INSTRUCTIONS[image_count],
                        scene_count=scene_count,
                        seconds_per_scene=round(VIDEO_SECONDS / scene_count, 1),
                    ),
                }
            ]
        )

        output = response.choices[0].message.content

        logger.debug(f"storyboard: {output}")

        image_prompts, scenes = parse_storyboard(output)
        if len(image_prompts) < image_count or not scenes:
            raise RuntimeError("The LLM did not return a usable storyboard")

        return {
            "image_prompts": image_prompts[:image_count],
            "scenes": scenes[:scene_count],
        }

    def generate_scene_images(self, state: AgentState):
        image_paths = []
        for index, prompt in enumerate(state["image_prompts"], start=1):
            image_path = get_file_relative_location(f"{index}.jpg", self.thread_id)
            try:
                image = generate_image(prompt)
            except BFLError as error:
                raise BFLError(f"Image {index} was not created: {error}") from error
            image.save(image_path)
            image_paths.append(image_path)

        return {"image_paths": image_paths}

    def review_images(
        self, state: AgentState
    ) -> Command[Literal["generate_scene_video", "update_image", "__end__"]]:
        # LangGraph reruns this node from the top on resume, so don't put
        # anything with a side effect before the interrupt
        review = interrupt(
            {
                "image_paths": state["image_paths"],
                "timeline": build_timeline(state["scenes"], VIDEO_SECONDS),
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
        revision = state.get("revision", 1) + 1
        applied_edits = [
            list(edits) for edits in state.get("applied_edits") or [[] for _ in image_paths]
        ]

        if review["action"] == "edit":
            name = "Edit"
            prompt = expand_edit(
                review["change"], state["image_prompts"][index], applied_edits[index]
            )
            options = {"input_image": image_paths[index]}
            applied_edits[index].append(review["change"])
        else:
            name = "New image"
            prompt = state["image_prompts"][index]
            # The same seed would return the same image
            options = {"seed": random.randint(2, 2**31 - 1)}
            applied_edits[index] = []

        logger.info(f"{name} prompt sent to BFL: {prompt}")

        try:
            image = generate_image(prompt, **options)
        except BFLError as error:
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
        logger.info(notice)

        return {
            "image_paths": image_paths,
            "revision": revision,
            "applied_edits": applied_edits,
            "notice": notice,
        }

    def generate_scene_video(self, state: AgentState):
        video_prompt = VIDEO_PROMPT.format(
            image_roles=IMAGE_ROLES[state["image_count"]],
            plot=state["plot"],
            timeline=build_timeline(state["scenes"], VIDEO_SECONDS),
        )

        logger.debug(f"video_prompt: {video_prompt}")

        try:
            video = generate_video(
                video_prompt, state["image_paths"], duration=VIDEO_SECONDS
            )
        except BFLError as error:
            raise BFLError(f"The video was not created: {error}") from error

        video_path = get_file_relative_location("sample-video.mp4", self.thread_id)
        with open(video_path, "wb") as video_file:
            video_file.write(video)

        logger.info(f"Video created: {video_path}")


def expand_edit(change, image_prompt, previous_edits):
    """Turn a short request into a detailed instruction for the image model."""
    prompt = EXPAND_EDIT_PROMPT.format(
        image_prompt=image_prompt,
        previous_edits="\n".join(f"- {edit}" for edit in previous_edits) or "None",
        change=change,
    )
    try:
        response = completion_llm(messages=[{"role": "user", "content": prompt}])
        instruction = parse_json_object(response.choices[0].message.content).get(
            "instruction"
        )
    except FireworksError as error:
        logger.error(f"Fireworks could not expand the edit. {error}")
        instruction = None

    if not isinstance(instruction, str) or not instruction.strip():
        logger.warning("Using your own words for the edit, without the extra detail")
        return IMAGE_EDIT_PROMPT.format(change=change)

    return instruction.strip()


def ask_for_review(image_paths, timeline, notice) -> Review:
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

    try:
        action = ask_choice(
            f"[y] make the {VIDEO_SECONDS}-second video, [r] new image, "
            "[e] edit this image, [n] stop: ",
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


def parse_storyboard(output):
    """Return (image prompts, scenes), both empty if the output is not usable."""
    storyboard = parse_json_object(output)
    return storyboard.get("images") or [], storyboard.get("scenes") or []


def build_timeline(scenes, duration):
    seconds_per_scene = duration / len(scenes)
    lines = []
    for index, scene in enumerate(scenes):
        start = index * seconds_per_scene
        end = start + seconds_per_scene
        lines.append(f"{start:.1f}-{end:.1f}s: {scene}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate a video from a plot.")
    parser.add_argument("plot", help="what happens in the video, in quotes")
    plot = parser.parse_args().plot.strip()
    if not plot:
        parser.error("plot must not be empty")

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
                "plot": plot,
                "image_count": 1,
                "scene_count": 5,
            },
            config,
        )
    except BFLError as error:
        # The reason is all that matters here, so skip the traceback
        sys.exit(f"\n>>> FAILED: {error}")
