import unittest
from unittest.mock import Mock
import bot as b


class Guard(unittest.TestCase):
    def setUp(self):
        b.OWNER, b.CHANNEL = 999, -100
        b.LIMIT, b.WINDOW, b.QUIET, b.MINUTES = 50, 60, 300, 60
        b.notify, b.api = Mock(), Mock()
        self.s = b.fresh()

    def add(self, uid, t=100):
        return b.join(self.s, uid, t, 50, 60, 300)

    def test_limit(self):
        for i in range(49):
            self.add(i)
        self.assertFalse(self.add(1))
        self.assertFalse(self.s["pending"])
        self.assertTrue(self.add(50, 159))
        self.add(51, 160)
        self.assertEqual(list(self.s["pending"]), ["50","51"])
        b.process_queue(self.s)
        self.assertEqual(b.api.call_count, 2)
        self.assertFalse(b.expire(self.s,459,300))
        self.assertTrue(b.expire(self.s,460,300))

    def test_window(self):
        for i in range(49):
            self.add(i)
        self.assertFalse(self.add(50,160))

    def test_control(self):
        for uid in (12,999):
            b.handle(self.s, {"message":{"chat":{"id":uid},"from":{"id":uid},"text":"/off"}})
            self.assertEqual(self.s["mode"],"off" if uid==999 else "auto")
        for i in range(80):
            self.add(i)
        self.assertFalse(self.s["pending"])

    def test_manual(self):
        b.reset(self.s,"manual")
        self.add(1)
        self.assertFalse(b.expire(self.s,900,300))
        b.api.side_effect=b.ApiError({"error_code":429})
        b.process_queue(self.s)
        self.assertIn("1",self.s["pending"])
        b.reset(self.s,"auto")
        self.assertFalse(self.s["pending"])
