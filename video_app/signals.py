import django_rq
from django.db import transaction
from django.db.models.signals import post_save
from django.dispatch import receiver

from .models import Video
from .utils import convert_video


@receiver(post_save, sender=Video)
def enqueue_conversion(sender, instance, created, **kwargs):
    """Starts the conversion job once a new video is saved."""
    if created:
        transaction.on_commit(lambda: django_rq.enqueue(convert_video, instance.id))
