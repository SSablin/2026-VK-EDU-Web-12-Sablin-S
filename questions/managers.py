from django.db import models
from django.db.models import Count, Sum, Value
from django.db.models.functions import Coalesce


class QuestionQuerySet(models.QuerySet):
    def with_related(self):
        return self.select_related("user").prefetch_related("questiontag_set__tag")

    def with_rating(self):
        return self.annotate(
            rating=Coalesce(Sum("questionlike__value"), Value(0))
        )


class QuestionManager(models.Manager.from_queryset(QuestionQuerySet)):
    def new(self):
        return self.get_queryset().with_related().with_rating().order_by("-created_at")

    def best(self):
        return self.get_queryset().with_related().with_rating().order_by("-rating", "-created_at")

    def by_tag(self, tag_name):
        return (
            self.get_queryset()
            .filter(questiontag__tag__title=tag_name)
            .with_related()
            .with_rating()
            .order_by("-created_at")
        )

class TagManager(models.Manager.from_queryset(QuestionQuerySet)):
    def popular(self):
        return (
            self.get_queryset()
            .annotate(question_count=Count("questiontag"))
            .order_by("-question_count")
        )
