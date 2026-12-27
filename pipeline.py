"""Daily Brief pipeline (standard library only).

  py pipeline.py fetch   Pull news feeds and new papers into data/candidates.json
  py pipeline.py list    Print the candidates compactly for the selection step
  py pipeline.py build   Merge data/selection.json with the candidates into data/articles.js

The selection step in between is done by the scheduled Claude task, which reads
CURATION.md and data/candidates.json and writes data/selection.json.
If there is no selection, build falls back to the most recent items.
"""
import concurrent.futures
import datetime as dt
import email.utils
import hashlib
import html
import json
import re
import sys
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
UA = "Mozilla/5.0 (compatible; personal-news-reader/1.0)"
UTC = dt.timezone.utc


def http_get(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def clean(text, limit=None):
    if not text:
        return ""
    text = re.sub(r"<[^>]+>", " ", text)
    text = html.unescape(text)
    text = re.sub(r"\s+", " ", text).strip()
    if limit and len(text) > limit:
        text = text[:limit].rsplit(" ", 1)[0] + "…"
    return text


def make_id(prefix, key):
    return prefix + hashlib.sha1(key.encode("utf-8")).hexdigest()[:10]


def norm_title(t):
    return re.sub(r"[^a-z0-9]+", " ", t.lower()).strip()


def parse_date(s):
    if not s:
        return None
    s = s.strip()
    try:
        d = email.utils.parsedate_to_datetime(s)
    except Exception:
        try:
            d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        except Exception:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return d.astimezone(UTC)


def local(tag):
    return tag.rsplit("}", 1)[-1]


def parse_feed(raw):
    """Return a list of {title, url, published, description} from RSS or Atom."""
    root = ET.fromstring(raw)
    out = []
    for node in root.iter():
        if local(node.tag) not in ("item", "entry"):
            continue
        f = {"title": "", "url": "", "date": "", "desc": ""}
        for ch in node:
            name = local(ch.tag)
            if name == "title" and not f["title"]:
                f["title"] = ch.text or ""
            elif name == "link" and not f["url"]:
                href = ch.attrib.get("href")
                if href and ch.attrib.get("rel", "alternate") == "alternate":
                    f["url"] = href
                elif ch.text and ch.text.strip():
                    f["url"] = ch.text.strip()
            elif name in ("pubDate", "published", "updated", "date") and not f["date"]:
                f["date"] = ch.text or ""
            elif name in ("description", "summary") and not f["desc"]:
                f["desc"] = ch.text or ""
        out.append(f)
    return out


def fetch_feed(feed, cutoff, cap):
    items = []
    for f in parse_feed(http_get(feed["url"])):
        url = f["url"].strip()
        title = clean(f["title"])
        when = parse_date(f["date"])
        if not title or not url.startswith(("http://", "https://")):
            continue
        if when is None or when < cutoff:
            continue
        if "news.google.com" in feed["url"]:
            title = re.sub(r"\s+-\s+[^-]+$", "", title)
            if len(title.split()) < 5:  # section and topic hub pages, not stories
                continue
        desc = clean(f["desc"], 280)
        if norm_title(desc).startswith(norm_title(title)):
            desc = ""
        items.append({
            "id": make_id("n", url),
            "kind": "news",
            "source": feed["source"],
            "title": title,
            "url": url,
            "published": when.isoformat(timespec="minutes"),
            "description": desc,
        })
    items.sort(key=lambda x: x["published"], reverse=True)
    return items[:cap]


def fetch_news(cfg, now):
    cutoff = now - dt.timedelta(hours=cfg["news_window_hours"])
    cap = cfg["news_max_per_feed"]
    news, report, seen = [], [], set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=10) as pool:
        futures = [(feed, pool.submit(fetch_feed, feed, cutoff, cap)) for feed in cfg["feeds"]]
        for feed, fut in futures:
            try:
                items = fut.result()
                status = "%d items" % len(items)
            except Exception as e:
                items, status = [], "FAILED: %s" % str(e)[:120]
            report.append({"source": feed["source"], "url": feed["url"], "status": status})
            for it in items:
                key = (it["source"], norm_title(it["title"]))
                if it["id"] in seen or key in seen:
                    continue
                seen.update((it["id"], key))
                news.append(it)
    news.sort(key=lambda x: x["published"], reverse=True)
    return news, report


def abstract_text(inv):
    if not inv:
        return ""
    words = []
    for word, positions in inv.items():
        for p in positions:
            words.append((p, word))
    return " ".join(w for _, w in sorted(words))


