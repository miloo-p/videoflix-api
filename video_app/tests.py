"""Tests for the video app: model, admin, RQ job, FFmpeg conversion, video list and HLS files."""

import shutil
import subprocess
import tempfile
from contextlib import suppress
from pathlib import Path
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.core.signals import request_finished
from django.db import close_old_connections
from django.test import TestCase, override_settings
from rest_framework import status
from rest_framework.test import APITestCase
from rest_framework_simplejwt.tokens import AccessToken, RefreshToken
from rq.queue import Queue

from video_app.models import Video
from video_app.utils import convert_video


def create_video(**changes):
    """Create a video with default values, optionally with changed fields."""
    data = {
        "title": "Movie Title",
        "description": "Movie Description",
        "category": "Drama",
        "video_file": "videos/movie.mp4",
    }
    return Video.objects.create(**{**data, **changes})


@patch.object(Queue, "enqueue_call")
class VideoModelTests(TestCase):
    """Video model: fields from the API doc (line 237) plus the uploaded file."""

    def test_str_returns_title(self, mock_enqueue):
        """str(video) returns the title."""
        self.assertEqual(str(create_video()), "Movie Title")

    def test_stores_doc_fields(self, mock_enqueue):
        """The doc fields and the file name are saved."""
        video = Video.objects.get(pk=create_video().pk)
        self.assertEqual(video.description, "Movie Description")
        self.assertEqual(video.category, "Drama")
        self.assertEqual(video.video_file.name, "videos/movie.mp4")

    def test_created_at_is_set_automatically(self, mock_enqueue):
        """created_at is set on create."""
        self.assertIsNotNone(create_video().created_at)

    def test_thumbnail_may_be_empty_until_conversion(self, mock_enqueue):
        """A video is valid without thumbnail."""
        video = create_video()
        self.assertFalse(video.thumbnail)
        video.full_clean()


@patch.object(Queue, "enqueue_call")
class VideoAdminTests(TestCase):
    """Videos are uploaded through the Django admin."""

    def test_video_is_registered_with_title_in_list_display(self, mock_enqueue):
        """Video is registered in the admin and lists the title."""
        self.assertTrue(admin.site.is_registered(Video))
        self.assertIn("title", admin.site._registry[Video].list_display)

    def test_admin_add_page_loads(self, mock_enqueue):
        """The admin add page opens for a superuser."""
        user = get_user_model().objects.create_superuser(
            username="admin", email="admin@example.com", password="Sicher-12345!"
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get("/admin/video_app/video/add/").status_code, 200)


@patch.object(Queue, "enqueue_call")
class ConvertJobTests(TestCase):
    """A new video starts exactly one RQ job for the conversion; Redis is replaced by a mock."""

    def create_and_commit(self, **changes):
        """Create a video and run the on_commit callbacks."""
        with self.captureOnCommitCallbacks(execute=True):
            return create_video(**changes)

    def job_parts(self, mock_enqueue):
        """Return the job function and its arguments from the mocked enqueue call."""
        call = mock_enqueue.call_args
        func = call.kwargs.get("func", call.args[0] if call.args else None)
        job_args = list(call.kwargs.get("args") or []) + list((call.kwargs.get("kwargs") or {}).values())
        return func, job_args

    def test_creating_a_video_enqueues_exactly_one_job(self, mock_enqueue):
        """A new video enqueues one job."""
        self.create_and_commit()
        self.assertEqual(mock_enqueue.call_count, 1)

    def test_job_gets_the_video_id(self, mock_enqueue):
        """The job receives the id of the video."""
        video = self.create_and_commit()
        func, job_args = self.job_parts(mock_enqueue)
        self.assertIn(video.id, job_args)

    def test_job_function_lives_in_video_app(self, mock_enqueue):
        """The job function comes from video_app."""
        self.create_and_commit()
        func, job_args = self.job_parts(mock_enqueue)
        path = func if isinstance(func, str) else f"{func.__module__}.{func.__name__}"
        self.assertTrue(path.startswith("video_app."), f"job function is {path}")

    def test_updating_a_video_enqueues_no_new_job(self, mock_enqueue):
        """Saving an existing video enqueues nothing."""
        video = self.create_and_commit()
        mock_enqueue.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            video.title = "New Title"
            video.save()
        mock_enqueue.assert_not_called()


