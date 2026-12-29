import os
import base64


def get_file_relative_location(file_name, thread_id):
    # Get the directory of the current script
    script_dir = os.path.dirname(os.path.abspath(__file__))

    # Define the folder structure relative to the script's location
    folder_path = os.path.join(script_dir, "assets", thread_id)

    # Ensure the folder exists
    os.makedirs(folder_path, exist_ok=True)

    # Create the full file path
    return os.path.join(folder_path, file_name)


# Helper function to encode the image
def encode_image(image_path):
    with open(image_path, "rb") as image_file:
        return base64.b64encode(image_file.read()).decode("utf-8")
