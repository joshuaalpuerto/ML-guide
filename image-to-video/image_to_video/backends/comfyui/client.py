"""Talks to the ComfyUI server: uploads, runs workflows and cleans up."""

import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import httpx

from image_to_video.backends.base import GenerationError
from image_to_video.config import COMFYUI_OUTPUT_DIR, COMFYUI_TEMP_DIR, COMFYUI_URL
from image_to_video.logger import logger

POLL_INTERVAL_SECONDS = 0.5
STOP_TIMEOUT_SECONDS = 60  # ComfyUI only stops between two steps


class ComfyUIError(GenerationError):
    pass


@contextmanager
def uploaded(file_path: str) -> Iterator[str]:
    """Copy an image or video to ComfyUI's temp folder while it is needed.

    Gives the name that a workflow uses to load it.
    """
    path = Path(file_path)
    # Every run has a 1.jpg, so add the run's folder name
    name = f"{path.parent.name}-{path.name}"
    with _connect() as client:
        # The field is called "image" for videos too
        files = {"image": (name, path.read_bytes())}
        response = client.post("/upload/image", files=files, data={"type": "temp"})
        # ComfyUI picks another name if this one is taken by a different file
        upload = _read_json(response)
    try:
        yield f"{upload['name']} [temp]"
    finally:
        _remove_file(
            {
                "filename": upload["name"],
                "subfolder": upload["subfolder"],
                "type": upload["type"],
                "id": (upload.get("asset") or {}).get("id"),
            }
        )


def run_workflow(workflow: dict, output_node: str, timeout_seconds: int) -> bytes:
    """Run a workflow and return its first image or video."""
    with _connect() as client, _job(client, workflow, timeout_seconds) as outputs:
        # ComfyUI lists videos under "images" too
        files = outputs.get(output_node, {}).get("images")
        if not files:
            raise ComfyUIError("ComfyUI finished without a file")

        location = {key: files[0][key] for key in ("filename", "subfolder", "type")}
        response = client.get("/view", params=location)
        response.raise_for_status()
        return response.content


def run_text_workflow(workflow: dict, output_node: str, timeout_seconds: int) -> str:
    """Run a workflow and return the text it shows."""
    with _connect() as client, _job(client, workflow, timeout_seconds) as outputs:
        text = outputs.get(output_node, {}).get("text")
        if not text:
            raise ComfyUIError("ComfyUI finished without any text")
        return text[0]


@contextmanager
def _job(
    client: httpx.Client, workflow: dict, timeout_seconds: int
) -> Iterator[dict]:
    """Run a workflow and give the output of each node.

    Removes the job and its files from ComfyUI afterwards, also if it failed, took
    too long or was stopped with Ctrl+C.
    """
    response = client.post("/prompt", json={"prompt": workflow})
    prompt_id = _read_json(response)["prompt_id"]
    try:
        yield _wait_for_outputs(client, prompt_id, timeout_seconds)
    finally:
        _clean_up(client, prompt_id)


def _wait_for_outputs(
    client: httpx.Client, prompt_id: str, timeout_seconds: int
) -> dict:
    deadline = time.monotonic() + timeout_seconds
    # The history stays empty until the workflow has finished
    while not (result := _read_history(client, prompt_id)):
        if time.monotonic() > deadline:
            raise ComfyUIError(f"ComfyUI was not ready after {timeout_seconds} seconds")
        time.sleep(POLL_INTERVAL_SECONDS)

    for event, details in result["status"]["messages"]:
        if event == "execution_error":
            raise ComfyUIError(
                f"ComfyUI failed in {details['node_type']}: "
                f"{details['exception_message'].strip()}"
            )
    return result["outputs"]


def _read_history(client: httpx.Client, prompt_id: str) -> dict | None:
    return _read_json(client.get(f"/history/{prompt_id}")).get(prompt_id)


