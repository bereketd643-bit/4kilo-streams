#!/usr/bin/env python3
"""Build channels.json for 4kilo Streams.

Combines several free, public sources:
  - the iptv-org database (streams.json) and its Ethiopian country/language playlists
  - every Ethiopian link in iptv-org's history and in public copies (forks) of it
  - the Free-TV playlist (only mainstream channels that are free to watch)
  - public playlists listed in sources.txt (only their Ethiopian channels are used)
  - extra-streams.m3u in this repo (your own links)
Then it tests every stream: the playlist must load, a variant must list video
segments, and the first segment must download. Geo-blocked, YouTube and Twitch
links are skipped, and so are links into private paid IPTV accounts. Each
channel keeps up to 5 working links so the player can
switch to a backup when one fails.
"""
import json
import os
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlparse
from urllib.request import Request, urlopen

API = os.environ.get("IPTV_API", "https://iptv-org.github.io/api/")
PLAYLISTS = os.environ.get("IPTV_PLAYLISTS", "https://iptv-org.github.io/iptv/")
FREE_TV = os.environ.get("FREE_TV", "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlist.m3u8")
OUT = os.environ.get("OUT", "channels.json")
EXTRA_LOGOS = os.environ.get("EXTRA_LOGOS", "logos-extra.json")
EXTRA_STREAMS = os.environ.get("EXTRA_STREAMS", "extra-streams.m3u")
SOURCES = os.environ.get("SOURCES", "sources.txt")
SITE_STREAMS = os.environ.get("SITE_STREAMS", "site-streams.json")
GH_TOKEN = os.environ.get("GITHUB_TOKEN", "")
HISTORY_PATHS = ["streams/et.m3u", "channels/et.m3u"]
HISTORY_PAGES = int(os.environ.get("HISTORY_PAGES", "3"))
TIMEOUT = float(os.environ.get("TIMEOUT", "12"))
WORKERS = int(os.environ.get("WORKERS", "96"))
MAX_LINKS = 5
DEFAULT_UA = "Mozilla/5.0 (Linux; Android 13) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36"

ET_PLAYLISTS = ["countries/et.m3u", "languages/amh.m3u", "languages/tir.m3u", "languages/som.m3u"]
# Ethiopian languages (ISO 639-3): Amharic, Oromo, Tigrinya, Somali, Afar, Sidamo, Wolaytta, Gurage, Hadiyya
ETH_LANGS = {"amh", "orm", "gaz", "hae", "tir", "som", "aar", "sid", "wal", "sgw", "hdy"}


def has(cat):
    return lambda c: cat in (c.get("categories") or [])


CATS = {
    "et": {"label": "Ethiopia", "match": lambda c: c.get("country") == "ET" or bool(c.get("_langs", set()) & ETH_LANGS)},
    "news": {"label": "News", "match": has("news")},
    "sports": {"label": "Sports", "match": has("sports")},
    "ent": {"label": "Entertainment", "match": lambda c: bool({"entertainment", "series", "comedy"} & set(c.get("categories") or []))},
    "movies": {"label": "Movies", "match": has("movies")},
    "music": {"label": "Music", "match": has("music")},
    "kids": {"label": "Kids", "match": lambda c: bool({"kids", "animation"} & set(c.get("categories") or []))},
    "docs": {"label": "Documentary", "match": lambda c: bool({"documentary", "science", "outdoor"} & set(c.get("categories") or []))},
}
# Used when a channel from another playlist isn't in the iptv-org database
KEYWORDS = [("news", r"news|info|noticias|nachrichten|haber"), ("sports", r"sport|esport|fight|racing|golf|tennis|football|soccer"),
            ("movies", r"movie|cinema|film|kino|cine"), ("music", r"music|hits|mtv|radio|vevo|trace"),
            ("kids", r"kids|junior|cartoon|toon|baby|nick"), ("docs", r"docu|history|nature|wild|science|travel")]
