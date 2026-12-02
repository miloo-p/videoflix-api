from django.contrib.auth.models import AbstractUser
from django.db import models


class VideoflixUser(AbstractUser):
    """
    User of Videoflix
    """

    email = models.EmailField(unique=True)

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["username"]

    class Meta:
        verbose_name = "VideoflixUser"
        verbose_name_plural = "VideoflixUsers"

    def __str__(self):
        """
        Shows the email, e.g. in the admin.
        """
        return self.email