@contextmanager
def _connect() -> Iterator[httpx.Client]:
    """Open a client that reports connection problems as a ComfyUIError."""
    try:
        with httpx.Client(base_url=COMFYUI_URL, timeout=60) as client:
            yield client
    except httpx.ConnectError as error:
        raise ComfyUIError(
            f"cannot reach ComfyUI at {COMFYUI_URL}, is it running?"
        ) from error
    except httpx.HTTPError as error:
        raise ComfyUIError(
            f"ComfyUI connection problem ({type(error).__name__})"
        ) from error


def _read_json(response: httpx.Response) -> dict:
    if response.is_error:
        raise ComfyUIError(f"ComfyUI error {response.status_code}: {response.text}")
    return response.json()


def _clean_up(client: httpx.Client, prompt_id: str) -> None:
    """Remove a job and its files from ComfyUI. Problems are only logged."""
    try:
        _stop(client, prompt_id)
        # There is no history if the job was stopped before it started
        result = _read_history(client, prompt_id) or {"outputs": {}}
        client.post("/history", json={"delete": [prompt_id]}).raise_for_status()
    except (ComfyUIError, httpx.HTTPError) as error:
        logger.warning(f"Could not remove job {prompt_id} from ComfyUI: {error}")
        return

    for output in result["outputs"].values():
        for file in output.get("images", []):
            # LoadVideo also lists the file it read, which the job didn't create
            if file["type"] != "input":
                _remove_file(file)


def _stop(client: httpx.Client, prompt_id: str) -> None:
    """Cancel a job that is still waiting or running, and wait until it is gone."""
    if not _is_queued(client, prompt_id):
        return

    logger.info("Stopping the job in ComfyUI")
    client.post(f"/api/jobs/{prompt_id}/cancel").raise_for_status()
    deadline = time.monotonic() + STOP_TIMEOUT_SECONDS
    while _is_queued(client, prompt_id):
        if time.monotonic() > deadline:
            raise ComfyUIError(f"it did not stop within {STOP_TIMEOUT_SECONDS} seconds")
        time.sleep(POLL_INTERVAL_SECONDS)


def _is_queued(client: httpx.Client, prompt_id: str) -> bool:
    queue = _read_json(client.get("/queue"))
    jobs = queue["queue_running"] + queue["queue_pending"]
    return any(job[1] == prompt_id for job in jobs)


def _remove_file(file: dict) -> None:
    """Delete a file that ComfyUI stored. Problems are only logged."""
    is_temp = file["type"] == "temp"
    folder = COMFYUI_TEMP_DIR if is_temp else COMFYUI_OUTPUT_DIR
    if folder:
        # ComfyUI's API can't delete files, so do it on disk
        try:
            _delete_file(Path(folder) / file["subfolder"] / file["filename"])
        except OSError as error:
            logger.warning(f"Could not delete {file['filename']} from ComfyUI: {error}")
    else:
        setting = "COMFYUI_TEMP_DIR" if is_temp else "COMFYUI_OUTPUT_DIR"
        until = " until it restarts" if is_temp else ""
        logger.warning(
            f"ComfyUI keeps a copy of {file['filename']}{until}. "
            f"Set {setting} to delete it automatically"
        )
        if not is_temp:
            return
    _hide_asset(file.get("id"))


def _delete_file(path: Path, attempts: int = 20) -> None:
    """Delete a file, waiting up to 10 seconds if ComfyUI is still using it."""
    for attempt in range(1, attempts + 1):
        try:
            path.unlink()
            return
        except PermissionError:
            if attempt == attempts:
                raise
            time.sleep(0.5)


def _hide_asset(asset_id: str | None) -> None:
    """Remove a file from ComfyUI's Assets panel. This doesn't delete the file."""
    # There is no ID if ComfyUI runs without assets
    if not asset_id:
        return
    try:
        with _connect() as client:
            client.delete(f"/api/assets/{asset_id}").raise_for_status()
    except ComfyUIError as error:
        logger.warning(f"Could not remove an asset from ComfyUI's panel: {error}")
