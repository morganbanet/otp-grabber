"""Find a one-time verification code in an email.

The approach: turn the email into plain text, find every token that looks like
a code (4-8 digits, "123 456", "G-123456", or short uppercase letter+digit
mixes), then score each one by how close it sits to words like "code" or
"verification". Things that look like years, prices, phone numbers, order
numbers or promo codes are pushed down or thrown out.
"""

from __future__ import annotations

import re
from email.message import EmailMessage, Message
from html.parser import HTMLParser

# Words that sit next to a code ("Your code is", "verification code:").
KEYWORD_RE = re.compile(
    r"\b(?:verification|verify|one[- ]?time|otp|passcode|pass code|security code|"
    r"log-?in code|sign[- ]?in code|confirmation code|authentication|auth code|"
    r"2fa|two[- ]factor|two[- ]step|mfa|code|pin)\b",
    re.I,
)

# The email as a whole has to look like a login / verification email,
# so that "use code SAVE20 at checkout" newsletters are ignored.
INTENT_RE = re.compile(
    r"verif|one[- ]?time|\botp\b|passcode|security code|log ?in|sign[- ]?in|\b2fa\b|"
    r"two[- ](?:factor|step)|authenticat|confirm|access code|your code|identity|\bmfa\b",
    re.I,
)

# Context just before a candidate that means it is NOT a login code.
NEGATIVE_BEFORE_RE = re.compile(
    r"promo|coupon|discount|voucher|referral|gift|order|invoice|ticket|reference|ref\b|"
    r"ref\.|ref:|account (?:no|number|ending)|ending in|zip|postal|tracking|case|"
    r"phone|tel\b|fax|call|suite|street|\bst\b|ave|copyright|©|id:|id\s*#",
    re.I,
)

CANDIDATE_RE = re.compile(
    r"(?<![\w#$£€¥/@+-])"   # not part of a word, price, hashtag, path or phone
    r"(?<!\d[.,])"          # not the end of a decimal number
    r"(?<!\d[ -])"          # not the second group of a phone number
    r"("
    r"\d{3}[ -]\d{3}"                                    # 123 456 / 123-456
    r"|[A-Z]-\d{4,8}"                                    # G-123456
    r"|\d{4,8}"                                          # 1234 .. 12345678
    r"|(?=[A-Z0-9]*\d)(?=[A-Z0-9]*[A-Z])[A-Z0-9]{5,8}"   # AB12CD (needs a letter and a digit)
    r")"
    r"(?![\w%/@-])"         # not followed by more word, percent, path
    r"(?![.,]\d)"           # not the start of a decimal number
    r"(?![ -]\d)",          # not followed by another digit group
)

# Digits split into separate boxes ("1 2 3 4 5 6") after HTML table cells become spaces.
SPACED_DIGITS_RE = re.compile(r"(?<![\w])\d(?: \d){3,7}(?![\w])")

URL_RE = re.compile(r"https?://\S+|www\.\S+|\S+@\S+\.\S+")

MAX_DISTANCE = 250


class _HTMLToText(HTMLParser):
    BLOCK = {
        "p", "div", "br", "tr", "li", "ul", "ol", "table", "section", "article",
        "header", "footer", "center", "blockquote", "h1", "h2", "h3", "h4", "h5", "h6",
    }
    CELL = {"td", "th"}
    SKIP = {"style", "script", "head"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self._skip_depth += 1
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag in self.CELL:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self._skip_depth = max(0, self._skip_depth - 1)
        elif tag in self.BLOCK:
            self.parts.append("\n")
        elif tag in self.CELL:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self._skip_depth:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    parser = _HTMLToText()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return re.sub(r"<[^>]+>", " ", html)
    return "".join(parser.parts)


def _clean(text: str) -> str:
    text = text.replace("\xa0", " ").replace("​", "").replace("‌", "")
    text = URL_RE.sub(" ", text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r"\n\s*\n+", "\n", text)
    text = SPACED_DIGITS_RE.sub(lambda m: m.group(0).replace(" ", ""), text)
    return text


def _normalize(token: str) -> str:
    if re.fullmatch(r"[A-Z]-\d{4,8}", token):
        return token[2:]  # "G-123456" -> "123456"; sites ask for the digits
    if re.fullmatch(r"\d{3}[ -]\d{3}", token):
        return token[:3] + token[4:]
    return token


def _score(text: str, m: re.Match, keyword_spans: list[tuple[int, int]]) -> float | None:
    start, end = m.span(1)
    token = m.group(1)

    distance = min(
        (start - k_end if k_end <= start else k_start - end if k_start >= end else 0)
        for k_start, k_end in keyword_spans
    )
    if distance > MAX_DISTANCE:
        return None

    score = float(distance)

    before = text[max(0, start - 30):start]
    if NEGATIVE_BEFORE_RE.search(before):
        score += 400

    if re.fullmatch(r"(?:19|20)\d\d", token):
        score += 150  # probably a year

    digits_only = token.isdigit()
    if digits_only and len(token) == 6:
        score -= 15  # by far the most common length
    if not digits_only and not re.fullmatch(r"[A-Z]-\d+|\d{3}[ -]\d{3}", token):
        score += 40  # letter+digit codes exist, but so do product names

    line_start = text.rfind("\n", 0, start) + 1
    line_end = text.find("\n", end)
    line = text[line_start:line_end if line_end != -1 else len(text)]
    if line.strip().rstrip(".") == token:
        score -= 60  # a code on its own line, typical of HTML emails

    return score


def find_code(text: str) -> str | None:
    """Return the most likely verification code in a block of text, or None."""
    text = _clean(text)
    keyword_spans = [m.span() for m in KEYWORD_RE.finditer(text)]
    if not keyword_spans:
        return None

    best: tuple[float, str] | None = None
    for m in CANDIDATE_RE.finditer(text):
        score = _score(text, m, keyword_spans)
        if score is None or score >= 300:
            continue
        if best is None or score < best[0]:
            best = (score, m.group(1))
    return _normalize(best[1]) if best else None


def _body_texts(msg: Message) -> list[str]:
    plain, html = [], []
    for part in msg.walk():
        if part.is_multipart() or part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype not in ("text/plain", "text/html"):
            continue
        try:
            if isinstance(part, EmailMessage):
                content = part.get_content()
            else:
                payload = part.get_payload(decode=True) or b""
                content = payload.decode(part.get_content_charset() or "utf-8", "replace")
        except Exception:
            payload = part.get_payload(decode=True) or b""
            content = payload.decode("utf-8", "replace")
        (plain if ctype == "text/plain" else html).append(content)
    texts = list(plain)
    texts += [html_to_text(h) for h in html]
    return texts


def find_code_in_message(msg: Message) -> str | None:
    """Return the verification code in an email message, or None."""
    subject = str(msg.get("Subject", "") or "")
    bodies = _body_texts(msg)

    if not INTENT_RE.search(subject) and not any(INTENT_RE.search(b[:3000]) for b in bodies):
        return None

    # Many services put the code straight in the subject: "123456 is your code".
    code = find_code(subject)
    if code:
        return code
    for body in bodies:
        code = find_code(body)
        if code:
            return code
    return None
