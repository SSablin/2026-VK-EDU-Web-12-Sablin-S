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
    def get_queryset(self):
        return super().get_queryset().filter(is_active=True)

    def new(self):
        return self.get_queryset().with_related().with_rating().order_by("-created_at")

    def best(self):
        return self.get_queryset().with_related().with_rating().order_by("-rating", "-created_at")

    def by_tag(self, tag_id):
        return (
            self.get_queryset()
            .filter(questiontag__tag__id=tag_id)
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

    def get_queryset(self):
        return super().get_queryset().filter(is_active=True)


class AnswerQuerySet(models.QuerySet):
    def with_related(self):
        return self.select_related("user", "question")


class AnswerManager(models.Manager.from_queryset(AnswerQuerySet)):
    def get_queryset(self):
        return super().get_queryset().filter(is_active=True)

    def for_question(self, question):
        return (
            self.get_queryset()
            .filter(question=question)
            .with_related()
            .order_by("-created_at")
        )


class AnswerLikeManager(models.Manager):
    def for_answer(self, answer):
        return self.get_queryset().filter(answer=answer)

    def like(self, user, answer, value=1):
        if value not in (-1, 1):
            raise ValueError("Vote value must be -1 or 1.")

        like, created = self.get_queryset().get_or_create(
            answer=answer,
            user=user,
            defaults={"value": value},
        )
        if not created:
            like.value = 0 if like.value == value else value
            like.save(update_fields=["value"])
        return like

    def update_rating_for(self, answer):
        answer.rating = self.filter(answer=answer).aggregate(
            rating=Coalesce(Sum("value"), Value(0))
        )["rating"]
        answer.save(update_fields=["rating"])
        return answer.rating
