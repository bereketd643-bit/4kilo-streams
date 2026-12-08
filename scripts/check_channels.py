#!/usr/bin/env python3
"""Build channels.json for 4kilo Streams.

Takes channels from the free iptv-org database, keeps Ethiopian channels (made
in Ethiopia or broadcasting in an Ethiopian language), news, sports and
entertainment channels, tests every stream, and keeps only the ones that
answer with a real, playable HLS playlist. Each channel gets a logo from
iptv-org's logo list, then logos-extra.json, then the channel website's icon.
"""
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

API = os.environ.get("IPTV_API", "https://iptv-org.github.io/api/")
OUT = os.environ.get("OUT", "channels.json")
EXTRA_LOGOS = os.environ.get("EXTRA_LOGOS", "logos-extra.json")
EXTRA_STREAMS = os.environ.get("EXTRA_STREAMS", "extra-streams.m3u")
PLAYLISTS = os.environ.get("IPTV_PLAYLISTS", "https://iptv-org.github.io/iptv/")
# More Ethiopian sources: iptv-org's country and language playlists catch streams
# that are not linked to a channel in the database
ET_PLAYLISTS = ["countries/et.m3u", "languages/amh.m3u", "languages/orm.m3u", "languages/gaz.m3u",
                "languages/tir.m3u", "languages/som.m3u", "languages/aar.m3u", "languages/sid.m3u"]
TIMEOUT = float(os.environ.get("TIMEOUT", "12"))
WORKERS = int(os.environ.get("WORKERS", "64"))
DEFAULT_UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36"
ET_FIRST = ["ebc", "fana", "walta", "addis", "ebs", "oromia", "obn", "amhara", "tigrai", "dimtsi", "somali", "afar", "sidama", "southern"]

# Ethiopian languages (ISO 639-3): Amharic, Oromo, Tigrinya, Somali, Afar, Sidamo, Wolaytta, Gurage, Hadiyya
ETH_LANGS = {"amh", "orm", "gaz", "hae", "tir", "som", "aar", "sid", "wal", "sgw", "hdy"}
CATS = {
    "et": {"label": "Ethiopia", "match": lambda c: c.get("country") == "ET" or bool(c.get("_langs", set()) & ETH_LANGS)},
    "news": {"label": "News", "match": lambda c: "news" in (c.get("categories") or [])},
    "sports": {"label": "Sports", "match": lambda c: "sports" in (c.get("categories") or [])},
    "ent": {"label": "Entertainment", "match": lambda c: "entertainment" in (c.get("categories") or [])},
}
# Well-known channels go to the top of their tab
TOP = {
    "news": ["al jazeera", "dw ", "dw english", "france 24", "euronews", "africanews", "trt world", "cgtn",
             "nhk world", "sky news", "bbc", "cnn", "abc news", "bloomberg", "arise", "newsmax", "cbs news", "nbc news"],
    "sports": ["red bull", "fifa", "olympic", "nba", "wwe", "espn", "bein", "supersport", "fight", "motorvision",
               "trace sport", "sportitalia", "fuel tv", "stadium"],
    "ent": ["trace", "mtv", "afro", "nollywood", "comedy", "fashion", "vevo", "movie", "film"],
}
QUALITY_RANK = {"2160p": 6, "1440p": 5, "1080p": 4, "720p": 3, "576p": 2, "480p": 1}


def get_json(name):
    with urlopen(Request(API + name, headers={"User-Agent": DEFAULT_UA}), timeout=60) as r:
        return json.load(r)


def fetch(url, ua=None, ref=None, limit=262144):
    headers = {"User-Agent": ua or DEFAULT_UA, "Accept": "*/*"}
    if ref:
        headers["Referer"] = ref
        headers["Origin"] = "{0.scheme}://{0.netloc}".format(urlparse(ref))
    with urlopen(Request(url, headers=headers), timeout=TIMEOUT) as r:
        body = r.read(limit).decode("utf-8", "replace")
        return r.status, r.headers, body, r.geturl()


