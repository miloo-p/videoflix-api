from rest_framework.generics import ListAPIView

from video_app.models import Video

from .serializers import VideoSerializer


class VideoListView(ListAPIView):
    """Lists all videos, newest first."""

    queryset = Video.objects.order_by("-created_at")
    serializer_class = VideoSerializer
