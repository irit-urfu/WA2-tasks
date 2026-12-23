import unittest
from types import SimpleNamespace
from unittest.mock import patch

from fastapi import HTTPException

from app.rate_limit import rate_limit


class FakeRedis:
    def __init__(self):
        self.values = {}

    async def exists(self, key):
        return key in self.values

    async def incr(self, key):
        self.values[key] = self.values.get(key, 0) + 1
        return self.values[key]

    async def expire(self, key, seconds):
        return True

    async def set(self, key, value, ex=None):
        self.values[key] = value
        return True


class RateLimitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.redis = FakeRedis()
        self.request = SimpleNamespace(client=SimpleNamespace(host='203.0.113.10'))
        self.patch = patch('app.rate_limit.redis_client', self.redis)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    async def test_five_attempts_allowed_sixth_rejected(self):
        for _ in range(5):
            await rate_limit(self.request, 'comments', 5, 60, 60, '42')
        with self.assertRaises(HTTPException) as error:
            await rate_limit(self.request, 'comments', 5, 60, 60, '42')
        self.assertEqual(error.exception.status_code, 429)
        self.assertEqual(error.exception.headers['Retry-After'], '60')

    async def test_other_user_is_not_blocked(self):
        for _ in range(5):
            await rate_limit(self.request, 'comments', 5, 60, 60, '42')
        with self.assertRaises(HTTPException):
            await rate_limit(self.request, 'comments', 5, 60, 60, '42')
        await rate_limit(self.request, 'comments', 5, 60, 60, '43')

    async def test_existing_block_is_rejected_without_increment(self):
        await rate_limit(self.request, 'comments', 5, 60, 60, '42')
        self.redis.values['rate_limit:comments:42:blocked'] = 1
        before = self.redis.values['rate_limit:comments:42:attempts']
        with self.assertRaises(HTTPException):
            await rate_limit(self.request, 'comments', 5, 60, 60, '42')
        self.assertEqual(self.redis.values['rate_limit:comments:42:attempts'], before)


if __name__ == '__main__':
    unittest.main()
