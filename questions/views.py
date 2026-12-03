import json
import time

import jwt
from django.conf import settings
from django.contrib.auth.mixins import LoginRequiredMixin
from django.contrib.auth.views import redirect_to_login
from django.contrib.postgres.search import SearchRank, SearchVector
from django.db.models import Sum
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render, get_object_or_404
from django.urls import reverse
from django.views import View
from django.views.generic.edit import FormView

from questions.forms import AnswerForm, QuestionForm
from questions.models import Answer, Question, QuestionLike, AnswerLike, Tag
from questions.tasks import publish_new_answer, send_answer_notification_email
from questions.utils import build_prefix_query, paginate


class IndexView(View):
    def get(self, request):
        page = paginate(Question.objects.new(), request)
        return render(request, 'questions/index.html', {'page': page})


class HotView(View):
    def get(self, request):
        page = paginate(Question.objects.best(), request)
        return render(request, 'questions/hot.html', {'page': page})


class TagView(View):
    def get(self, request, tag_id):
        tag = get_object_or_404(Tag.objects, pk=tag_id)
        page = paginate(Question.objects.by_tag(tag_id), request)
        return render(request, 'questions/tag.html', {
            'page': page,
            'tag_name': tag.title,
        })


class AnswerFragmentView(LoginRequiredMixin, View):
    def get(self, request, answer_id):
        answer = get_object_or_404(
            Answer.objects.select_related('user', 'question'),
            pk=answer_id,
        )
        return render(request, 'questions/includes/answer_card.html', {
            'item': answer,
            'question': answer.question,
        })


def get_connection_token(user):
    subject = str(user.id) if user.is_authenticated else 'anonymous'
    return jwt.encode(
        {"sub": subject, "exp": int(time.time()) + 3600},
        settings.CENTRIFUGO_HMAC_SECRET,
        algorithm="HS256",
    )


class QuestionView(View):
    def get_question(self, question_id):
        return get_object_or_404(
            Question.objects.with_related().with_rating(),
            pk=question_id,
        )

    def get(self, request, question_id):
        question = self.get_question(question_id)
        return self.render_question(request, question, AnswerForm())

    def post(self, request, question_id):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path())

        question = self.get_question(question_id)
        form = AnswerForm(request.POST)
        if form.is_valid():
            answer = form.save(request.user, question)
            publish_new_answer.delay(
                f"question:{question.id}",
                answer.as_json(),
            )
            send_answer_notification_email.delay(answer.id)
            return HttpResponseRedirect(
                f"{reverse('question', args=[question.id])}#answer-{answer.id}"
            )

        return self.render_question(request, question, form)

    def render_question(self, request, question, form):
        page = paginate(Answer.objects.for_question(question), request)
        return render(request, 'questions/question.html', {
            'question': question,
            'page': page,
            'form': form,
            'connection_token': get_connection_token(request.user),
            'centrifugo_channel': f'question:{question.id}',
            'centrifugo_ws_url': settings.CENTRIFUGO_WS_URL,
            'is_first_answer_page': page.number == 1,
        })


class QuestionVoteView(View):
    value = None

    def post(self, request, question_id):
        if not request.user.is_authenticated:
            return JsonResponse({'error': 'Authentication required.'}, status=401)

        question = get_object_or_404(Question.objects, pk=question_id)
        vote, created = QuestionLike.objects.get_or_create(
            question=question,
            user=request.user,
            defaults={'value': self.value},
        )
        if not created:
            vote.value = 0 if vote.value == self.value else self.value
            vote.save(update_fields=['value'])

        rating = QuestionLike.objects.filter(question=question).aggregate(
            rating=Sum('value')
        )['rating'] or 0
        current_like = (
            True if vote.value == 1
            else False if vote.value == -1
            else None
        )
        return JsonResponse({'rating': rating, 'is_like': current_like})

    def http_method_not_allowed(self, request, *args, **kwargs):
        return JsonResponse({'error': 'POST method required.'}, status=405)


