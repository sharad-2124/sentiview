import requests
from urllib.parse import urlparse, parse_qs

API = "https://www.googleapis.com/youtube/v3"


import logging

log = logging.getLogger("sentiview")

_FRIENDLY = {
    "videoNotFound": "Video not found.",
    "commentsDisabled": "Comments are turned off for this video.",
    "quotaExceeded": "Sentiview has reached its daily YouTube limit. Please try again tomorrow.",
    "forbidden": "YouTube did not allow access to this video's comments.",
}


class YouTubeError(RuntimeError):
    """YouTube API refused the request (comments disabled, quota, bad key...)."""


class YouTubeClient:

    def __init__(self, api_key):
        self.api_key = api_key

    @staticmethod
    def extract_video_id(url):
        u = urlparse(url)
        if u.hostname and u.hostname.endswith("youtu.be"):
            return u.path.lstrip("/")
        if u.path.startswith(("/shorts/", "/live/", "/embed/")):
            return u.path.split("/")[2]
        v = parse_qs(u.query).get("v")
        if not v:
            raise ValueError("Could not find a video id in URL")
        return v[0]

    def fetch_total_comments(self, video_id):
        """Real comment count of the video (for 'N of M'), or None."""
        try:
            r = requests.get(f"{API}/videos", params={
                "part": "statistics", "id": video_id, "key": self.api_key,
            }, timeout=15).json()
            return int(r["items"][0]["statistics"]["commentCount"])
        except Exception:
            return None

    def fetch_comments(self, video_id, max_comments=None):
        """Top comments by relevance, including inline replies.
        Returns [{"text": str, "likes": int}]."""
        comments = []
        next_page = None

        while True:
            params = {
                "part": "snippet,replies",
                "videoId": video_id,
                "maxResults": 100,
                "order": "relevance",
                "textFormat": "plainText",
                "key": self.api_key,
                "pageToken": next_page,
            }
            r = requests.get(f"{API}/commentThreads", params=params, timeout=30).json()

            if "error" in r:
                err = r["error"]
                reason = (err.get("errors") or [{}])[0].get("reason")
                log.warning("[youtube] API error reason=%s message=%s", reason, err.get("message"))
                raise YouTubeError(_FRIENDLY.get(
                    reason, "YouTube could not provide comments for this video."))

            for item in r.get("items", []):
                top = item["snippet"]["topLevelComment"]["snippet"]
                comments.append({"text": top["textDisplay"], "likes": top.get("likeCount", 0)})
                for rep in item.get("replies", {}).get("comments", []):
                    s = rep["snippet"]
                    comments.append({"text": s["textDisplay"], "likes": s.get("likeCount", 0)})

            next_page = r.get("nextPageToken")

            if max_comments and len(comments) >= max_comments:
                return comments[:max_comments]
            if not next_page:
                break

        return comments