ET_FIRST = ["ebc", "fana", "walta", "addis", "ebs", "oromia", "obn", "amhara", "tigrai", "dimtsi", "somali", "afar", "sidama", "southern"]
TOP = {
    "news": ["al jazeera", "dw ", "dw english", "france 24", "euronews", "africanews", "trt world", "cgtn",
             "nhk world", "sky news", "bbc", "cnn", "abc news", "bloomberg", "arise", "newsmax", "cbs news", "nbc news"],
    "sports": ["red bull", "fifa", "olympic", "nba", "wwe", "espn", "bein", "supersport", "fight", "motorvision",
               "trace sport", "sportitalia", "fuel tv", "stadium"],
    "ent": ["trace", "mtv", "afro", "nollywood", "comedy", "fashion", "vevo", "movie", "film"],
    "music": ["trace", "mtv", "afro", "vevo", "hits"],
    "kids": ["cartoon", "kids", "junior"],
    "docs": ["nat geo", "discovery", "history", "docu"],
}
QUALITY_RANK = {"2160p": 6, "1440p": 5, "1080p": 4, "720p": 3, "576p": 2, "480p": 1}
SKIP_URL = re.compile(r"youtube\.com|youtu\.be|twitch\.tv", re.I)
# Links into private IPTV subscriptions (Xtream-style user/password paths): never used
PRIVATE_URL = re.compile(r"/(live|movie|series)/[^/]+/[^/]+/\d+|get\.php|player_api|username=|password=|/play/[^/]+/[^/]+/\d", re.I)
# Unmistakably Ethiopian TV names for playlists without ids. Short names shared with
# foreign channels (Korean EBS, Indian ETV, Bosnian OBN, Omani OMN...) are left out on purpose.
ET_NAMES = ["fanatv", "waltatv", "amharatv", "addistv", "ahadutv", "kanatv", "nahootv", "balagerutv", "ashamtv",
            "ebctv", "etvzena", "etvmezinagna", "etvlanguages", "etventertainment", "merejatv", "nesihatv", "minbertv",
            "dimtsiweyane", "tigraitv", "obngaammee", "oromiabroadcastingnetwork", "oromiamedianetwork", "ltvethiopia",
            "jtvethiopia", "nbcethiopia", "esattv", "ebscinema", "ebsmusika", "addismedianetwork", "artstvethiopia",
            "afrihealthtv", "eotctv", "abbaytv", "somaliregiontv", "wolaitatv", "bisrattv", "zawyatv", "harimatv", "daewatv"]
# Radio stations and restreams of paid satellite services are not used
NOT_TV = re.compile(r"radio|\bfm\b|raadiyoo|dstv|quran|qur'an|podcast", re.I)


# ---------- fetching ----------
def get_json(name):
    with urlopen(Request(API + name, headers={"User-Agent": DEFAULT_UA}), timeout=60) as r:
        return json.load(r)


def get_text(url):
    with urlopen(Request(url, headers={"User-Agent": DEFAULT_UA}), timeout=60) as r:
        return r.read().decode("utf-8", "replace")


def fetch(url, ua=None, ref=None, limit=262144, rng=None):
    headers = {"User-Agent": ua or DEFAULT_UA, "Accept": "*/*"}
    if ref:
        headers["Referer"] = ref
        headers["Origin"] = "{0.scheme}://{0.netloc}".format(urlparse(ref))
    if rng:
        headers["Range"] = rng
    with urlopen(Request(url, headers=headers), timeout=TIMEOUT) as r:
        body = r.read(limit)
        return r.status, r.headers, body, r.geturl()


def first_uri(text, after):
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(after):
            for nxt in lines[i + 1:]:
                if nxt.strip() and not nxt.startswith("#"):
                    return nxt.strip()
    return None


def last_uri(text, after):
    """The newest media segment: live playlists with replay (DVR) drop their oldest segments."""
    found, lines = None, text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(after):
            for nxt in lines[i + 1:]:
                if nxt.strip() and not nxt.startswith("#"):
                    found = nxt.strip()
                    break
    return found


