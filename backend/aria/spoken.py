"""Turns spoken numbers into digits, in English, Hindi and Hinglish.

Callers say "one zero three", "one oh three" or "ek sau teen", not "ORD-103".
Anything unclear returns None, so Aria asks again instead of guessing.
"""

import re

UNITS = {
    "zero": 0, "oh": 0, "o": 0, "one": 1, "two": 2, "three": 3, "four": 4,
    "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9,
    "shunya": 0, "sifar": 0, "ek": 1, "do": 2, "teen": 3, "tin": 3, "char": 4, "chaar": 4,
    "paanch": 5, "panch": 5, "chhah": 6, "chhe": 6, "che": 6, "saat": 7, "aath": 8, "nau": 9,
    "शून्य": 0, "ज़ीरो": 0, "जीरो": 0, "एक": 1, "दो": 2, "तीन": 3, "चार": 4,
    "पांच": 5, "पाँच": 5, "छह": 6, "छः": 6, "छे": 6, "सात": 7, "आठ": 8, "नौ": 9,
    "साथ": 7,  # it means "together", but sounds like सात and was written for it in a test call
}
TEENS = {
    "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19,
}
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50,
    "sixty": 60, "seventy": 70, "eighty": 80, "ninety": 90,
}
HUNDRED = {"hundred", "sau", "सौ"}
REPEAT = {"double": 2, "triple": 3}
NUMBER_WORDS = {*UNITS, *TEENS, *TENS, *HUNDRED, *REPEAT}
# Words that may sit around a number without changing it.
FILLER = {
    "ord", "order", "number", "no", "id", "is", "my", "the", "and", "it", "its", "hash",
    "mera", "meri", "hai", "ka", "ki", "last", "digits", "digit", "phone",
    "ऑर्डर", "नंबर", "मेरा", "है",
}

ORDER_IN_LINE = re.compile(r"(?:order|ord|ऑर्डर)\D{0,15}(\d{3})(?!\d)", re.IGNORECASE)
DIGITS_IN_LINE = re.compile(r"(?:digits?|phone|अंक|फोन|फ़ोन)\D{0,15}(\d{4})(?!\d)", re.IGNORECASE)


def to_digits(text: str) -> str | None:
    """'double one seven seven' -> '1177'. None if any word is not understood."""
    words = re.findall(r"\d+|[^\W\d_]+(?:[\u0900-\u097F]+)*", _join_marks(text.lower()))
    out = ""
    i = 0
    while i < len(words):
        word = words[i]
        following = words[i + 1] if i + 1 < len(words) else ""
        if word.isdigit():
            out += "".join(str(int(ch)) for ch in word)  # also converts Hindi digits
        elif word in REPEAT and _single_digit(following) is not None:
            out += str(_single_digit(following)) * REPEAT[word]
            i += 1
        elif word in UNITS and following in HUNDRED:
            rest = to_digits(" ".join(words[i + 2:])) or ""
            if len(rest) > 2:
                return None
            return out + str(UNITS[word]) + rest.zfill(2)
        elif word in UNITS:
            out += str(UNITS[word])
        elif word in TEENS:
            out += str(TEENS[word])
        elif word in TENS:
            unit = UNITS.get(following, 0)
            out += str(TENS[word] + unit)
            i += 1 if unit else 0
        elif word not in FILLER:
            return None
        i += 1
    return out or None


def parse_order_id(text: str) -> str | None:
    digits = to_digits(text or "")
    return f"ORD-{digits}" if digits and len(digits) == 3 else None


def parse_last4(text: str) -> str | None:
    digits = to_digits(text or "")
    return digits if digits and len(digits) == 4 else None


def write_numbers(line: str) -> str:
    """'order one zero three, digits एक एक सात सात' -> 'order 103 digits 1177'."""
    out, number = [], []

    def finish_number() -> None:
        if number:
            out.append(to_digits(" ".join(number)) or " ".join(number))
            number.clear()

    for word in line.split():
        plain = word.lower().strip(".,?!।/")
        # "103" is a finished number already, and joining it to the next one would spoil both.
        if plain in NUMBER_WORDS or (plain.isdigit() and len(plain) == 1):
            number.append(plain)
        else:
            finish_number()
            out.append(word)
    finish_number()
    return " ".join(out)


def find_order_details(customer_lines: list[str]) -> tuple[str, str] | None:
    """The order ID and phone digits, when the newest line completes the pair.

    Told only "use what they already said", the model still asked again. So the code looks.
    A wrong find is harmless: get_order_details checks both against the order.
    """
    if not customer_lines:
        return None
    lines = [write_numbers(line) for line in customer_lines]
    found = [ORDER_IN_LINE.findall(lines[-1]), DIGITS_IN_LINE.findall(lines[-1])]
    if not any(found):
        return None
    everything = " ".join(lines)
    orders, digits = ORDER_IN_LINE.findall(everything), DIGITS_IN_LINE.findall(everything)
    return (f"ORD-{orders[-1]}", digits[-1]) if orders and digits else None


def _single_digit(word: str) -> int | None:
    if word.isdigit() and len(word) == 1:
        return int(word)
    return UNITS.get(word)


def _join_marks(text: str) -> str:
    # Punctuation such as "ORD-103" or "4-3-2-1" only separates the parts.
    return re.sub(r"[-.,#:/]", " ", text)
