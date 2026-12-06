import subprocess
from pathlib import Path

from django.conf import settings

from .models import Video

RESOLUTIONS = {"480p": 480, "720p": 720, "1080p": 1080}


def convert_video(video_id):
    """Converts the uploaded video to HLS and creates a thumbnail."""
    video = Video.objects.get(pk=video_id)
    for name, height in RESOLUTIONS.items():
        convert_to_hls(video, name, height)
    create_thumbnail(video)


def convert_to_hls(video, name, height):
    """Writes index.m3u8 and numbered .ts segments for one resolution."""
    output_dir = Path(settings.MEDIA_ROOT) / "hls" / str(video.id) / name
    output_dir.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-i",
        video.video_file.path,
        "-vf",
        f"scale=-2:{height}",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        "-f",
        "hls",
        "-hls_time",
        "10",
        "-hls_playlist_type",
        "vod",
        "-hls_segment_filename",
        str(output_dir / "%03d.ts"),
        str(output_dir / "index.m3u8"),
    ]
    subprocess.run(command, check=True)


def create_thumbnail(video):
    """Saves one frame from second 1 as thumbnail and stores it on the video."""
    name = f"thumbnails/{video.id}.jpg"
    output_path = Path(settings.MEDIA_ROOT) / name
    output_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-ss",
        "1",
        "-i",
        video.video_file.path,
        "-frames:v",
        "1",
        str(output_path),
    ]
    subprocess.run(command, check=True)
    video.thumbnail.name = name
    video.save(update_fields=["thumbnail"])


CONTENT_TYPES = {".m3u8": "application/vnd.apple.mpegurl", ".ts": "video/MP2T"}


def get_hls_file(movie_id, resolution, filename):
    """Returns (path, content type) of an existing HLS file, or None for anything else."""
    suffix = Path(filename).suffix
    if resolution not in RESOLUTIONS or suffix not in CONTENT_TYPES:
        return None
    path = Path(settings.MEDIA_ROOT) / "hls" / str(movie_id) / resolution / filename
    if not path.is_file():
        return None
    return path, CONTENT_TYPES[suffix]
