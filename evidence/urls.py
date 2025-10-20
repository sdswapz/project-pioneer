# Project PIONEER - Evidence URLs

from django.urls import path
from .views import SnippetRetrievalView

urlpatterns = [
    path('snippet/<str:snippet_ref>', SnippetRetrievalView.as_view(), name='snippet-retrieval'),
]

