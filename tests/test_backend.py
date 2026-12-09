"""Backend tests (no network, no Azure OpenAI/YouTube calls).

Run:  python -m unittest tests.test_backend -v
Also runs against real Table Storage code if an emulator is reachable:
      AZURITE=1 python -m unittest tests.test_backend -v   (start `azurite` first)
"""
import os
import time
import unittest

from backend import handlers
from backend.store import AzureStore, MemoryStore
from core.text_cleaner import TextCleaner
from core.youtube_client import YouTubeClient, YouTubeError

EMULATOR = (
    "DefaultEndpointsProtocol=http;AccountName=devstoreaccount1;"
    "AccountKey=Eby8vdM02xNOcqFlqUwJPLlmEtlCDXJ1OUzFT50uSRZ6IFsuFq2UVErCz4I6tq/K1SZFPTOtr/KBHBeksoGMGw==;"
    "TableEndpoint=http://127.0.0.1:10002/devstoreaccount1;"
)


class FakeYT:
    def __init__(self, comments=None, error=None):
        self.comments, self.error = comments if comments is not None else [{"text": "great", "likes": 1}], error

    def fetch_total_comments(self, vid):
        return 99

    def fetch_comments(self, vid, max_comments=None):
        if self.error:
            raise self.error
        return self.comments


class FakeService:
    def __init__(self, boom=False):
        self.boom = boom

    def analyze(self, comments, progress=None):
        if self.boom:
            raise ValueError("secret internal detail")
        progress("analyzing", 5, 10)
        progress("analyzing", 10, 10)
        return {"analyzed": len(comments), "raw_counts": {"Positive": len(comments)}}


def deps(yt=None, service=None):
    return handlers.Deps(yt or FakeYT(), service or FakeService())


URL = "https://www.youtube.com/watch?v=abcdefghijk"


class StoreContract:
    """Behaviour every store implementation must have."""

    def make_store(self):
        raise NotImplementedError

    def setUp(self):
        self.store = self.make_store()
        self.vid = "v" + str(time.time_ns())          # unique per test (shared emulator table)
        self.url = f"https://www.youtube.com/watch?v={self.vid}"

    def test_bad_url(self):
        status, body, enq = handlers.start_job(self.store, "c", "https://example.com/x")
        self.assertEqual((status, enq), (400, None))

    def test_full_flow_and_cache(self):
        status, body, enq = handlers.start_job(self.store, "c", self.url)
        self.assertEqual(status, 202)
        self.assertEqual(body["job_id"], enq)
        self.assertEqual(handlers.job_status(self.store, enq)[1]["status"], "running")

        handlers.process_job(self.store, deps(), enq, min_interval=0)
        code, st = handlers.job_status(self.store, enq)
        self.assertEqual(code, 200)
        self.assertEqual(st["status"], "done")
        self.assertEqual(st["result"]["video_total_comments"], 99)
        self.assertEqual(st["result"]["analyzed"], 1)

        # second request: served from cache, nothing to enqueue
        status, body, enq2 = handlers.start_job(self.store, "c", self.url)
        self.assertEqual((status, enq2), (200, None))
        self.assertEqual(handlers.job_status(self.store, body["job_id"])[1]["status"], "done")

    def test_second_request_joins_running_job(self):
        _, b1, e1 = handlers.start_job(self.store, "c", self.url)
        status, b2, e2 = handlers.start_job(self.store, "other", self.url)
        self.assertEqual((status, b2["job_id"], e2), (200, b1["job_id"], None))

    def test_progress_is_written(self):
        _, _, jid = handlers.start_job(self.store, "c", self.url)
        seen = []
        orig = self.store.update_job

        def spy(job_id, **f):
            if "progress" in f:
                seen.append(f["progress"]["stage"])
            return orig(job_id, **f)
        self.store.update_job = spy
        handlers.process_job(self.store, deps(), jid, min_interval=0)
        self.assertIn("fetching", seen)
        self.assertIn("analyzing", seen)

    def test_user_safe_errors_shown(self):
        _, _, jid = handlers.start_job(self.store, "c", self.url)
        handlers.process_job(self.store, deps(yt=FakeYT(error=YouTubeError("Comments are disabled"))), jid)
        st = handlers.job_status(self.store, jid)[1]
        self.assertEqual((st["status"], st["error"]), ("error", "Comments are disabled"))
        # running pointer cleared so the user can retry
        self.assertIsNone(self.store.find_running(self.vid))

    def test_internal_errors_are_hidden(self):
        _, _, jid = handlers.start_job(self.store, "c", self.url)
        handlers.process_job(self.store, deps(service=FakeService(boom=True)), jid)
        st = handlers.job_status(self.store, jid)[1]
        self.assertEqual(st["error"], handlers.MSG_FAILED)
        self.assertNotIn("secret", st["error"])

    def test_no_comments(self):
        _, _, jid = handlers.start_job(self.store, "c", self.url)
        handlers.process_job(self.store, deps(yt=FakeYT(comments=[])), jid)
        self.assertEqual(handlers.job_status(self.store, jid)[1]["status"], "error")

    def test_duplicate_queue_message_is_ignored(self):
        _, _, jid = handlers.start_job(self.store, "c", self.url)
        handlers.process_job(self.store, deps(), jid)
        calls = []
        handlers.process_job(self.store, deps(service=type("S", (), {"analyze": lambda *a, **k: calls.append(1)})()), jid)
        self.assertEqual(calls, [])

    def test_unknown_job(self):
        self.assertEqual(handlers.job_status(self.store, "nope")[0], 404)

    def test_hourly_rate_limit(self):
        client = "client" + self.vid
        codes = []
        for i in range(4):
            u = f"https://www.youtube.com/watch?v={self.vid}{i}"
            codes.append(handlers.start_job(self.store, client, u, hourly=3)[0])
        self.assertEqual(codes, [202, 202, 202, 429])

    def test_daily_global_limit_and_cache_is_free(self):
        # cached video does not consume quota
        _, _, jid = handlers.start_job(self.store, "c", self.url)
        handlers.process_job(self.store, deps(), jid)
        for _ in range(5):
            self.assertEqual(handlers.start_job(self.store, "c", self.url, hourly=1, daily=1)[0], 200)

    def test_global_limit_message(self):
        base = "g" + str(time.time_ns())
        r = [handlers.start_job(self.store, f"c{i}", f"https://www.youtube.com/watch?v={base}{i}", daily=2)
             for i in range(3)]
        self.assertEqual([x[0] for x in r], [202, 202, 429]) if self.fresh_global() else None

    def fresh_global(self):
        return isinstance(self.store, MemoryStore)   # shared emulator may hold today's counter

    def test_unlimited_when_zero(self):
        for i in range(5):
            u = f"https://www.youtube.com/watch?v={self.vid}{i}"
            self.assertEqual(handlers.start_job(self.store, "c", u, hourly=0, daily=0)[0], 202)

    def test_purge_removes_old_data(self):
        _, _, jid = handlers.start_job(self.store, "c", self.url)
        handlers.process_job(self.store, deps(), jid)
        self.assertGreaterEqual(self.store.purge(older_than_days=-1), 2)   # everything is "old"
        self.assertIsNone(self.store.get_job(jid))
        self.assertIsNone(self.store.get_cache(self.vid, 30))


