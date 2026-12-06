from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404
from rest_framework.generics import ListAPIView
from rest_framework.views import APIView

from video_app.models import Video
from video_app.utils import get_hls_file

from .serializers import VideoSerializer


class VideoListView(ListAPIView):
    """Lists all videos, newest first."""

    queryset = Video.objects.order_by("-created_at")
    serializer_class = VideoSerializer


class HlsFileView(APIView):
    """Serves the HLS manifest and the .ts segments of one resolution."""

    def get(self, request, movie_id, resolution, segment):
        """Returns the requested file, or 404 if the video or file does not exist."""
        get_object_or_404(Video, pk=movie_id)
        hls_file = get_hls_file(movie_id, resolution, segment)
        if hls_file is None:
            raise Http404
        path, content_type = hls_file
        return FileResponse(open(path, "rb"), content_type=content_type)
