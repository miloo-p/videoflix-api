from unittest.mock import patch

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import TestCase
from rq.queue import Queue

from video_app.models import Video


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