def fetch_research(cfg, now):
    followed = {a["openalex_id"]: a["name"] for a in cfg["authors"]}
    since = (now - dt.timedelta(days=cfg["research_window_days"])).date().isoformat()
    flt = "author.id:%s,from_publication_date:%s" % ("|".join(followed), since)
    url = ("https://api.openalex.org/works?per-page=100&sort=publication_date:desc&filter="
           + urllib.parse.quote(flt))
    results = json.loads(http_get(url, timeout=40))["results"]
    papers, seen = [], set()
    today = now.date().isoformat()
    for w in results:
        title = clean(w.get("title") or "")
        key = norm_title(title)
        if not title or key in seen:
            continue
        seen.add(key)
        loc = w.get("primary_location") or {}
        link = w.get("doi") or loc.get("landing_page_url") or w["id"]
        names, mine = [], []
        for a in w.get("authorships", []):
            aid = (a["author"].get("id") or "").rsplit("/", 1)[-1]
            name = a["author"].get("display_name") or ""
            names.append(name)
            # OpenAlex sometimes splits one person across several ids, so match by name too.
            by_name = [f for f in followed.values() if norm_title(f) == norm_title(name)]
            hit = followed.get(aid) or (by_name[0] if by_name else None)
            if hit and hit not in mine:
                mine.append(hit)
        papers.append({
            "id": make_id("r", w["id"]),
            "kind": "research",
            "title": title,
            "url": link,
            "published": min(w.get("publication_date") or today, today),
            "venue": ((loc.get("source") or {}).get("display_name")) or "",
            "type": w.get("type") or "",
            "authors": names[:12] + (["et al."] if len(names) > 12 else []),
            "followed_authors": mine,
            "abstract": clean(abstract_text(w.get("abstract_inverted_index")), 1500),
        })
    return papers


def cmd_fetch():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    now = dt.datetime.now(UTC)
    news, report = fetch_news(cfg, now)
    try:
        research, research_status = fetch_research(cfg, now), "ok"
    except Exception as e:
        research, research_status = [], "FAILED: %s" % str(e)[:160]
        old = DATA / "candidates.json"
        if old.exists():
            research = json.loads(old.read_text(encoding="utf-8")).get("research", [])
            research_status += " (kept previous list)"
    DATA.mkdir(exist_ok=True)
    out = {
        "fetched": now.isoformat(timespec="minutes"),
        "feed_report": report,
        "research_status": research_status,
        "news": news,
        "research": research,
    }
    (DATA / "candidates.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    for r in report:
        print("%-20s %s" % (r["source"], r["status"]))
    print("research: %d papers (%s)" % (len(research), research_status))
    print("total news candidates: %d" % len(news))


def cmd_build():
    cfg = json.loads((ROOT / "config.json").read_text(encoding="utf-8"))
    cand = json.loads((DATA / "candidates.json").read_text(encoding="utf-8"))
    by_id = {x["id"]: x for x in cand["news"] + cand["research"]}
    sel_path = DATA / "selection.json"
    curated = sel_path.exists()
    if curated:
        sel = json.loads(sel_path.read_text(encoding="utf-8"))
    else:
        sel = {"news": [{"id": x["id"]} for x in cand["news"][:30]],
               "research": [{"id": x["id"]} for x in cand["research"]]}

    def merge(entries, kind):
        out, missing, used = [], 0, set()
        for e in entries or []:
            base = by_id.get(e.get("id"))
            if not base or base["kind"] != kind or base["id"] in used:
                missing += 1
                continue
            used.add(base["id"])
            item = {k: v for k, v in base.items() if k not in ("abstract", "description")}
            item["summary"] = clean(str(e.get("summary") or ""), 600) or base.get("description") or clean(base.get("abstract"), 320)
            if kind == "news":
                item["topic"] = clean(str(e.get("topic") or ""), 30)
                also = [by_id[i] for i in e.get("also", []) if i in by_id and by_id[i]["kind"] == "news"]
                item["also"] = [{"source": a["source"], "url": a["url"]} for a in also[:4]]
                places = [str(c).upper() for c in (e.get("places") or []) if re.fullmatch(r"[A-Za-z]{2}", str(c))]
                item["places"] = list(dict.fromkeys(places))[:4]
            out.append(item)
        return out, missing

    news, miss_n = merge(sel.get("news"), "news")
    research, miss_r = merge(sel.get("research"), "research")
    site = {
        "title": cfg.get("site_title", "Daily Brief"),
        "updated": dt.datetime.now(UTC).isoformat(timespec="minutes"),
        "curated": curated,
        "note": clean(str(sel.get("note") or ""), 400),
        "news": news,
        "research": research,
    }
    js = "window.SITE_DATA = " + json.dumps(site, ensure_ascii=False, indent=1).replace("</", "<\\/") + ";\n"
    (DATA / "articles.js").write_text(js, encoding="utf-8")
    print("built: %d news, %d research (skipped %d unknown ids)" % (len(news), len(research), miss_n + miss_r))


def cmd_list():
    """Print the candidates compactly, one per line, for the selection step."""
    cand = json.loads((DATA / "candidates.json").read_text(encoding="utf-8"))
    out = ["# NEWS  (id | source | published UTC | title | description)"]
    for n in cand["news"]:
        out.append(" | ".join([n["id"], n["source"], n["published"][5:16], n["title"], n["description"][:160]]))
    out.append("")
    out.append("# RESEARCH  (id | date | type | venue | followed authors | title | abstract)")
    for p in cand["research"]:
        out.append(" | ".join([p["id"], p["published"], p["type"], p["venue"], ", ".join(p["followed_authors"]),
                               p["title"], p["abstract"][:700]]))
    sys.stdout.buffer.write(("\n".join(out) + "\n").encode("utf-8"))


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "fetch":
        cmd_fetch()
    elif cmd == "list":
        cmd_list()
    elif cmd == "build":
        cmd_build()
    else:
        print(__doc__)
        sys.exit(2)