def official_page_streams():
    """Streams that stations publish on their own websites (site-streams.json).
    The page is read on every run, so a new stream link is picked up automatically."""
    out = []
    if not os.path.exists(SITE_STREAMS):
        return out
    with open(SITE_STREAMS, encoding="utf-8") as f:
        sites = json.load(f)
    m3u8 = re.compile(r"https?:[^\"'\s<>]+?\.m3u8[^\"'\s<>]*")
    for site in sites:
        try:
            html = get_text(site["page"]).replace("\\/", "/")
        except Exception as e:
            print(f"Could not read {site['page']}: {e}")
            continue
        urls = m3u8.findall(html)
        # Players embedded from Rumble (used by Mereja TV)
        for emb in re.findall(r"https://rumble\.com/embed/[\w]+/?", html):
            try:
                urls += m3u8.findall(get_text(emb).replace("\\/", "/"))
            except Exception:
                pass
        for u in dict.fromkeys(urls):
            out.append({"name": site["name"], "logo": site.get("logo", ""), "tvg": site.get("id", ""), "group": "",
                        "quality": "", "labels": [], "url": u, "user_agent": None, "referrer": None})
        print(f"{site['name']}: {len(set(urls))} stream links on its official page")
    return out


def check_stream(s):
    """Return (ok, web_playable). The playlist must load, a variant must list
    segments, and the first video segment must download."""
    url, ua, ref = s["url"], s.get("user_agent"), s.get("referrer")
    try:
        status, headers, body, final = fetch(url, ua, ref)
        text = body.decode("utf-8", "replace")
        if status >= 400:
            return False, False
        if "#EXTM3U" not in text:
            return (headers.get("Content-Type") or "").lower().startswith("video/"), False
        cors = headers.get("Access-Control-Allow-Origin") == "*"
        if "#EXT-X-STREAM-INF" in text:
            variant = first_uri(text, "#EXT-X-STREAM-INF")
            if not variant:
                return False, False
            st, h, b, final = fetch(urljoin(final, variant), ua, ref)
            text = b.decode("utf-8", "replace")
            if st >= 400:
                return False, False
            cors = cors and h.get("Access-Control-Allow-Origin") == "*"
        seg = last_uri(text, "#EXTINF")
        if not seg:
            return False, False
        st, h, b, _ = fetch(urljoin(final, seg), ua, ref, limit=4096, rng="bytes=0-4095")
        if st >= 400 or len(b) < 188:
            return False, False
        cors = cors and h.get("Access-Control-Allow-Origin") == "*"
        web = cors and url.startswith("https://") and not ua and not ref
        return True, web
    except Exception:  # timeouts, broken connections, bad replies...
        return False, False


# ---------- playlists ----------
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
            if "Ⓖ" in raw:
                labels.append("Geo-blocked")
            name = re.sub(r"\s*\(.*?\)|\s*\[.*?\]|[ⓈⓉⓎⒼⒹⓂ]", "", raw).strip()
            info, opts = {"name": name, "logo": attrs.get("tvg-logo", ""), "tvg": attrs.get("tvg-id", ""),
                          "group": attrs.get("group-title", ""), "quality": quality, "labels": labels}, {}
        elif line.startswith("#EXTVLCOPT:"):
            k, _, v = line[11:].partition("=")
            opts[k.strip().lower()] = v.strip()
        elif line and not line.startswith("#") and info:
            out.append(dict(info, url=line, user_agent=opts.get("http-user-agent"),
                            referrer=opts.get("http-referrer") or opts.get("http-referer")))
            info = None
    return out


def norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def gh_api(url):
    headers = {"User-Agent": DEFAULT_UA, "Accept": "application/vnd.github+json"}
    if GH_TOKEN:
        headers["Authorization"] = "Bearer " + GH_TOKEN
    with urlopen(Request(url, headers=headers), timeout=60) as r:
        return json.load(r)


def history_playlists(repo, path, pages):
    """Every past version of a playlist file in a GitHub repo."""
    texts, shas = [], []
    for page in range(1, pages + 1):
        try:
            commits = gh_api(f"https://api.github.com/repos/{repo}/commits?path={path}&per_page=100&page={page}")
        except Exception as e:
            print(f"History {repo}/{path}: {e}")
            break
        shas += [c["sha"] for c in commits]
        if len(commits) < 100:
            break

    def grab(sha):
        try:
            return get_text(f"https://raw.githubusercontent.com/{repo}/{sha}/{path}")
        except Exception:
            return ""

    with ThreadPoolExecutor(16) as ex:
        texts = [t for t in ex.map(grab, shas) if t]
    return texts


