"""Works out which language Aria should answer in.

Left to itself, the model answered English customers in Hindi. So the code decides
from the transcript. Hindi usually arrives in Devanagari, but sometimes in English
letters, as in "Mujhe return ke baare mein bataiye".
"""

import re
from collections import Counter
from collections.abc import Iterable

HINDI_LETTERS = re.compile(r"[\u0900-\u097F]")
ENGLISH_WORD = re.compile(r"[A-Za-z]{2,}")
# Common Hindi words that are not also English words. "Do", "to" and "main" are left out.
ROMAN_HINDI = set("""mujhe mera meri mere hum humein aap aapka aapki kya hai hain tha thi kahan kab kaise
kyun kyon kaun nahi nahin chahiye karna karni kar karo karke karwana kijiye mein ke ki ka ko se par aur
baare bataiye batao bataye haan ji raha rahi rahe gaya gayi gaye hua hui abhi aaj kal wala wali
isko usko iska uska yeh woh kuch bhi toh kardo dijiye sakta sakti sakte kitna kitne kitni milega
toot toota tooti tuta mila aaya aayega liye wapas paisa paise""".split())

HOW_TO_REPLY = {
    "English": "Reply only in English. Do not use any Hindi.",
    "Hindi": "Reply in simple, everyday Hindi, in Devanagari.",
    "Hinglish": "Reply in everyday Hinglish: Hindi in Devanagari, common English words in English letters.",
}


def separate_numbers(text: str) -> str:
    """The transcript sometimes joins a word to a number. "Digits8890" was once taken for a name."""
    return re.sub(r"(?<=[A-Za-z]{3})(?=\d)", " ", text)


def line_language(line: str) -> str | None:
    """English, Hindi or Hinglish. None for "yes" or "1177", which could be any of them."""
    words = ENGLISH_WORD.findall(line.lower())
    hindi = sum(word in ROMAN_HINDI for word in words)
    if HINDI_LETTERS.search(line) or hindi >= 2:
        return "Hinglish" if len(words) > hindi else "Hindi"
    return "English" if len(words) > 2 else None


def conversation_language(customer_lines: Iterable[str]) -> str:
    """What the customer speaks now: the last line that clearly shows a language."""
    clear = [language for line in customer_lines if (language := line_language(line))]
    return clear[-1] if clear else "English"


def main_language(customer_lines: Iterable[str]) -> str:
    """What the customer spoke most, for the call record."""
    clear = Counter(language for line in customer_lines if (language := line_language(line)))
    return clear.most_common(1)[0][0] if clear else "English"


def voice_code(language: str) -> str:
    """The language code the voice needs to pronounce the reply correctly."""
    return "en-IN" if language == "English" else "hi-IN"