class QuestionLikeView(QuestionVoteView):
    value = 1


class QuestionDislikeView(QuestionVoteView):
    value = -1


class AnswerVoteView(View):
    def post(self, request, answer_id):
        if not request.user.is_authenticated:
            return JsonResponse({'error': 'Authentication required.'}, status=401)
        answer = get_object_or_404(Answer.objects, pk=answer_id)
        try:
            like_type = json.loads(request.body).get('type')
        except (TypeError, json.JSONDecodeError):
            return JsonResponse({'error': 'Invalid JSON.'}, status=400)
        if like_type not in ['like', 'dislike']:
            return JsonResponse({'error': 'Invalid like type.'}, status=400)

        vote = AnswerLike.objects.like(
            request.user,
            answer,
            1 if like_type == 'like' else -1,
        )
        rating = AnswerLike.objects.update_rating_for(answer)
        current_like = (
            True if vote.value == 1
            else False if vote.value == -1
            else None
        )
        return JsonResponse({'rating': rating, 'is_like': current_like})

    def http_method_not_allowed(self, request, *args, **kwargs):
        return JsonResponse({'error': 'POST method required.'}, status=405)


class AnswerCorrectView(View):
    def post(self, request, answer_id):
        if not request.user.is_authenticated:
            return JsonResponse({'error': 'Authentication required.'}, status=401)

        answer = get_object_or_404(Answer.objects, pk=answer_id)
        correct_type = request.POST.get('type')
        if request.body:
            try:
                correct_type = json.loads(request.body).get('type', correct_type)
            except (TypeError, json.JSONDecodeError):
                pass
        if correct_type not in ['correct', 'incorrect']:
            return JsonResponse({'error': 'Invalid correct type.'}, status=400)

        question = answer.question
        if question.user != request.user:
            return JsonResponse({
                'error': 'Only the author of the question can mark an answer as correct.'
            }, status=403)

        answer.is_correct = correct_type == 'correct'
        if answer.is_correct:
            Answer.objects.filter(question=question).update(is_correct=False)
        answer.save(update_fields=['is_correct'])
        return JsonResponse({'is_correct': answer.is_correct})

    def http_method_not_allowed(self, request, *args, **kwargs):
        return JsonResponse({'error': 'POST method required.'}, status=405)


class AskView(LoginRequiredMixin, FormView):
    form_class = QuestionForm
    template_name = 'questions/ask.html'

    def form_valid(self, form):
        question = form.save(self.request.user)
        return HttpResponseRedirect(reverse('question', args=[question.id]))


class SearchView(View):
    def get(self, request):
        query = request.GET.get('q', '').strip()
        results = Question.objects.none()

        if query:
            search_query = build_prefix_query(query)
            if search_query:
                vector = SearchVector('title', 'text', config='russian')
                results = (
                    Question.objects.annotate(search=vector)
                    .filter(search=search_query)
                    .annotate(rank=SearchRank(vector, search_query))
                    .order_by('-rank', '-created_at')
                )

        page = paginate(results, request)
        return render(request, 'questions/search.html', {
            'page': page,
            'query': query,
        })


class SearchSuggestionsView(View):
    def get(self, request):
        query = request.GET.get('q', '').strip()
        if len(query) < 2:
            return JsonResponse({'suggestions': []})

        search_query = build_prefix_query(query)
        if not search_query:
            return JsonResponse({'suggestions': []})

        vector = SearchVector('title', 'text', config='russian')
        questions = (
            Question.objects.annotate(search=vector)
            .filter(search=search_query)
            .annotate(rank=SearchRank(vector, search_query))
            .order_by('-rank')[:5]
        )
        suggestions = [
            {
                'id': question.id,
                'title': question.title,
                'url': reverse('question', args=[question.id]),
            }
            for question in questions
        ]
        return JsonResponse({'suggestions': suggestions})
