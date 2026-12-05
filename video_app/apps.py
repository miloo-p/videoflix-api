from django.apps import AppConfig


class VideoAppConfig(AppConfig):
    """Config of the video app, loads the signals on startup."""

    name = "video_app"

    def ready(self):
        """Registers the signal receivers."""
        from . import signals  # noqa: F401
