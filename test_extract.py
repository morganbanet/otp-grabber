"""Tests for code detection. Run with:  python -m unittest -v"""

import unittest
from email.message import EmailMessage

from extract import find_code, find_code_in_message


def make_email(subject: str, plain: str | None = None, html: str | None = None) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = "Example Service <no-reply@example.com>"
    msg["To"] = "me@example.org"
    msg["Subject"] = subject
    if plain is not None:
        msg.set_content(plain)
    if html is not None:
        if plain is None:
            msg.set_content(html, subtype="html")
        else:
            msg.add_alternative(html, subtype="html")
    return msg


class FindsCodes(unittest.TestCase):
    def check(self, expected, subject, plain=None, html=None):
        self.assertEqual(find_code_in_message(make_email(subject, plain, html)), expected)

    def test_code_in_subject(self):
        self.check("482913", "482913 is your verification code", "Thanks for signing in.")

    def test_google_style_prefix(self):
        self.check("774201", "G-774201 is your verification code", "Don't share this code.")

    def test_plain_body(self):
        self.check(
            "350118", "Your sign-in code",
            "Hi,\n\nYour one-time code is: 350118\n\nIt expires in 10 minutes.\n"
            "© 2026 Example Inc, 1200 Market Street, Suite 400, CA 94103",
        )

    def test_spaced_code(self):
        self.check("123456", "Verify your email", "Enter this code to continue: 123 456")

    def test_dashed_code(self):
        self.check("839201", "Login verification", "Your login code is 839-201.")

    def test_html_code_on_own_line(self):
        html = """
        <html><head><style>.c{color:#123456}</style></head><body>
        <table><tr><td><h1>Confirm it's you</h1></td></tr>
        <tr><td><p>Use the verification code below to finish signing in.
        This code expires in 15 minutes.</p></td></tr>
        <tr><td><div style="font-size:32px">604117</div></td></tr>
        <tr><td><p>Order support? Call 1-800-555-0199. Copyright 2026.</p></td></tr>
        </table></body></html>"""
        self.check("604117", "Your security code", html=html)

    def test_digits_in_separate_cells(self):
        html = ("<p>Your verification code:</p><table><tr>"
                + "".join(f"<td>{d}</td>" for d in "918273")
                + "</tr></table>")
        self.check("918273", "Verify your account", html=html)

    def test_alphanumeric_code(self):
        self.check("K7QX9P", "Sign in to Example", "Your sign-in code is K7QX9P")

    def test_four_digit_pin(self):
        self.check("4821", "Your login PIN", "Your one-time PIN is 4821. Don't share it.")

    def test_eight_digits(self):
        self.check("40918273", "Authentication code", "Authentication code: 40918273")

    def test_code_before_keyword_in_body(self):
        self.check("552907", "Sign-in attempt", "552907 is your security code.")

    def test_ignores_year_next_to_code_word(self):
        self.check("771045", "Two-factor code", "In 2026 we updated our terms. Your 2FA code is 771045.")

    def test_ignores_url_digits(self):
        self.check(
            "220934", "Confirm your login",
            "Code: 220934\nOr click https://example.com/verify?id=99887766&t=123456",
        )


class IgnoresNonCodes(unittest.TestCase):
    def check_none(self, subject, plain=None, html=None):
        self.assertIsNone(find_code_in_message(make_email(subject, plain, html)))

    def test_promo_email(self):
        self.check_none("Holiday sale!", "Use promo code SAVE20 for 20% off. Code expires 12/31.")

    def test_order_confirmation(self):
        self.check_none("Your order has shipped", "Order #884421 is on its way. Tracking 1Z999AA10123456784.")

    def test_newsletter(self):
        self.check_none("This week in tech", "Here are 5 stories from 2026 you might like.")

    def test_magic_link_only(self):
        self.check_none(
            "Sign in to Example",
            "Click the link below to sign in:\nhttps://example.com/login?token=774411993\n",
        )

    def test_price_and_phone(self):
        self.assertIsNone(find_code("Questions about your code? Call 555-123-4567 or pay $1299."))


if __name__ == "__main__":
    unittest.main()
