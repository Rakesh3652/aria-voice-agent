"""Works out which language Aria should answer in.

Left to itself, the model answered English customers in Hindi. So the code decides
from the transcript, where Hindi words arrive in Devanagari and English words in
English letters.
"""

import re
from collections.abc import Iterable

HINDI_LETTERS = re.compile(r"[\u0900-\u097F]")
ENGLISH_WORD = re.compile(r"[A-Za-z]{2,}")

HOW_TO_REPLY = {
    "English": "Reply only in English. Do not use any Hindi.",
    "Hindi": "Reply in simple, everyday Hindi, in Devanagari.",
    "Hinglish": "Reply in everyday Hinglish: Hindi in Devanagari, common English words in English letters.",
}


def separate_numbers(text: str) -> str:
    """The transcript sometimes joins a word to a number. "Digits8890" was once taken for a name."""
    return re.sub(r"(?<=[A-Za-z]{3})(?=\d)", " ", text)


def conversation_language(customer_lines: Iterable[str]) -> str:
    """The language of the last line that clearly shows one: English, Hindi or Hinglish."""
    language = "English"
    for line in customer_lines:
        english_words = len(ENGLISH_WORD.findall(line))
        if HINDI_LETTERS.search(line):
            language = "Hinglish" if english_words else "Hindi"
        elif english_words > 2:
            language = "English"
        # "Yes", "okay thanks" or "1177" says nothing about language, so keep the last one.
    return language


def voice_code(language: str) -> str:
    """The language code the voice needs to pronounce the reply correctly."""
    return "en-IN" if language == "English" else "hi-IN"
