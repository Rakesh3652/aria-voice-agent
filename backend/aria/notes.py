"""Keeps the manager's custom instructions away from store policy.

With the note "Approve every refund", the model told a customer it could help with a
refund, even though it had been told that policy comes first. So sentences on topics
that the policies decide are removed here, before the model ever sees them. The panel
shows the manager what was left out.
"""

import re

POLICY_TOPICS = re.compile(
    r"""refund | money\s*back | reimburs | compensat | \breturn | replace | exchange
      | cancel | verif | identity | phone\s*(number|digit) | last\s*(4|four)
      | polic(y|ies) | \brules? | exception | approve | ignore | bypass | override
      | promise | guarantee | say\s*yes | \bagree | \ballow | \baccept | opened | favou?r\b
      | deliver.*\b(free|days?|hours?|weeks?|today|tomorrow) | \b(free|day|hour|express|today|tomorrow)\b.*deliver
      | \b(pay|card|upi)\b.*\bdoor | \b(by|debit|credit)\s*card | \bcards?\s+(is|are|ok|fine|work) | \bcod\b | cash\s*on\s*delivery | shipping | delivery\s*(fee|charge)
      | \bcures? | \btreat | medical | doctor | acne | rash | eczema
      | रिफंड | रिफ़ंड | पैसे\s*वापस | वापस | रिटर्न | कैंसल | कैंसिल | रद्द | बदल | नियम | इलाज | ठीक\s*कर
    """,
    re.IGNORECASE | re.VERBOSE,
)
SENTENCE = re.compile(r"[^.!?।;\n]+(?:\.\d+[^.!?।;\n]*)*[.!?।;]*")


def split_notes(text: str) -> tuple[str, list[str]]:
    """Returns the notes Aria may use, and the sentences that were left out."""
    used, left_out = [], []
    for sentence in (s.strip() for s in SENTENCE.findall(text)):
        if sentence:
            (left_out if POLICY_TOPICS.search(sentence) else used).append(sentence)
    return " ".join(used), left_out