RESOLUTIONS = {"480p": 480, "720p": 720, "1080p": 1080}


def normalize(value):
    """Return a path as string with forward slashes, for Windows and Linux."""
    return str(value).replace("\\", "/")


@patch("subprocess.run")
@patch.object(Queue, "enqueue_call")
class ConvertVideoTests(TestCase):
    """convert_video(video_id): FFmpeg is replaced by a mock, files go to a temporary MEDIA_ROOT."""

    def setUp(self):
        """Use a temporary MEDIA_ROOT and create a video."""
        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        settings_override = override_settings(MEDIA_ROOT=self.media_root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.video = create_video()
        self.input_path = normalize(Path(self.media_root) / "videos" / "movie.mp4")

    def media(self, *parts):
        """Return a normalized path inside the temporary MEDIA_ROOT."""
        return normalize(Path(self.media_root, *parts))

    def commands(self, mock_run):
        """Return all mocked FFmpeg commands with normalized paths."""
        return [[normalize(arg) for arg in call.args[0]] for call in mock_run.call_args_list]

    def command_with(self, mock_run, needle):
        """Return the first FFmpeg command that contains the given argument."""
        matches = [cmd for cmd in self.commands(mock_run) if needle in cmd]
        self.assertTrue(matches, f"no ffmpeg command writes {needle}")
        return matches[0]

    def assert_option(self, cmd, option, allowed):
        """Assert that an option is present and its value is allowed."""
        self.assertIn(option, cmd, f"{option} missing")
        self.assertIn(cmd[cmd.index(option) + 1], allowed)

    def test_runs_ffmpeg_as_argument_list_with_check(self, mock_enqueue, mock_run):
        """FFmpeg runs as argument list with check=True and without shell."""
        convert_video(self.video.id)
        self.assertTrue(mock_run.called)
        for call in mock_run.call_args_list:
            self.assertIsInstance(call.args[0], list)
            self.assertEqual(call.args[0][0], "ffmpeg")
            self.assertIs(call.kwargs.get("check"), True)
            self.assertFalse(call.kwargs.get("shell", False))

    def test_creates_hls_playlist_per_resolution(self, mock_enqueue, mock_run):
        """Each resolution gets its own playlist with the matching scale filter."""
        convert_video(self.video.id)
        for name, height in RESOLUTIONS.items():
            with self.subTest(resolution=name):
                cmd = self.command_with(mock_run, self.media("hls", str(self.video.id), name, "index.m3u8"))
                self.assert_option(cmd, "-i", [self.input_path])
                self.assertTrue(any(f"scale=-2:{height}" in arg for arg in cmd), "scale filter missing")

    def test_segments_are_numbered_ts_files_in_resolution_folder(self, mock_enqueue, mock_run):
        """Segments are written as numbered .ts files next to the playlist."""
        convert_video(self.video.id)
        for name in RESOLUTIONS:
            with self.subTest(resolution=name):
                cmd = self.command_with(mock_run, self.media("hls", str(self.video.id), name, "index.m3u8"))
                self.assert_option(cmd, "-hls_segment_filename", [self.media("hls", str(self.video.id), name, "%03d.ts")])

    def test_playlist_keeps_all_segments(self, mock_enqueue, mock_run):
        """The playlist lists all segments, not only the last five."""
        convert_video(self.video.id)
        for name in RESOLUTIONS:
            with self.subTest(resolution=name):
                cmd = self.command_with(mock_run, self.media("hls", str(self.video.id), name, "index.m3u8"))
                keeps_all = "-hls_playlist_type" in cmd or "-hls_list_size" in cmd
                self.assertTrue(keeps_all, "playlist would only list the last 5 segments")
                if "-hls_list_size" in cmd:
                    self.assert_option(cmd, "-hls_list_size", ["0"])
                if "-hls_playlist_type" in cmd:
                    self.assert_option(cmd, "-hls_playlist_type", ["vod"])

    def test_creates_output_folders(self, mock_enqueue, mock_run):
        """The HLS and thumbnail folders are created."""
        convert_video(self.video.id)
        for name in RESOLUTIONS:
            self.assertTrue(Path(self.media_root, "hls", str(self.video.id), name).is_dir(), f"{name} folder missing")
        self.assertTrue(Path(self.media_root, "thumbnails").is_dir(), "thumbnails folder missing")

    def test_creates_thumbnail_from_second_one(self, mock_enqueue, mock_run):
        """The thumbnail is one frame taken at second one."""
        convert_video(self.video.id)
        cmd = self.command_with(mock_run, self.media("thumbnails", f"{self.video.id}.jpg"))
        self.assert_option(cmd, "-i", [self.input_path])
        self.assert_option(cmd, "-ss", ["1", "00:00:01", "1.0"])
        frames_option = "-frames:v" if "-frames:v" in cmd else "-vframes"
        self.assert_option(cmd, frames_option, ["1"])

    def test_sets_thumbnail_field(self, mock_enqueue, mock_run):
        """After the conversion the thumbnail field is set."""
        convert_video(self.video.id)
        self.video.refresh_from_db()
        self.assertEqual(self.video.thumbnail.name, f"thumbnails/{self.video.id}.jpg")

    def test_ffmpeg_error_leaves_thumbnail_empty(self, mock_enqueue, mock_run):
        """If FFmpeg fails, the thumbnail field stays empty."""
        mock_run.side_effect = subprocess.CalledProcessError(1, "ffmpeg")
        with suppress(subprocess.CalledProcessError):
            convert_video(self.video.id)
        self.video.refresh_from_db()
        self.assertFalse(self.video.thumbnail)

    def test_failed_thumbnail_command_leaves_field_empty(self, mock_enqueue, mock_run):
        """If only the thumbnail command fails, the field stays empty."""
        def fail_on_thumbnail(command, **kwargs):
            """Raise an FFmpeg error for the thumbnail command only."""
            if any(normalize(arg).endswith(".jpg") for arg in command):
                raise subprocess.CalledProcessError(1, "ffmpeg")

        mock_run.side_effect = fail_on_thumbnail
        with suppress(subprocess.CalledProcessError):
            convert_video(self.video.id)
        self.video.refresh_from_db()
        self.assertFalse(self.video.thumbnail)


EMAIL = "max@example.com"
PASSWORD = "Sicher-12345!"
DOC_FIELDS = {"id", "created_at", "title", "description", "thumbnail_url", "category"}


@patch.object(Queue, "enqueue_call")
class VideoListTests(APITestCase):
    """GET /api/video/ (API doc line 237): JWT from the access_token cookie required."""

    url = "/api/video/"

    def setUp(self):
        """Create a user and a converted video."""
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASSWORD)
        with patch.object(Queue, "enqueue_call"):
            self.video = create_video(thumbnail="thumbnails/1.jpg")

    def login_with_cookie(self):
        """Set a valid access token cookie."""
        self.client.cookies["access_token"] = str(AccessToken.for_user(self.user))

    def get_list(self):
        """GET the video list."""
        return self.client.get(self.url)

    def test_without_cookie_returns_401(self, mock_enqueue):
        """Without cookie the list returns 401."""
        self.assertEqual(self.get_list().status_code, status.HTTP_401_UNAUTHORIZED)

    def test_invalid_cookie_returns_401(self, mock_enqueue):
        """An invalid cookie returns 401."""
        self.client.cookies["access_token"] = "not-a-token"
        self.assertEqual(self.get_list().status_code, status.HTTP_401_UNAUTHORIZED)

    def test_cookies_from_login_give_access(self, mock_enqueue):
        """The cookies set by login give access to the list."""
        self.client.post("/api/login/", {"email": EMAIL, "password": PASSWORD}, format="json")
        self.assertEqual(self.get_list().status_code, status.HTTP_200_OK)

    def test_returns_plain_list_with_exact_doc_fields(self, mock_enqueue):
        """The list is unpaginated and has exactly the doc fields."""
        self.login_with_cookie()
        response = self.get_list()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertIsInstance(response.data, list, "no pagination: the frontend expects a plain list")
        self.assertEqual(set(response.data[0]), DOC_FIELDS)

    def test_returns_video_values(self, mock_enqueue):
        """The list returns the saved values."""
        self.login_with_cookie()
        item = self.get_list().data[0]
        self.assertEqual(item["id"], self.video.id)
        self.assertEqual(item["title"], "Movie Title")
        self.assertEqual(item["description"], "Movie Description")
        self.assertEqual(item["category"], "Drama")
        self.assertTrue(item["created_at"])

    def test_thumbnail_url_is_absolute(self, mock_enqueue):
        """thumbnail_url is an absolute URL."""
        self.login_with_cookie()
        item = self.get_list().data[0]
        self.assertEqual(item["thumbnail_url"], "http://testserver/media/thumbnails/1.jpg")

    def test_video_without_thumbnail_does_not_break_the_list(self, mock_enqueue):
        """A video without thumbnail does not break the list."""
        unconverted = create_video(title="Still converting")
        self.login_with_cookie()
        response = self.get_list()
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        listed = [item for item in response.data if item["id"] == unconverted.id]
        if listed:
            self.assertIsNone(listed[0]["thumbnail_url"])

    def test_newest_video_comes_first(self, mock_enqueue):
        """Videos are sorted newest first."""
        newer = create_video(title="Newer", thumbnail="thumbnails/2.jpg")
        Video.objects.filter(pk=self.video.pk).update(created_at="2023-01-01T12:00:00Z")
        self.login_with_cookie()
        ids = [item["id"] for item in self.get_list().data]
        self.assertEqual(ids, [newer.id, self.video.id])


