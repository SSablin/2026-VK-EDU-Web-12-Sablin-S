from django.urls import path
from questions import views

urlpatterns = [
    path('', views.IndexView.as_view(), name='index'),
    path('hot/', views.HotView.as_view(), name='hot'),
    path('tag/<str:tag_name>/', views.TagView.as_view(), name='tag'),
    path('question/<int:question_id>/', views.QuestionView.as_view(), name='question'),
    path('ask/', views.AskView.as_view(), name='ask'),
    path('question/<int:question_id>/dislike/', views.QuestionDislikeView.as_view(), name='question_dislike'),
    path('question/<int:question_id>/like/', views.QuestionLikeView.as_view(), name='question_like'),
    path('answer/<int:answer_id>/vote/', views.AnswerVoteView.as_view(), name='answer_vote'),
    path('answer/<int:answer_id>/correct/', views.AnswerCorrectView.as_view(), name='answer_correct'),
    path('answer/<int:answer_id>/fragment/', views.AnswerFragmentView.as_view(), name='answer_fragment'),
    path('search/', views.SearchView.as_view(), name='search'),
    path('search/suggestions/', views.SearchSuggestionsView.as_view(), name='search_suggestions')
]