class MemoryStoreTests(StoreContract, unittest.TestCase):
    def make_store(self):
        return MemoryStore()


@unittest.skipUnless(os.getenv("AZURITE"), "set AZURITE=1 and run `azurite` to test Table Storage")
class AzureStoreTests(StoreContract, unittest.TestCase):
    def make_store(self):
        return AzureStore(os.getenv("AZURE_STORAGE_TEST_CONNECTION", EMULATOR), table_name="sentiviewtest")


class YouTubeErrorTests(unittest.TestCase):
    def _fetch(self, payload):
        from unittest import mock
        resp = mock.Mock(); resp.json.return_value = payload
        with mock.patch("core.youtube_client.requests.get", return_value=resp):
            return YouTubeClient("key").fetch_comments("vid")

    def test_error_messages_are_plain_text(self):
        html = {"error": {"message": "<code><a href='x'>videoId</a></code> not found",
                          "errors": [{"reason": "videoNotFound"}]}}
        with self.assertRaises(YouTubeError) as cm:
            self._fetch(html)
        self.assertEqual(str(cm.exception), "Video not found.")

    def test_unknown_error_is_generic(self):
        with self.assertRaises(YouTubeError) as cm:
            self._fetch({"error": {"message": "<b>internal</b>", "errors": [{"reason": "weird"}]}})
        self.assertNotIn("<", str(cm.exception))

    def test_replies_and_likes_are_collected(self):
        out = self._fetch({"items": [{"snippet": {"topLevelComment": {"snippet": {"textDisplay": "a", "likeCount": 3}}},
                                      "replies": {"comments": [{"snippet": {"textDisplay": "b", "likeCount": 1}}]}}]})
        self.assertEqual(out, [{"text": "a", "likes": 3}, {"text": "b", "likes": 1}])


class CleanerAndParsingTests(unittest.TestCase):
    def test_video_ids(self):
        f = YouTubeClient.extract_video_id
        self.assertEqual(f("https://www.youtube.com/watch?v=5i2Hn8OG94o&t=18s"), "5i2Hn8OG94o")
        self.assertEqual(f("https://youtu.be/abc123?t=2"), "abc123")
        self.assertEqual(f("https://www.youtube.com/shorts/xyz"), "xyz")
        with self.assertRaises(ValueError):
            f("https://www.youtube.com/")

    def test_cleaner_keeps_emoji_meaning_and_short_comments(self):
        out = TextCleaner.clean([
            {"text": "❤️", "likes": 1},
            {"text": "बकवास", "likes": 0},
            {"text": "https://spam.example.com", "likes": 0},
            {"text": "Great video!", "likes": 2},
            {"text": "great video!", "likes": 9},      # duplicate, keep most-liked
            {"text": "...", "likes": 0},
        ])
        texts = [c["text"] for c in out]
        self.assertEqual(len(out), 3)
        self.assertTrue(any("red heart" in t for t in texts))
        self.assertIn("बकवास", texts)
        self.assertEqual([c["likes"] for c in out if c["text"].lower() == "great video!"], [9])


if __name__ == "__main__":
    unittest.main()