class StaleAccessCookieTests(APITestCase):
    """An expired access_token cookie must not block the public auth endpoints."""

    def setUp(self):
        """Create a user and set a broken access cookie."""
        self.user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASSWORD)
        self.client.cookies["access_token"] = "expired-or-broken"

    def test_logout_still_works(self):
        """Logout works with a broken access cookie."""
        self.client.cookies["refresh_token"] = str(RefreshToken.for_user(self.user))
        response = self.client.post("/api/logout/", {}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)

    def test_register_still_works(self):
        """Registration works with a broken access cookie."""
        body = {"email": "new@example.com", "password": PASSWORD, "confirmed_password": PASSWORD}
        response = self.client.post("/api/register/", body, format="json")
        self.assertEqual(response.status_code, status.HTTP_201_CREATED)

    def test_password_reset_still_works(self):
        """Password reset works with a broken access cookie."""
        response = self.client.post("/api/password_reset/", {"email": EMAIL}, format="json")
        self.assertEqual(response.status_code, status.HTTP_200_OK)


MANIFEST = b"#EXTM3U\n#EXT-X-PLAYLIST-TYPE:VOD\n#EXTINF:10.0,\n000.ts\n#EXT-X-ENDLIST\n"
SEGMENT = b"\x47fake-ts-bytes"


