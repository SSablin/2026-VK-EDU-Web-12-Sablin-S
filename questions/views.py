import json
from django.db.models import Sum
import re
import time

import jwt
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.postgres.search import SearchQuery, SearchRank
from django.http import HttpResponseRedirect, JsonResponse
from django.shortcuts import render, get_object_or_404
from django.urls import reverse

from questions.forms import AnswerForm, QuestionForm
from questions.models import Answer, Question, QuestionLike, AnswerLike
from questions.tasks import publish_new_answer, send_answer_notification_email
from questions.utils import paginate


def index(request):
    questions = Question.objects.new()
    page = paginate(questions, request)
    return render(request, 'questions/index.html', {
        'page': page,
        'logined': request.user.is_authenticated,
    })


def hot(request):
    questions = Question.objects.best()
    page = paginate(questions, request)
    return render(request, 'questions/hot.html', {
        'page': page,
        'logined': request.user.is_authenticated,
    })


def tag(request, tag_name):
    page = paginate(Question.objects.by_tag(tag_name), request)
    return render(request, 'questions/tag.html',
                  {
                      'page': page,
                      'tag_name': tag_name,
                      'logined': request.user.is_authenticated,
                  })




@login_required(login_url='/login/')
def answer_fragment(request, answer_id):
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


def question(request, question_id):
    question_objects = get_object_or_404(Question.objects.with_related().with_rating(), pk=question_id)
    form = AnswerForm()
    if request.method == 'POST':
        if not request.user.is_authenticated:
            return HttpResponseRedirect(
                f"{reverse('login')}?next={request.path}"
            )
        form = AnswerForm(request.POST)
        if form.is_valid():
            answer = form.save(request.user, question_objects)
            publish_new_answer.delay(
                f"question:{question_objects.id}",
                answer.as_json(),
            )
            send_answer_notification_email.delay(answer.id)
            return HttpResponseRedirect(
                f"{reverse('question', args=[question_objects.id])}#answer-{answer.id}"
            )

    page = paginate(Answer.objects.for_question(question_objects), request)
    return render(request, 'questions/question.html', {
        'question': question_objects,
        'page': page,
        'form': form,
        'logined': request.user.is_authenticated,
        'connection_token': get_connection_token(request.user),
        'centrifugo_channel': f'question:{question_objects.id}',
        'centrifugo_ws_url': settings.CENTRIFUGO_WS_URL,
        'is_first_answer_page': page.number == 1,
    })


def question_like(request, question_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST method required.'}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required.'}, status=401)
    question_objects = get_object_or_404(Question.objects.with_related().with_rating(), pk=question_id)
    question_like, created = QuestionLike.objects.get_or_create(
        question=question_objects,
        user=request.user,
        defaults={'value': 1},
    )
    if not created:
        question_like.value = 0 if question_like.value == 1 else 1
        question_like.save(update_fields=['value'])

    rating = QuestionLike.objects.filter(question=question_objects).aggregate(
        rating=Sum('value')
    )['rating'] or 0
    current_value = QuestionLike.objects.filter(
        question=question_objects,
        user=request.user,
    ).values_list('value', flat=True).first()
    current_like = True if current_value == 1 else False if current_value == -1 else None
    return JsonResponse({'rating': rating, 'is_like': current_like})


def question_dislike(request, question_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST method required.'}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required.'}, status=401)
    question_objects = get_object_or_404(Question.objects.with_related().with_rating(), pk=question_id)
    question_like, created = QuestionLike.objects.get_or_create(
        question=question_objects,
        user=request.user,
        defaults={'value': -1},
    )
    if not created:
        question_like.value = 0 if question_like.value == -1 else -1
        question_like.save(update_fields=['value'])

    rating = QuestionLike.objects.filter(question=question_objects).aggregate(
        rating=Sum('value')
    )['rating'] or 0
    current_value = QuestionLike.objects.filter(
        question=question_objects,
        user=request.user,
    ).values_list('value', flat=True).first()
    current_like = True if current_value == 1 else False if current_value == -1 else None
    return JsonResponse({'rating': rating, 'is_like': current_like})


