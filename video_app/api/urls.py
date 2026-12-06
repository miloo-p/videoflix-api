from django.urls import path

from .views import HlsFileView, VideoListView

urlpatterns = [
    path("video/", VideoListView.as_view(), name="video_list"),
    path(
        "video/<int:movie_id>/<str:resolution>/<str:segment>",
        HlsFileView.as_view(),
        name="video_file",
    ),
    path("video/<int:movie_id>/<str:resolution>/<str:segment>/", HlsFileView.as_view()),
]
