import os
import base64

import av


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


def join_videos(video_paths, output_path):
    """Join videos made with the same settings, without encoding them again."""
    with av.open(output_path, "w") as output:
        output_stream = None
        offset = 0
        for path in video_paths:
            with av.open(path) as video:
                stream = video.streams.video[0]
                if output_stream is None:
                    output_stream = output.add_stream_from_template(stream)
                end = offset
                for packet in video.demux(stream):
                    # The last packet is an empty end marker
                    if packet.dts is None:
                        continue
                    packet.pts += offset
                    packet.dts += offset
                    end = max(end, packet.pts + packet.duration)
                    packet.stream = output_stream
                    output.mux(packet)
                offset = end
