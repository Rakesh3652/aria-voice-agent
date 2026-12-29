import pytest

from aria.language import conversation_language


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
