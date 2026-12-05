import shutil
import subprocess
import tempfile
from contextlib import suppress
from pathlib import Path
from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from rq.queue import Queue

from video_app.models import Video
from video_app.utils import convert_video


def create_video(**changes):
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
        self.assertEqual(str(create_video()), "Movie Title")

    def test_stores_doc_fields(self, mock_enqueue):
        video = Video.objects.get(pk=create_video().pk)
        self.assertEqual(video.description, "Movie Description")
        self.assertEqual(video.category, "Drama")
        self.assertEqual(video.video_file.name, "videos/movie.mp4")

    def test_created_at_is_set_automatically(self, mock_enqueue):
        self.assertIsNotNone(create_video().created_at)

    def test_thumbnail_may_be_empty_until_conversion(self, mock_enqueue):
        video = create_video()
        self.assertFalse(video.thumbnail)
        video.full_clean()


@patch.object(Queue, "enqueue_call")
class VideoAdminTests(TestCase):
    """Videos are uploaded through the Django admin."""

    def test_video_is_registered_with_title_in_list_display(self, mock_enqueue):
        self.assertTrue(admin.site.is_registered(Video))
        self.assertIn("title", admin.site._registry[Video].list_display)

    def test_admin_add_page_loads(self, mock_enqueue):
        user = get_user_model().objects.create_superuser(
            username="admin", email="admin@example.com", password="Sicher-12345!"
        )
        self.client.force_login(user)
        self.assertEqual(self.client.get("/admin/video_app/video/add/").status_code, 200)


@patch.object(Queue, "enqueue_call")
class ConvertJobTests(TestCase):
    """A new video starts exactly one RQ job for the conversion; Redis is replaced by a mock."""

    def create_and_commit(self, **changes):
        with self.captureOnCommitCallbacks(execute=True):
            return create_video(**changes)

    def job_parts(self, mock_enqueue):
        call = mock_enqueue.call_args
        func = call.kwargs.get("func", call.args[0] if call.args else None)
        job_args = list(call.kwargs.get("args") or []) + list((call.kwargs.get("kwargs") or {}).values())
        return func, job_args

    def test_creating_a_video_enqueues_exactly_one_job(self, mock_enqueue):
        self.create_and_commit()
        self.assertEqual(mock_enqueue.call_count, 1)

    def test_job_gets_the_video_id(self, mock_enqueue):
        video = self.create_and_commit()
        func, job_args = self.job_parts(mock_enqueue)
        self.assertIn(video.id, job_args)

    def test_job_function_lives_in_video_app(self, mock_enqueue):
        self.create_and_commit()
        func, job_args = self.job_parts(mock_enqueue)
        path = func if isinstance(func, str) else f"{func.__module__}.{func.__name__}"
        self.assertTrue(path.startswith("video_app."), f"job function is {path}")

    def test_updating_a_video_enqueues_no_new_job(self, mock_enqueue):
        video = self.create_and_commit()
        mock_enqueue.reset_mock()
        with self.captureOnCommitCallbacks(execute=True):
            video.title = "New Title"
            video.save()
        mock_enqueue.assert_not_called()


RESOLUTIONS = {"480p": 480, "720p": 720, "1080p": 1080}


def normalize(value):
    return str(value).replace("\\", "/")


