"""Tests for telling a resent code apart from a duplicate copy of one.

    python -m unittest test_recent
"""

import unittest

from otp_grabber import RecentCodes


class RecentCodesTest(unittest.TestCase):
    def setUp(self):
        self.r = RecentCodes()

    def test_resent_code_is_shown_again(self):
        # A site sends 123456 by text, then sends the same code again a minute later.
        self.assertTrue(self.r.is_new("123456", "phone:sms", now=1000))
        self.assertTrue(self.r.is_new("123456", "phone:sms", now=1065))
        self.assertTrue(self.r.is_new("123456", "phone:sms", now=1130))

    def test_quick_repeat_from_one_source_is_an_echo(self):
        self.assertTrue(self.r.is_new("123456", "phone:sms", now=1000))
        self.assertFalse(self.r.is_new("123456", "phone:sms", now=1003))

    def test_second_inbox_catching_up_is_a_copy(self):
        self.assertTrue(self.r.is_new("123456", "a@example.com", now=1000))
        self.assertFalse(self.r.is_new("123456", "b@example.com", now=1040))

    def test_resend_reaching_two_inboxes(self):
        # First email reaches both inboxes, then the resent one reaches both again.
        self.assertTrue(self.r.is_new("123456", "a@example.com", now=1000))
        self.assertFalse(self.r.is_new("123456", "b@example.com", now=1020))
        self.assertTrue(self.r.is_new("123456", "a@example.com", now=1070))
        self.assertFalse(self.r.is_new("123456", "b@example.com", now=1090))
        # ...and it doesn't matter which inbox gets the resent one first.
        self.assertTrue(self.r.is_new("123456", "b@example.com", now=1150))
        self.assertFalse(self.r.is_new("123456", "a@example.com", now=1160))

    def test_same_code_by_email_and_text(self):
        self.assertTrue(self.r.is_new("123456", "phone:sms", now=1000))
        self.assertFalse(self.r.is_new("123456", "a@example.com", now=1030))

    def test_different_codes_never_clash(self):
        self.assertTrue(self.r.is_new("111111", "a@example.com", now=1000))
        self.assertTrue(self.r.is_new("222222", "b@example.com", now=1001))
        self.assertTrue(self.r.is_new("333333", "a@example.com", now=1002))

    def test_forgets_after_ten_minutes(self):
        self.assertTrue(self.r.is_new("123456", "a@example.com", now=1000))
        self.assertTrue(self.r.is_new("123456", "b@example.com", now=1000 + 601))


if __name__ == "__main__":
    unittest.main()
