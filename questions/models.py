from django.db import models
from django.contrib.auth import get_user_model
from django.contrib.postgres.indexes import GinIndex
from django.contrib.postgres.search import SearchVector

from questions.managers import (
    AnswerLikeManager,
    AnswerManager,
    QuestionManager,
    TagManager,
)

User = get_user_model()


class DefaultModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True, verbose_name="Активность")

    class Meta:
        abstract = True


class Question(DefaultModel):
    objects = QuestionManager()
    all_objects = models.Manager()
    user = models.ForeignKey(
        User,
        verbose_name="Автор",
        on_delete=models.SET_NULL,
        null=True
    )
    title = models.CharField(max_length=120, verbose_name="Заголовок вопроса")
    text = models.TextField(max_length=4095, verbose_name="Текст вопроса")

    class Meta:
        verbose_name = "Вопрос"
        verbose_name_plural = "Вопросы"
        indexes = [
            GinIndex(
                SearchVector('title', 'text', config='russian'),
                name='question_search_gin_idx',
            ),
        ]

    def __str__(self):
        return f"Вопрос от {self.user} #{self.id}: {self.title}"


class Answer(DefaultModel):
    objects = AnswerManager()
    all_objects = models.Manager()
    user = models.ForeignKey(
        User,
        verbose_name="Автор",
        on_delete=models.SET_NULL,
        null=True
    )
    question = models.ForeignKey(
        Question,
        verbose_name="Вопрос",
        on_delete=models.CASCADE
    )
    text = models.TextField(max_length=4095, verbose_name="Текст ответа")
    is_correct = models.BooleanField(verbose_name="Правильный ответ")
    rating = models.IntegerField(default=0, verbose_name="Рейтинг ответа")

    class Meta:
        verbose_name = "Ответ"
        verbose_name_plural = "Ответы"

    def __str__(self):
        return f"Ответ от {self.user} #{self.id} на вопрос #{self.question_id}"

    def as_json(self):
        return {
            "id": self.id,
            "user": {"id": self.user_id, "username": self.user.username},
            "text": self.text,
            "rating": self.rating,
            "answers_count": Answer.objects.filter(question_id=self.question_id).count(),
        }


class Tag(DefaultModel):
    objects = TagManager()
    all_objects = models.Manager()
    title = models.CharField(max_length=120, unique=True, verbose_name="Название тега")

    class Meta:
        verbose_name = "Тег"
        verbose_name_plural = "Теги"


class QuestionTag(models.Model):
    question = models.ForeignKey(Question, verbose_name="Вопрос", on_delete=models.CASCADE)
    tag = models.ForeignKey(Tag, verbose_name="Тег", on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["question", "tag"],
                name="unique_question_tag"
            )
        ]
        verbose_name = "Тег вопроса"
        verbose_name_plural = "Теги вопросов"


class QuestionLike(DefaultModel):
    question = models.ForeignKey(Question, verbose_name="Вопрос", on_delete=models.CASCADE)
    user = models.ForeignKey(User, verbose_name="Пользователь", on_delete=models.CASCADE)
    value = models.SmallIntegerField(
        choices=[(-1, "Дизлайк"), (0, "Отменено"), (1, "Лайк")],
        default=0,
        verbose_name="Значение голоса",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["question", "user"],
                name="unique_question_like"
            ),
            models.CheckConstraint(
                condition=models.Q(value__in=[-1, 0, 1]),
                name="question_like_value_valid",
            ),
        ]
        verbose_name = "Лайк вопроса"
        verbose_name_plural = "Лайки вопросов"


class AnswerLike(DefaultModel):
    objects = AnswerLikeManager()
    answer = models.ForeignKey(Answer, verbose_name="Ответ", on_delete=models.CASCADE)
    user = models.ForeignKey(User, verbose_name="Пользователь", on_delete=models.CASCADE)
    value = models.SmallIntegerField(
        choices=[(-1, "Дизлайк"), (0, "Отменено"), (1, "Лайк")],
        default=0,
        verbose_name="Значение голоса",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["answer", "user"],
                name="unique_answer_like"
            ),
            models.CheckConstraint(
                condition=models.Q(value__in=[-1, 0, 1]),
                name="answer_like_value_valid",
            ),
        ]
        verbose_name = "Лайк ответа"
        verbose_name_plural = "Лайки ответов"
