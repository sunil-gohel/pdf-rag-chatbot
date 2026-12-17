import pytest

from app.intent import plan_query


@pytest.mark.parametrize(
    "question",
    [
        "What is this document about?",
        "What's it about?",
        "List the key points",
        "What are the important dates or numbers?",
        "Summarize this PDF",
        "Give me an overview",
        "tl;dr",
    ],
)
def test_whole_document_questions_are_overviews(question):
    assert plan_query(question).kind == "overview"


@pytest.mark.parametrize(
    "question, topic",
    [
        ("Summarize the safety rules", "safety rules"),
        ("What are the key points of World War 2?", "world war 2"),
        ("Summarize the history of France", "history france"),
        ("Give me an overview of quantum computing", "quantum computing"),
    ],
)
def test_summaries_of_a_subject_keep_the_subject(question, topic):
    plan = plan_query(question)
    assert plan.kind == "topic_summary"
    assert plan.topic == topic


@pytest.mark.parametrize(
    "question",
    [
        "What time is dinner?",
        "What is the iPhone about?",  # "about", but not about the document
        "What is the capital of France?",
        "Who founded the station?",
    ],
)
def test_ordinary_questions_stay_ordinary(question):
    assert plan_query(question).kind == "question"
