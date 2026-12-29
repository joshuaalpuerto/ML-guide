# Image to Video Generator

This project allows you to generate a video from a given plot or sentence. An LLM hosted on [Fireworks.ai](https://fireworks.ai) turns the plot into a storyboard, then [Black Forest Labs](https://bfl.ai) (BFL) creates one or two images to set the scene and generates the video, with sound, from them.

| Step | Service | Model | Endpoint |
|------|---------|-------|----------|
| Storyboard | Fireworks.ai | `glm-5p3-flash-ultrafast` | Fireworks Python SDK |
| Scene images | Black Forest Labs | FLUX.2 [pro] | `https://api.bfl.ai/v1/flux-2-pro` |
| Video | Black Forest Labs | FLUX 3.1 Video | `https://api.bfl.ai/v1/flux-3.1-video` |

The models and the BFL endpoints are set at the top of [`image_to_video/model.py`](image_to_video/model.py).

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
   - The LLM writes the image prompts and a list of timed scenes describing what happens.

2. **Scene Images:**
   - One or two images set the look of the video. Choose with `image_count` in `main.py`:

   | `image_count` | Images | How the video uses them |
   |---------------|--------|-------------------------|
   | `1` (default) | The character already in the setting | It is the exact first frame |
   | `2` | The character and the environment separately | The video model combines them, for more control over a complex setting |

3. **Review:**
   - The script pauses, shows the image(s) and the timed scenes, and asks what to do before it pays for a video. You can repeat this as often as you like.

   | Answer | What happens |
   |--------|--------------|
   | `y` | Make the video from the current image(s) |
   | `r` | Generate a new image from the same prompt |
   | `e` | Edit the current image: you describe the change, for example "put his hood down". The LLM turns it into a detailed instruction first, and the script shows you what was sent |
   | `n` | Stop without making a video |

   - After each change, a line starting with `>>> DONE` or `>>> FAILED` tells you what happened. If a change fails, your current image is unchanged.
   - Every version is kept (`1.jpg`, `1-v2.jpg`, `1-v3.jpg`). `reviews.jsonl` records your answers, the prompts used and the results.

4. **Video:**
   - The images and the timed scenes are sent to FLUX 3.1 Video, which generates the motion and sound. The images set the look and the scenes drive the action.
   - BFL requests are asynchronous: the script submits a request, polls until the result is ready, then downloads it.

## Pre-requisites
To run this project, ensure you have the following installed:

1. **Python 3.11**
   - The project requires Python 3.11 or newer.

2. **Fireworks.ai Account**
   - Used for the LLM that writes the storyboard. Create an account at [Fireworks.ai](https://fireworks.ai) if you don't already have one, and set `FIREWORKS_API_KEY`.

3. **Black Forest Labs Account**
   - Used for image and video generation. Create an account at [Black Forest Labs](https://bfl.ai) and set `BFL_API_KEY`.

## Settings and Cost
The video settings are at the top of `image_to_video/model.py`:

| Setting | Default | Options |
|---------|---------|---------|
| `VIDEO_SECONDS` | `20` | 5 to 20, in whole seconds |
| `VIDEO_RESOLUTION` | `hd` | `hd`, `fhd`, `qhd`, `uhd` |
| `VIDEO_MODE` | `quality` | `quality`, `fast` |
| `VIDEO_ASPECT_RATIO` | `1:1` | Keep it in line with the image size in `generate_image` |

Approximate BFL list prices for 20 seconds at `hd`, as of December 2026. Check [BFL pricing](https://bfl.ai/pricing) for current rates.

| | `quality` | `fast` |
|---|-----------|--------|
| 1 image | $2.40 | $2.00 |
| 2 images | $2.60 | $2.20 |

Each scene image adds about $0.03, and each edit during the review about $0.045. Video is billed per second, so 10 seconds costs half as much. Higher resolutions cost more.

## Limits
- **Video length:** 20 seconds is the BFL limit per request. A longer film needs several videos joined together, which this project doesn't do.
- **Scenes:** set `scene_count` so that each scene gets about 3 to 4 seconds. Shorter scenes may feel rushed.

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
   | `FIREWORKS_API_KEY` | Writing the storyboard |
   | `BFL_API_KEY` | Generating the images and the video |

4. Run it with your plot in quotes:
   ```bash
   poetry run python -m image_to_video.main "A lone lighthouse keeper in a yellow raincoat climbs a rocky path to a lighthouse at dusk as a storm rolls in over the sea"
   ```

   Each run is billed, see [Settings and Cost](#settings-and-cost). To change the number of images or scenes, edit `image_count` and `scene_count` at the bottom of `image_to_video/main.py`.

5. The images and the video (`sample-video.mp4`) are saved in `image_to_video/assets/<thread_id>/`. The `thread_id` is a random 4-digit number printed at the start of the run.

## Troubleshooting
- Verify your Fireworks.ai and Black Forest Labs API credentials are correctly configured in the `.env` file.
- To see what happened in a run, open `run.log` in its `image_to_video/assets/<thread_id>/` folder.
- `rejected by BFL's content filter`: BFL refused the prompt, an image or the video, and gives the reason in brackets. For example, naming copyrighted characters gives `Protected Content`, so use an original character.
- `BFL API error 402`: your BFL account is out of credits.
- `The LLM did not return a usable storyboard`: the run stopped before generating anything on BFL. Run it again.

## License
This project is licensed under the MIT License. See the `LICENSE` file for details.
