import pytest

from aria.language import conversation_language, separate_numbers


@pytest.mark.parametrize("lines, language", [
    ([], "English"),
    (["Where is my order?"], "English"),
    (["मेरा सामान कहाँ है?"], "Hindi"),
    (["मेरा order कहाँ है?"], "Hinglish"),
    (["मेरा order कहाँ है?", "1177"], "Hinglish"),
    (["मेरा order कहाँ है?", "Okay, thanks"], "Hinglish"),
    (["मेरा order कहाँ है?", "Can you tell me in English?"], "English"),
    (["Where is my order?", "अच्छा, cancel कर दो"], "Hinglish"),
])
def test_language_follows_the_customer(lines, language):
    assert conversation_language(lines) == language


@pytest.mark.parametrize("heard, tidy", [
    ("order 102, Digits8890.", "order 102, Digits 8890."), ("digits are1177", "digits are 1177"),
    ("ORD-103 and 8890", "ORD-103 and 8890"), ("मेरा order105", "मेरा order 105"),
])
def test_numbers_are_separated_from_words(heard, tidy):
    assert separate_numbers(heard) == tidy
