from rest_framework import serializers

from video_app.models import Video


class VideoSerializer(serializers.ModelSerializer):
    """Video metadata for the list, with an absolute thumbnail URL."""

    thumbnail_url = serializers.SerializerMethodField()

    class Meta:
        model = Video
        fields = ["id", "created_at", "title", "description", "thumbnail_url", "category"]

    def get_thumbnail_url(self, obj):
        """Returns the absolute thumbnail URL, or None while the video is still converting."""
        if not obj.thumbnail:
            return None
        return self.context["request"].build_absolute_uri(obj.thumbnail.url)