def read_sources():
    """sources.txt: 'fork owner/repo' lines and playlist URLs."""
    forks, urls = [], []
    if os.path.exists(SOURCES):
        with open(SOURCES, encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if line.startswith("fork "):
                    forks.append(line[5:].strip())
                elif line.startswith("http"):
                    urls.append(line)
    return forks, urls


# ---------- logos and ranking ----------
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
    by_name = {}
    for c in channels.values():
        for n in [c["name"]] + (c.get("alt_names") or []):
            by_name.setdefault(norm(n), c["id"])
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
    extra_logos = {}
    if os.path.exists(EXTRA_LOGOS):
        with open(EXTRA_LOGOS, encoding="utf-8") as f:
            extra_logos = {k: v for k, v in json.load(f).items() if not k.startswith("_")}
    logos_by_channel = {}
    for lg in logos:
        logos_by_channel.setdefault(lg.get("channel"), []).append(lg)

    def bad_channel(cid):
        ch = channels.get(cid)
        return cid in blocked or (ch and (ch.get("is_nsfw") or ch.get("closed")))

    # 1) iptv-org database streams
    wanted, seen = [], set()

    def add(s, ch, cats):
        if (s["url"] in seen or SKIP_URL.search(s["url"]) or PRIVATE_URL.search(s["url"])
                or any("geo" in l.lower() for l in s.get("labels") or [])):
            return
        seen.add(s["url"])
        wanted.append((s, ch, cats))

    for s in streams:
        cid = s.get("channel")
        ch = channels.get(cid)
        if not ch or bad_channel(cid):
            continue
        cats = [k for k, v in CATS.items() if v["match"](ch)]
        if cats:
            add(s, ch, cats)
    n_db = len(wanted)

    # 2) other playlists: Ethiopian ones always go to the Ethiopia tab
    sources = []
    for name in ET_PLAYLISTS:
        try:
            sources.append((True, parse_m3u(get_text(PLAYLISTS + name))))
        except Exception as e:
            print(f"Could not read {name}: {e}")
    try:
        sources.append((False, parse_m3u(get_text(FREE_TV))))
    except Exception as e:
        print(f"Could not read Free-TV: {e}")
    if os.path.exists(EXTRA_STREAMS):
        with open(EXTRA_STREAMS, encoding="utf-8") as f:
            sources.append((True, parse_m3u(f.read())))

    # Streams published on the stations' own websites
    sources.append((True, official_page_streams()))

    # Ethiopian links from iptv-org's history and from public forks of it
    forks, urls = read_sources()
    hist = []
    for path in HISTORY_PATHS:
        hist += history_playlists("iptv-org/iptv", path, HISTORY_PAGES)
    for fork in forks:
        for branch in ("master", "main"):
            for path in HISTORY_PATHS:
                try:
                    hist.append(get_text(f"https://raw.githubusercontent.com/{fork}/{branch}/{path}"))
                except Exception:
                    pass
    hist_items = [it for t in hist for it in parse_m3u(t)]
    print(f"Ethiopian links from history and forks: {len(hist_items)} ({len(set(i['url'] for i in hist_items))} different)")
    sources.append((True, hist_items))

    # Other public playlists: only their Ethiopian channels
    et_names = {norm(c["name"]) for c in channels.values() if c.get("country") == "ET" and len(norm(c["name"])) >= 6}
    et_names |= set(ET_NAMES)
    for url in urls:
        try:
            items = parse_m3u(get_text(url))
        except Exception as e:
            print(f"Could not read {url}: {e}")
            continue
        picked = []
        for it in items:
            if NOT_TV.search(it["name"]) or NOT_TV.search(it["group"]):
                continue
            # "AF: Nahoo TV", "ETH★ETV Entertainment" -> the channel name
            it["name"] = re.sub(r"^[A-Za-z]{2,3}\s*[:|\u2605\u2665]\s*", "", it["name"]).strip()
            n = norm(it["name"])
            if (it["tvg"].split("@")[0].lower().endswith(".et") or "ethiop" in (it["group"] + it["name"]).lower()
                    or n in et_names or any(n.startswith(x) for x in et_names)):
                picked.append(it)
        print(f"{url}: {len(picked)} Ethiopian of {len(items)}")
        sources.append((True, picked))

    for ethiopian, items in sources:
        for it in items:
            cid = it["tvg"].split("@")[0] if it["tvg"] else ""
            if cid not in channels:
                cid = by_name.get(norm(it["name"]), "")
            base = channels.get(cid)
            if base and bad_channel(cid):
                continue
            ch = dict(base) if base else {"id": "x:" + norm(it["name"]), "name": it["name"],
                                         "country": "ET" if ethiopian else "", "categories": [], "website": None}
            ch["_langs"] = set(base.get("_langs", set())) if base else set()
            ch["_logo"] = it["logo"]
            cats = {k for k, v in CATS.items() if v["match"](ch)}
            if not base:
                for k, rx in KEYWORDS:
                    if re.search(rx, it["name"], re.I):
                        cats.add(k)
            if ethiopian:
                cats.add("et")
            if not cats:
                continue
            add({"url": it["url"], "user_agent": it["user_agent"], "referrer": it["referrer"], "quality": it["quality"],
                 "labels": it["labels"], "feed": None, "title": it["name"]}, ch, sorted(cats))
    print(f"Streams to test: {len(wanted)} ({n_db} from the iptv-org database, {len(wanted) - n_db} from other playlists)", flush=True)

    with ThreadPoolExecutor(WORKERS) as ex:
        results = list(ex.map(lambda w: check_stream(w[0]), wanted))

    # Keep up to 3 working links per channel, best first
    good = {}
    for (s, ch, cats), (ok, web) in zip(wanted, results):
        if ok:
            g = good.setdefault(ch["id"], {"ch": ch, "cats": set(), "links": []})
            g["cats"].update(cats)
            g["links"].append(((web, QUALITY_RANK.get(s.get("quality") or "", 0)), s, web))

    out = {k: [] for k in CATS}
    for cid, g in good.items():
        ch = g["ch"]
        links = sorted(g["links"], key=lambda x: x[0], reverse=True)[:MAX_LINKS]
        _, s, web = links[0]
        item = {
            "n": ch["name"],
            "l": pick_logo(cid, logos_by_channel, extra_logos, ch.get("website")) or ch.get("_logo", ""),
            "u": s["url"],
            "q": s.get("quality") or "",
            "t": [l for l in (s.get("labels") or []) if "geo" not in l.lower()],
            "w": bool(web),
        }
        backups = [x[1]["url"] for x in links[1:]]
        if backups:
            item["b"] = backups
        langs = sorted({"orm" if x in ("gaz", "hae") else x for x in ch.get("_langs", set()) & ETH_LANGS})
        if langs:
            item["lg"] = langs
        if s.get("user_agent"):
            item["ua"] = s["user_agent"]
        if s.get("referrer"):
            item["ref"] = s["referrer"]
        for c in g["cats"]:
            out[c].append(item)

    for c in out:
        out[c].sort(key=lambda it: rank_key(c, it["n"], it["q"]))

    if not good:
        sys.exit("No working channels found; keeping the previous channels.json")
    data = {
        "updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "tested": len(wanted),
        "working": len(good),
        "categories": [{"k": k, "label": v["label"], "channels": out[k]} for k, v in CATS.items()],
    }
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
    no_logo = sorted({it["n"] for c in out.values() for it in c if not it["l"]})
    with_backup = sum(1 for c in out.values() for it in c if it.get("b"))
    print(f"Working channels: {len(good)} ({', '.join(f'{k}={len(v)}' for k, v in out.items())}); "
          f"{with_backup} tab entries have backup links; {time.time() - t0:.0f}s")
    print(f"Channels without a logo ({len(no_logo)}): {', '.join(no_logo[:80])}")
    print("Ethiopia:", ", ".join(it["n"] for it in out["et"]))


if __name__ == "__main__":
    main()
