from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import VideoflixUser


@admin.register(VideoflixUser)
class VideoflixUserAdmin(UserAdmin):
    """
    Admin view of a user.
    """

    list_display = ["email", "username"]
    add_fieldsets = (
        (
            None,
            {
                "classes": ("wide",),
                "fields": ("email", "username", "usable_password", "password1", "password2"),
            },
        ),
    )