@patch("subprocess.run")
@patch.object(Queue, "enqueue_call")
class ConvertVideoTests(TestCase):
    """convert_video(video_id): FFmpeg is replaced by a mock, files go to a temporary MEDIA_ROOT."""

    def setUp(self):
        self.media_root = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.media_root, ignore_errors=True)
        settings_override = override_settings(MEDIA_ROOT=self.media_root)
        settings_override.enable()
        self.addCleanup(settings_override.disable)
        self.video = create_video()
        self.input_path = normalize(Path(self.media_root) / "videos" / "movie.mp4")

    def media(self, *parts):
        return normalize(Path(self.media_root, *parts))

    def commands(self, mock_run):
        return [[normalize(arg) for arg in call.args[0]] for call in mock_run.call_args_list]

    def command_with(self, mock_run, needle):
        matches = [cmd for cmd in self.commands(mock_run) if needle in cmd]
        self.assertTrue(matches, f"no ffmpeg command writes {needle}")
        return matches[0]

    def assert_option(self, cmd, option, allowed):
        self.assertIn(option, cmd, f"{option} missing")
        self.assertIn(cmd[cmd.index(option) + 1], allowed)

    def test_runs_ffmpeg_as_argument_list_with_check(self, mock_enqueue, mock_run):
        convert_video(self.video.id)
        self.assertTrue(mock_run.called)
        for call in mock_run.call_args_list:
            self.assertIsInstance(call.args[0], list)
            self.assertEqual(call.args[0][0], "ffmpeg")
            self.assertIs(call.kwargs.get("check"), True)
            self.assertFalse(call.kwargs.get("shell", False))

    def test_creates_hls_playlist_per_resolution(self, mock_enqueue, mock_run):
        convert_video(self.video.id)
        for name, height in RESOLUTIONS.items():
            with self.subTest(resolution=name):
                cmd = self.command_with(mock_run, self.media("hls", str(self.video.id), name, "index.m3u8"))
                self.assert_option(cmd, "-i", [self.input_path])
                self.assertTrue(any(f"scale=-2:{height}" in arg for arg in cmd), "scale filter missing")

    def test_segments_are_numbered_ts_files_in_resolution_folder(self, mock_enqueue, mock_run):
        convert_video(self.video.id)
        for name in RESOLUTIONS:
            with self.subTest(resolution=name):
                cmd = self.command_with(mock_run, self.media("hls", str(self.video.id), name, "index.m3u8"))
                self.assert_option(cmd, "-hls_segment_filename", [self.media("hls", str(self.video.id), name, "%03d.ts")])

    def test_playlist_keeps_all_segments(self, mock_enqueue, mock_run):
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
        convert_video(self.video.id)
        for name in RESOLUTIONS:
            self.assertTrue(Path(self.media_root, "hls", str(self.video.id), name).is_dir(), f"{name} folder missing")
        self.assertTrue(Path(self.media_root, "thumbnails").is_dir(), "thumbnails folder missing")

    def test_creates_thumbnail_from_second_one(self, mock_enqueue, mock_run):
        convert_video(self.video.id)
        cmd = self.command_with(mock_run, self.media("thumbnails", f"{self.video.id}.jpg"))
        self.assert_option(cmd, "-i", [self.input_path])
        self.assert_option(cmd, "-ss", ["1", "00:00:01", "1.0"])
        frames_option = "-frames:v" if "-frames:v" in cmd else "-vframes"
        self.assert_option(cmd, frames_option, ["1"])

    def test_sets_thumbnail_field(self, mock_enqueue, mock_run):
        convert_video(self.video.id)
        self.video.refresh_from_db()
        self.assertEqual(self.video.thumbnail.name, f"thumbnails/{self.video.id}.jpg")

    def test_ffmpeg_error_leaves_thumbnail_empty(self, mock_enqueue, mock_run):
        mock_run.side_effect = subprocess.CalledProcessError(1, "ffmpeg")
        with suppress(subprocess.CalledProcessError):
            convert_video(self.video.id)
        self.video.refresh_from_db()
        self.assertFalse(self.video.thumbnail)

    def test_failed_thumbnail_command_leaves_field_empty(self, mock_enqueue, mock_run):
        def fail_on_thumbnail(command, **kwargs):
            if any(normalize(arg).endswith(".jpg") for arg in command):
                raise subprocess.CalledProcessError(1, "ffmpeg")

        mock_run.side_effect = fail_on_thumbnail
        with suppress(subprocess.CalledProcessError):
            convert_video(self.video.id)
        self.video.refresh_from_db()
        self.assertFalse(self.video.thumbnail)