def answer_like(request, answer_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST method required.'}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required.'}, status=401)
    answer = get_object_or_404(Answer.objects, pk=answer_id)
    try:
        like_type = json.loads(request.body).get('type')
    except (TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'Invalid JSON.'}, status=400)
    if like_type not in ['like', 'dislike']:
        return JsonResponse({'error': 'Invalid like type.'}, status=400)

    is_like = like_type == 'like'
    answer_like, created = answer.answerlike_set.get_or_create(
        answer=answer,
        user=request.user,
        defaults={'value': 1 if is_like else -1},
    )
    if not created:
        desired_value = 1 if is_like else -1
        answer_like.value = 0 if answer_like.value == desired_value else desired_value
        answer_like.save(update_fields=['value'])

    rating = answer.answerlike_set.aggregate(rating=Sum('value'))['rating'] or 0
    current_value = answer.answerlike_set.filter(
        user=request.user,
    ).values_list('value', flat=True).first()
    current_like = True if current_value == 1 else False if current_value == -1 else None
    return JsonResponse({'rating': rating, 'is_like': current_like})


def answer_dislike(request, answer_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST method required.'}, status=405)
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Authentication required.'}, status=401)
    answer = get_object_or_404(Answer.objects, pk=answer_id)
    try:
        like_type = json.loads(request.body).get('type')
    except (TypeError, json.JSONDecodeError):
        return JsonResponse({'error': 'Invalid JSON.'}, status=400)
    if like_type not in ['like', 'dislike']:
        return JsonResponse({'error': 'Invalid like type.'}, status=400)

    answer_like, created = AnswerLike.objects.get_or_create(
        answer=answer,
        user=request.user,
        defaults={'value': -1},
    )
    if not created:
        answer_like.value = 0 if answer_like.value == -1 else -1
        answer_like.save(update_fields=['value'])

    rating = answer.answerlike_set.aggregate(rating=Sum('value'))['rating'] or 0
    current_value = answer.answerlike_set.filter(
        user=request.user,
    ).values_list('value', flat=True).first()
    current_like = True if current_value == 1 else False if current_value == -1 else None
    return JsonResponse({'rating': rating, 'is_like': current_like})


def answer_correct(request, answer_id):
    if request.method != 'POST':
        return JsonResponse({'error': 'POST method required.'}, status=405)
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

    is_correct = correct_type == 'correct'
    question = answer.question
    if question.user != request.user:
        return JsonResponse({'error': 'Only the author of the question can mark an answer as correct.'}, status=403)

    if is_correct:
        Answer.objects.filter(question=question).update(is_correct=False)

    answer.is_correct = is_correct
    answer.save()

    return JsonResponse({'is_correct': answer.is_correct})


@login_required(login_url='/login/')
def ask(request):
    if request.method == 'POST':
        form = QuestionForm(request.POST)
        if form.is_valid():
            question = form.save(request.user)
            return HttpResponseRedirect(reverse('question', args=[question.id]))
    else:
        form = QuestionForm()
    return render(request, 'questions/ask.html', {
        'form': form,
    })

def build_prefix_query(raw_query):
    words = re.findall(r'\w+', raw_query)
    if not words:
        return None
    prefix_str = ' & '.join(f'{word}:*' for word in words)
    return SearchQuery(prefix_str, config='russian', search_type='raw')

def search(request):
    query = request.GET.get('q', '').strip()
    results = Question.objects.none()

    if query:
        search_query = build_prefix_query(query)
        if search_query:
            results = (
                Question.objects.filter(search_vector=search_query)
                .annotate(rank=SearchRank('search_vector', search_query))
                .order_by('-rank', '-created_at')
            )

    page = paginate(results, request)
    return render(request, 'questions/search.html', {
        'page': page,
        'query': query,
    })

def search_suggestions(request):
    query = request.GET.get('q', '').strip()
    if len(query) < 2:
        return JsonResponse({'suggestions': []})

    search_query = build_prefix_query(query)
    if not search_query:
        return JsonResponse({'suggestions': []})

    questions = (
        Question.objects.filter(search_vector=search_query)
        .annotate(rank=SearchRank('search_vector', search_query))
        .order_by('-rank')[:5]
    )

    suggestions = [
        {
            'id': q.id,
            'title': q.title,
            'url': reverse('question', args=[q.id]),
        }
        for q in questions
    ]
    return JsonResponse({'suggestions': suggestions})
