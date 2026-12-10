"""How many words the story of a book, scene by scene, may take (the {maxWords} of the analysis.storySummary prompt). It grows with
the length of the book, between a minimum and a maximum: a short play is told in about a thousand words, a long novel in three
thousand at most, because the story is sent to the model with every message of a chat."""

from livingpaper.application.analysis_options import AnalysisOptions

# A word of English or French takes about 6 letters with its space.
_LETTERS_PER_WORD = 6
# One more word of story for each this many words of the book.
_BOOK_WORDS_PER_STORY_WORD = 50
# A model does not count its words exactly: up to this much over the budget is accepted.
TOLERANCE = 1.1
# A story over the budget is asked again with a limit this much tighter each time.
TIGHTENING = 0.8


def count_words(text: str) -> int:
    return len(text.split())


def story_words(text_length: int, options: AnalysisOptions) -> int:
    book_words = max(0, text_length) // _LETTERS_PER_WORD
    words = options.min_story_words + book_words // _BOOK_WORDS_PER_STORY_WORD
    return min(max(words, options.min_story_words), max(options.min_story_words, options.max_story_words))
