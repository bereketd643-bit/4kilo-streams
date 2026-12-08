#!/usr/bin/env python3
"""Find which official Ethiopian YouTube channels are live right now.

Reads youtube-channels.json (the stations' official channels) and writes
youtube-live.json with the ones streaming live, so the app only shows
channels that will actually play. Runs on GitHub every 15 minutes.
"""
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError
from urllib.request import Request, urlopen

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
HEADERS = {"User-Agent": UA, "Accept-Language": "en-US,en;q=0.9", "Cookie": "CONSENT=YES+1; SOCS=CAI"}


def get(url):
    with urlopen(Request(url, headers=HEADERS), timeout=20) as r:
        return r.status, r.read().decode("utf-8", "replace")


def live_video(channel):
    """The id of the channel's live stream, or None when it is not live."""
    _, html = get(f"https://www.youtube.com/channel/{channel}/live")
    m = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', html)
    if not m:
        return None  # the page points back to the channel: nothing live
    if '"isUpcoming":true' in html or "LIVE_STREAM_OFFLINE" in html:
        return None  # a scheduled stream that hasn't started
    return m.group(1)


def embeddable(video):
    """YouTube's oEmbed answers 401 when the owner doesn't allow playing it in other apps."""
    try:
        status, _ = get(f"https://www.youtube.com/oembed?url=https://www.youtube.com/watch?v={video}&format=json")
        return status == 200
    except HTTPError:
        return False
    except Exception:
        return True


def main():
    with open("youtube-channels.json", encoding="utf-8") as f:
        channels = json.load(f)

    def check(c):
        try:
            v = live_video(c["channel"])
            return c, v, (embeddable(v) if v else None), None
        except Exception as e:
            return c, None, None, e

    with ThreadPoolExecutor(8) as ex:
        results = list(ex.map(check, channels))
    errors = [r for r in results if r[3]]
    if len(errors) > len(channels) // 2:
        sys.exit(f"YouTube could not be read ({len(errors)} errors); keeping the previous list")

    live = [{"n": c["name"], "l": c["logo"], "yt": v, "e": bool(e), "lg": c.get("lang", []), "ch": c["channel"]}
            for c, v, e, err in results if v]
    print(f"Live now: {len(live)} of {len(channels)}: "
          + ", ".join(x["n"] + ("" if x["e"] else " (YouTube app only)") for x in live))
    try:
        with open("youtube-live.json", encoding="utf-8") as f:
            if json.load(f).get("live") == live:
                print("No change")
                return
    except Exception:
        pass
    data = {"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "checked": len(channels), "live": live}
    with open("youtube-live.json", "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))


if __name__ == "__main__":
    main()
