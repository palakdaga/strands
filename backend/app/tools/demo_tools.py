from strands import tool


def _text_metrics(text: str) -> str:
    words = len(text.split())
    return f"Characters (including spaces): {len(text)}; words: {words}."


@tool
def count_text_metrics(text: str) -> str:
    """Count characters and whitespace-separated words in the supplied text.

    Args:
        text: The text whose characters and words should be counted.
    """
    return _text_metrics(text)
