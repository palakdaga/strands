from app.tools.demo_tools import _text_metrics


def test_text_metrics_counts_characters_and_words() -> None:
    assert _text_metrics("two words") == "Characters (including spaces): 9; words: 2."


def test_text_metrics_handles_empty_text() -> None:
    assert _text_metrics("") == "Characters (including spaces): 0; words: 0."


def test_text_metrics_counts_unicode_codepoints() -> None:
    assert _text_metrics("café") == "Characters (including spaces): 4; words: 1."