def parse_m3u(text):
    """Return stream dicts from an M3U playlist, with name, logo and headers."""
    out, info, opts = [], None, {}
    for line in text.splitlines():
        line = line.strip()
        if line.startswith("#EXTINF"):
            attrs = dict(re.findall(r'([\w-]+)="([^"]*)"', line))
            raw = line.rsplit(",", 1)[-1].strip()
            quality = (re.search(r"\((\d{3,4}p)\)", raw) or [None, ""])[1]
            labels = re.findall(r"\[([^\]]+)\]", raw)
            name = re.sub(r"\s*\(.*?\)|\s*\[.*?\]", "", raw).strip()
            info, opts = {"name": name, "logo": attrs.get("tvg-logo", ""), "tvg": attrs.get("tvg-id", ""),
                          "quality": quality, "labels": labels}, {}
        elif line.startswith("#EXTVLCOPT:"):
            k, _, v = line[11:].partition("=")
            opts[k.strip().lower()] = v.strip()
        elif line and not line.startswith("#") and info:
            out.append(dict(info, url=line, user_agent=opts.get("http-user-agent"),
                            referrer=opts.get("http-referrer") or opts.get("http-referer")))
            info = None
    return out


def get_text(url):
    with urlopen(Request(url, headers={"User-Agent": DEFAULT_UA}), timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def check_stream(s):
    """Return (ok, web_playable, note). A stream passes when its playlist loads
    and, for a master playlist, its first variant lists media segments."""
    url = s["url"]
    try:
        status, headers, body, final = fetch(url, s.get("user_agent"), s.get("referrer"))
        if status >= 400:
            return False, False, f"http {status}"
        ctype = (headers.get("Content-Type") or "").lower()
        if "#EXTM3U" not in body:
            if ctype.startswith("video/"):
                return True, False, "direct video"
            return False, False, "not a playlist"
        cors = headers.get("Access-Control-Allow-Origin") in ("*",)
        if "#EXT-X-STREAM-INF" in body:
            lines = body.splitlines()
            variant = None
            for i, line in enumerate(lines):
                if line.startswith("#EXT-X-STREAM-INF"):
                    for nxt in lines[i + 1:]:
                        if nxt.strip() and not nxt.startswith("#"):
                            variant = urljoin(final, nxt.strip())
                            break
                    break
            if not variant:
                return False, False, "empty master playlist"
            st2, h2, b2, _ = fetch(variant, s.get("user_agent"), s.get("referrer"))
            if st2 >= 400 or "#EXTINF" not in b2:
                return False, False, "variant has no segments"
            cors = cors and h2.get("Access-Control-Allow-Origin") == "*"
        elif "#EXTINF" not in body:
            return False, False, "no segments"
        web = cors and url.startswith("https://") and not s.get("user_agent") and not s.get("referrer")
        return True, web, "ok"
    except HTTPError as e:
        return False, False, f"http {e.code}"
    except Exception as e:  # timeouts, broken connections, bad chunked replies...
        return False, False, type(e).__name__


def pick_logo(channel_id, logos_by_channel, extra, website):
    if channel_id in extra:
        return extra[channel_id]
    best, best_score = None, -1
    for lg in logos_by_channel.get(channel_id, []):
        if (lg.get("format") or "").upper() == "AVIF":
            continue
        w, h = lg.get("width") or 0, lg.get("height") or 0
        score = (2 if lg.get("feed") is None else 0) + (1 if lg.get("in_use", True) else 0)
        score += 1 if w and h and 0.6 <= w / h <= 1.8 else 0
        score += 1 if w >= 128 else 0
        if score > best_score:
            best, best_score = lg.get("url"), score
    if best:
        return best
    if website:
        host = urlparse(website).netloc
        if host:
            return f"https://www.google.com/s2/favicons?domain={host}&sz=128"
    return ""


def rank_key(cat, name, quality):
    n = name.lower()
    top = ET_FIRST if cat == "et" else TOP.get(cat, [])
    idx = next((i for i, t in enumerate(top) if t in n), len(top))
    return (idx, -QUALITY_RANK.get(quality or "", 0), n)


def main():
    t0 = time.time()
    channels = {c["id"]: c for c in get_json("channels.json")}
    streams = get_json("streams.json")
    logos = get_json("logos.json")
    for fd in get_json("feeds.json"):
        ch = channels.get(fd.get("channel"))
        if ch is not None:
            ch.setdefault("_langs", set()).update(fd.get("languages") or [])
    try:
        blocked = {b["channel"] for b in get_json("blocklist.json")}
    except Exception:
        blocked = set()
    extra = {}
    if os.path.exists(EXTRA_LOGOS):
        with open(EXTRA_LOGOS, encoding="utf-8") as f:
            extra = {k: v for k, v in json.load(f).items() if not k.startswith("_")}

    logos_by_channel = {}
    for lg in logos:
        logos_by_channel.setdefault(lg.get("channel"), []).append(lg)

    # Streams for channels we want
    wanted = []
    for s in streams:
        cid = s.get("channel")
        ch = channels.get(cid)
        if not ch or cid in blocked or ch.get("is_nsfw") or ch.get("closed"):
            continue
        if "youtube.com" in s["url"] or "youtu.be" in s["url"]:
            continue
        cats = [k for k, v in CATS.items() if v["match"](ch)]
        if cats:
            wanted.append((s, ch, cats))
    # Extra Ethiopian streams from playlists (and extra-streams.m3u in this repo)
    seen_urls = {w[0]["url"] for w in wanted}
    extra_items = []
    for name in ET_PLAYLISTS:
        try:
            extra_items += parse_m3u(get_text(PLAYLISTS + name))
        except Exception as e:
            print(f"Could not read {name}: {e}")
    if os.path.exists(EXTRA_STREAMS):
        with open(EXTRA_STREAMS, encoding="utf-8") as f:
            extra_items += parse_m3u(f.read())
    added = 0
    for it in extra_items:
        url = it["url"]
        if url in seen_urls or "youtube.com" in url or "youtu.be" in url:
            continue
        cid = it["tvg"].split("@")[0] if it["tvg"] else ""
        base = channels.get(cid)
        if base and (cid in blocked or base.get("is_nsfw") or base.get("closed")):
            continue
        ch = dict(base) if base else {"id": "x:" + it["name"].lower(), "name": it["name"], "country": "ET",
                                     "categories": [], "website": None}
        ch["_langs"] = set(base.get("_langs", set())) if base else set()
        ch["_logo"] = it["logo"]
        cats = sorted(set(["et"] + [k for k, v in CATS.items() if k != "et" and v["match"](ch)]))
        s = {"url": url, "user_agent": it["user_agent"], "referrer": it["referrer"], "quality": it["quality"],
             "labels": it["labels"], "feed": None, "title": it["name"]}
        wanted.append((s, ch, cats))
        seen_urls.add(url)
        added += 1
    print(f"Added {added} extra Ethiopian streams from playlists", flush=True)

    print(f"Testing {len(wanted)} streams for {len({w[1]['id'] for w in wanted})} channels...", flush=True)

    with ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(lambda w: check_stream(w[0]), wanted))

    # Best working stream per channel
    best = {}
    for (s, ch, cats), (ok, web, note) in zip(wanted, results):
        if not ok:
            continue
        cur = best.get(ch["id"])
        score = (web, QUALITY_RANK.get(s.get("quality") or "", 0))
        if cur is None or score > cur[0]:
            best[ch["id"]] = (score, s, ch, cats, web)

    out = {k: [] for k in CATS}
    for cid, (_, s, ch, cats, web) in best.items():
        name = ch["name"]
        feed = s.get("feed")
        title = s.get("title") or ""
        if feed and title and title.lower() != name.lower() and name.lower() in title.lower():
            name = re.sub(r"\s*\(.*?\)|\s*\[.*?\]", "", title).strip() or name
        item = {
            "n": name,
            "l": pick_logo(cid, logos_by_channel, extra, ch.get("website")) or ch.get("_logo", ""),
            "u": s["url"],
            "q": s.get("quality") or "",
            "t": s.get("labels") or [],
            "w": bool(web),
        }
        langs = sorted(ch.get("_langs", set()) & ETH_LANGS)
        if langs:
            item["lg"] = sorted({"orm" if x in ("gaz", "hae") else x for x in langs})
        if s.get("user_agent"):
            item["ua"] = s["user_agent"]
        if s.get("referrer"):
            item["ref"] = s["referrer"]
        for c in cats:
            out[c].append(item)

    for c in out:
        out[c].sort(key=lambda it: rank_key(c, it["n"], it["q"]))

    data = {
        "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tested": len(wanted),
        "working": len(best),
        "categories": [{"k": k, "label": v["label"], "channels": out[k]} for k, v in CATS.items()],
    }
    if not best:
        sys.exit("No working channels found; keeping the previous channels.json")
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    no_logo = sorted({it["n"] for c in out.values() for it in c if not it["l"]})
    print(f"Working channels: {len(best)} of {len({w[1]['id'] for w in wanted})} "
          f"({', '.join(f'{k}={len(v)}' for k, v in out.items())}) in {time.time() - t0:.0f}s")
    print(f"Channels without a logo ({len(no_logo)}): {', '.join(no_logo[:80])}")


if __name__ == "__main__":
    main()
