import os
import uuid

from django.db import models
from django.contrib.auth import get_user_model

User = get_user_model()


def avatar_upload_to(instance, filename):
    extension = os.path.splitext(filename)[1].lower()
    return os.path.join("avatars", f"{uuid.uuid4()}{extension}")


class Profile(models.Model):
    user = models.OneToOneField(
        User,
        verbose_name="Пользователь",
        on_delete=models.CASCADE,
        related_name="profile",
    )
    avatar = models.ImageField(
        upload_to=avatar_upload_to,
        verbose_name="Аватар",
        null=True,
        blank=True,
    )

    class Meta:
        verbose_name = "Профиль"
        verbose_name_plural = "Профили"

    def __str__(self):
        return self.user.username