@patch.object(Queue, "enqueue_call")
class HlsFileTests(APITestCase):
    """GET manifest (API doc line 280) and segments (line 308) from MEDIA_ROOT/hls/<id>/<res>/."""

    def setUp(self):
        """Write a 480p playlist and segment to a temporary MEDIA_ROOT and log in."""
        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        settings_override = override_settings(MEDIA_ROOT=self.media_root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        with patch.object(Queue, "enqueue_call"):
            self.video = create_video()
        self.write(f"hls/{self.video.id}/480p/index.m3u8", MANIFEST)
        self.write(f"hls/{self.video.id}/480p/000.ts", SEGMENT)
        user = get_user_model().objects.create_user(username=EMAIL, email=EMAIL, password=PASSWORD)
        self.client.cookies["access_token"] = str(AccessToken.for_user(user))

    def write(self, relative_path, content):
        """Write a file below the temporary MEDIA_ROOT."""
        path = Path(self.media_root, relative_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)

    def fetch(self, url):
        """GET a URL and return response and body without closing the DB connection."""
        response = self.client.get(url)
        body = b"".join(response.streaming_content) if response.streaming else response.content
        request_finished.disconnect(close_old_connections)
        try:
            response.close()
        finally:
            request_finished.connect(close_old_connections)
        return response, body

    def base(self, video_id=None, resolution="480p"):
        """Return the HLS base URL of a video and resolution."""
        return f"/api/video/{video_id or self.video.id}/{resolution}/"

    def test_manifest_returns_file_with_hls_content_type(self, mock_enqueue):
        """The playlist is served with the HLS content type."""
        response, body = self.fetch(self.base() + "index.m3u8")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Content-Type"], "application/vnd.apple.mpegurl")
        self.assertEqual(body, MANIFEST)

    def test_segment_without_slash_as_requested_by_hls_js(self, mock_enqueue):
        """Segments are served without trailing slash, as hls.js requests them."""
        response, body = self.fetch(self.base() + "000.ts")
        self.assertEqual(response.status_code, status.HTTP_200_OK, "hls.js asks for 000.ts without slash")
        self.assertEqual(response["Content-Type"], "video/MP2T")
        self.assertEqual(body, SEGMENT)

    def test_segment_with_slash_as_in_api_doc(self, mock_enqueue):
        """Segments are served with trailing slash, as in the doc."""
        response, body = self.fetch(self.base() + "000.ts/")
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response["Content-Type"], "video/MP2T")
        self.assertEqual(body, SEGMENT)

    def test_without_cookie_returns_401(self, mock_enqueue):
        """Without cookie playlist and segment return 401."""
        self.client.cookies.clear()
        for name in ("index.m3u8", "000.ts"):
            with self.subTest(file=name):
                response, body = self.fetch(self.base() + name)
                self.assertEqual(response.status_code, status.HTTP_401_UNAUTHORIZED)

    def test_unknown_video_returns_404_even_if_files_exist(self, mock_enqueue):
        """Files of a non-existing video are not served."""
        self.write("hls/9999/480p/index.m3u8", MANIFEST)
        response, body = self.fetch(self.base(video_id=9999) + "index.m3u8")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_manifest_of_unconverted_resolution_returns_404(self, mock_enqueue):
        """A missing resolution returns 404."""
        response, body = self.fetch(self.base(resolution="720p") + "index.m3u8")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_missing_segment_returns_404(self, mock_enqueue):
        """A missing segment returns 404."""
        response, body = self.fetch(self.base() + "999.ts")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_path_traversal_returns_404(self, mock_enqueue):
        """Paths outside the HLS folder are not served."""
        self.write("hls/secret.ts", b"secret")
        self.write("secret.m3u8", b"secret")
        for url in (f"/api/video/{self.video.id}/../secret.ts", f"/api/video/{self.video.id}/../../index.m3u8"):
            with self.subTest(url=url):
                response, body = self.fetch(url)
                self.assertNotEqual(body, b"secret")
                self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)

    def test_other_files_in_hls_folder_are_not_served(self, mock_enqueue):
        """Only .m3u8 and .ts files are served."""
        self.write(f"hls/{self.video.id}/480p/notes.txt", b"not a video file")
        response, body = self.fetch(self.base() + "notes.txt")
        self.assertEqual(response.status_code, status.HTTP_404_NOT_FOUND)
