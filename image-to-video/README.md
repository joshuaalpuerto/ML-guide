# Image to Video Generator

This project allows you to generate a video from a given plot or sentence. You only describe the plot: an LLM works out the details of the image and the scenes, then a backend creates the image and generates the video from it. By default everything runs on your own computer with [ComfyUI](https://www.comfy.org).

Each step uses its own kind of model, so any of them can be swapped without changing the others:

| Step | Kind of model | What it does |
|------|---------------|--------------|
| Prompt expansion | Text generation (LLM) | Turns your short plot into a detailed image description and timed scenes |
| Scene image | Text to image | Draws the image from the description |
| Changes during the review (optional) | Text generation or image editing | Applies your change to the image |
| Video | Image to video | Animates the image by following the timed scenes |

Choose between your own computer and paid services with `BACKEND` in `.env`:

| | `comfyui` (default) | `api` |
|---|---|---|
| Service | Your own [ComfyUI](https://www.comfy.org) server | [Fireworks.ai](https://fireworks.ai) for text, [Black Forest Labs](https://bfl.ai) (BFL) for the rest |
| Cost | Free | Paid, see [Settings and Cost](#settings-and-cost) |
| API keys | None | `FIREWORKS_API_KEY` and `BFL_API_KEY` |
| Sound | No | Yes |
| Video length | 5 to 50 seconds | 5 to 20 seconds |
| Images per video | 1 | 1 or 2 |
| Editing an image | Draws it again from a changed description | Changes the image itself |

## Project Structure
| Path | What it does |
|------|--------------|
| `image_to_video/main.py` | The steps of a run, and the command line arguments |
| `image_to_video/config.py` | All settings |
| `image_to_video/model.py` | The choice of services |
| `image_to_video/prompts.py` | The instructions for the LLM and the video model |
| `image_to_video/backends/base.py` | What every backend must offer |
| `image_to_video/backends/bfl.py` | The BFL backend |
| `image_to_video/backends/fireworks.py` | The Fireworks backend, for text |
| `image_to_video/backends/comfyui/` | The ComfyUI backend and its workflows |

To add a backend, write a class based on `Backend` or `TextBackend`, then add its name to `BackendName` in `config.py` and the class in `model.py`.

## Poetry Installation

This project uses [Poetry](https://python-poetry.org/) for dependency management. If you don't have Poetry installed, follow these steps:

1. **Install Poetry**
   - Run the following command:
     ```bash
     pipx install poetry
     ```
   - After installation, ensure `poetry` is in your PATH. You may need to restart your terminal or follow the instructions provided by the installer.

2. **Verify Installation**
   - Run:
     ```bash
     poetry --version
     ```

## Workflow
1. **Storyboard:**
   - You provide a plot or sentence.
   - The LLM first writes a detailed image description: the subject, clothing, pose, setting, light, camera and style. It keeps what your plot says and fills in the rest.
   - Then it writes the timed scenes, based on that description. Each scene has one small movement, everyone stays in the picture and the camera stays still, unless your plot says otherwise. Video models can lose or replace people who fall or leave the picture.
   - Your plot can be short. Anything you do mention, such as a color, is kept.
   - Descriptions are about 90 to 130 words on purpose, because image models can forget or duplicate things in longer texts.

2. **Scene Images:**
   - One or two images set the look of the video. Choose with `image_count` in `main.py`:

   | `image_count` | Images | How the video uses them |
   |---------------|--------|-------------------------|
   | `1` (default) | The character already in the setting | It is the exact first frame |
   | `2` (`api` only) | The character and the environment separately | The video model combines them, for more control over a complex setting |

3. **Review:**
   - The script pauses, shows the image(s) and the timed scenes, and asks what to do before it pays for a video. You can repeat this as often as you like.

   | Answer | What happens |
   |--------|--------------|
   | `y` | Make the video from the current image(s) |
   | `r` | Generate a new image from the same prompt |
   | `e` | Change the current image: you describe the change, for example "put his hood down". See below |
   | `n` | Stop without making a video |

   - After `e`, the LLM also updates the plot and the timed scenes to match the new image, so that the video doesn't follow the old one. They are shown again, so check them before you answer `y`.
   - What `e` does depends on the backend. The script always shows you the prompt it used.
     - `comfyui`: the LLM puts your change into the image description, and the image is created again with the same seed. It stays similar, but other details can change too. A later `r` keeps your change.
     - `api`: the LLM turns your change into a detailed instruction, and BFL changes only that part of the image. A later `r` starts again without your change.
   - After each change, a line starting with `>>> DONE` or `>>> FAILED` tells you what happened. If a change fails, your current image is unchanged.
   - Every version is kept (`1.jpg`, `1-v2.jpg`, `1-v3.jpg`). `reviews.jsonl` records your answers, the prompts used and the results.

4. **Video:**
   - The image and the timed scenes are sent to the video model. The image sets the look and the scenes drive the action.
   - Video models are made for short clips, so with `comfyui` anything over 5 seconds is made as several clips. Each clip continues from the end of the one before, and the script joins them. The movement can change a little at a join.
   - With `api`, it is always one continuous video.
   - BFL requests are asynchronous: the script submits a request, polls until the result is ready, then downloads it.

## Pre-requisites
To run this project, ensure you have the following installed:

1. **Python 3.11**
   - The project requires Python 3.11 or newer.

2. **Fireworks.ai Account** (for `BACKEND=api`)
   - Create an account at [Fireworks.ai](https://fireworks.ai) if you don't already have one, and set `FIREWORKS_API_KEY`.

3. **ComfyUI** (for `BACKEND=comfyui`)
   - It must be running before you start, with a text generation, a text to image and an image to video model installed.
   - Each [workflow](#comfyui-workflows) names the model files it loads. Put them in the matching ComfyUI folders:

   | Part | ComfyUI folder |
   |------|----------------|
   | Main image or video model | `diffusion_models` |
   | Text generation model, and the text encoders of the image and video models | `text_encoders` |
   | VAE, which turns the model's output into pixels | `vae` |
   | LoRAs, small add-ons such as speed-ups | `loras` |

   - Use the VAE and text encoder made for your model. Those of a related model or version may not work.
   - If ComfyUI isn't at `http://127.0.0.1:8188`, set `COMFYUI_URL`.
   - Every model has its own license, and some only allow non-commercial use. Read it before you publish anything made with it.

4. **Black Forest Labs Account** (for `BACKEND=api`)
   - Create an account at [Black Forest Labs](https://bfl.ai) and set `BFL_API_KEY`.

## ComfyUI Workflows
| Workflow | What the script fills in |
|----------|--------------------------|
| [`text_generation.json`](image_to_video/backends/comfyui/workflows/text_generation.json) | Prompt, temperature and seed |
| [`text_to_image.json`](image_to_video/backends/comfyui/workflows/text_to_image.json) | Prompt and seed |
| [`image_to_video.json`](image_to_video/backends/comfyui/workflows/image_to_video.json) | Prompt, start image and number of frames |

For the second clip onwards, the script changes its copy of `image_to_video.json` to start from the end of the previous clip instead of an image. The file itself doesn't change, and every clip uses the same settings.

The script queues the workflow and downloads the result, then removes it from ComfyUI, so that the run's own folder is the only place that keeps it. This also happens if the job fails, takes too long or you press Ctrl+C, which cancels the job first.

- **Images, start images and earlier clips** go to ComfyUI's temp folder. Set `COMFYUI_TEMP_DIR` to that folder (usually `ComfyUI/temp` in the installation) and the script deletes each one after using it. Without it, they stay until ComfyUI restarts. The images contain the prompt.
- **Videos** go to its output folder. Set `COMFYUI_OUTPUT_DIR` to that folder and the script deletes each one once it is downloaded. Without it, ComfyUI keeps a copy.
- If a folder is not set, the script logs a warning for each file that stays.
- The job is also removed from ComfyUI's history, and the deleted files from its Assets panel.

ComfyUI's own log files stay, because it writes to them while it runs. They normally contain timings and model names, not prompts. Its database also keeps the names of deleted files.

The image and video workflows use speed-up LoRAs, so that they need only a few steps:

- Without its LoRA, a workflow needs many more steps and usually a higher `cfg`, or the results are blurry.
- A negative prompt only has an effect with a `cfg` above 1.
- Some video models come as two files, one for the first (high noise) steps and one for the last (low noise) steps. Keep each LoRA with its own model.
- Local image and video models need a lot of VRAM and RAM, so close other large apps.

To use another model or workflow, export it from ComfyUI in API format and replace the file. If the node IDs differ, update the `*_NODE` settings in `image_to_video/backends/comfyui/backend.py`. End an image workflow with `PreviewImage`, because `SaveImage` writes to the output folder. A video workflow needs a `LoadImage` node connected to its start image. Keep the image and video sizes the same (1280x704), or the image is cropped.

## Settings and Cost
`BACKEND` is set in `.env`. The other settings are in `image_to_video/config.py`:

| Setting | Default | Options |
|---------|---------|---------|
| `DEFAULT_SECONDS` | `5` | Length when `--seconds` is not given |
| `BFL_VIDEO_RESOLUTION` | `hd` | `hd`, `fhd`, `qhd`, `uhd` |
| `BFL_VIDEO_MODE` | `quality` | `quality`, `fast` |

Everything made with ComfyUI is free. Fireworks bills the text it writes. BFL bills each scene image, each edit during the review and each second of video. The video is usually most of the cost, and it costs more at a higher resolution or in `quality` mode. Check [BFL pricing](https://bfl.ai/pricing) for current rates.

## Limits
- **Video length:** 5 to 50 seconds with ComfyUI and 5 to 20 seconds with BFL.
- **Long ComfyUI videos:** small changes add up from clip to clip, so the character, colors and details can drift. Check a shorter video first.
- **Scenes:** there is one scene for every 5 seconds, and at least two.

## Usage
1. Clone the repository and navigate to the project directory:
   ```bash
   git clone <repository_url>
   cd <repository_directory>
   ```

2. Install dependencies using Poetry:
   ```bash
   poetry install
   ```

3. Create your `.env` file, then add your API keys to it:
   ```bash
   cp .env.sample .env
   ```

   | Variable | Used for |
   |----------|----------|
   | `BACKEND` | Choosing `comfyui` or `api`. Optional, defaults to `comfyui` |
   | `FIREWORKS_API_KEY` | Writing the text with `BACKEND=api` |
   | `BFL_API_KEY` | Images, edits and video with `BACKEND=api` |
   | `COMFYUI_URL` | Finding ComfyUI. Optional, defaults to `http://127.0.0.1:8188` |
   | `COMFYUI_OUTPUT_DIR` | Deleting videos from ComfyUI after the download. Optional |
   | `COMFYUI_TEMP_DIR` | Deleting images and start images from ComfyUI after use. Optional |

4. Run it with your plot in quotes:
   ```bash
   poetry run python -m image_to_video.main "A lone lighthouse keeper in a yellow raincoat climbs a rocky path to a lighthouse at dusk as a storm rolls in over the sea"
   ```

   Fireworks and BFL requests are billed, see [Settings and Cost](#settings-and-cost). To change the number of images, edit `image_count` at the bottom of `image_to_video/main.py`.

   Arguments:

   | Argument | Default | What it does |
   |----------|---------|--------------|
   | `plot` | Required | What happens in the video, in quotes |
   | `--seconds` | `5` | Length of the video: 5 to 50 with `comfyui`, 5 to 20 with `api` |
   | `--help` | | Shows the arguments and the limits of your backend |

   For example, for a 20-second video:
   ```bash
   poetry run python -m image_to_video.main "A small red fox explores a snowy forest at sunrise" --seconds 20
   ```

5. The images and the video (`sample-video.mp4`) are saved in `image_to_video/assets/<thread_id>/`. The `thread_id` is a random 4-digit number printed at the start of the run.

## Troubleshooting
- `Clip 3 of 4 was not created`: the clips that were finished are kept in the run's folder as `clip-1.mp4`, `clip-2.mp4` and so on.
- Verify your Fireworks.ai and Black Forest Labs API credentials are correctly configured in the `.env` file.
- To see what happened in a run, open `run.log` in its `image_to_video/assets/<thread_id>/` folder.
- `cannot reach ComfyUI`: start ComfyUI, or set `COMFYUI_URL` if it uses another address.
- `ComfyUI error 400`: ComfyUI rejected the workflow, usually because a model is missing. The message names the node and the value.
- `rejected by BFL's content filter`: BFL refused the prompt, an image or the video, and gives the reason in brackets. For example, naming copyrighted characters gives `Protected Content`, so use an original character.
- `BFL API error 402`: your BFL account is out of credits.
- `The LLM did not return 4 scenes`: the run stopped before creating anything. Run it again.

## License
This project is licensed under the MIT License. See the `LICENSE` file for details.
