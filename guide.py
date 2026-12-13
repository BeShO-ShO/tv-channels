#!/usr/bin/env python3
"""Build guide.xml.gz, one TV guide (XMLTV) for the published iptv-org playlists.

Downloads public guides, keeps only channels that are in the playlists, and gives each one
the playlist's own tvg-id so the TV app matches it without help. Standard library only.
"""
import collections
import datetime as dt
import gzip
import io
import pathlib
import re
import sys
import urllib.request
import xml.etree.ElementTree as ET

import update  # playlist download and parser

PLAYLISTS = ["languages/ara", "countries/au", "countries/uk", "countries/us"]

# Guides that use the same ids as the playlists.
SAME_ID = {"kanya-us": "https://epg.kanya.io/us/guide.xml.gz"}
# Guides whose ids are in the stream link, e.g. https://jmp2.uk/plu-<id>.m3u8
BY_LINK = {
    "plu": "https://i.mjh.nz/PlutoTV/all.xml.gz",
    "sam": "https://i.mjh.nz/SamsungTVPlus/all.xml.gz",
    "rok": "https://i.mjh.nz/Roku/all.xml.gz",
    "plex": "https://i.mjh.nz/Plex/all.xml.gz",
}
# This guide fills gaps by giving many unrelated channels the same made-up schedule.
# Schedules shared by differently named channels are dropped from it (see drop_filler).
HAS_FILLER = ["https://epgshare01.online/epgshare01/epg_ripper_AE1.xml.gz"]
# Guides matched by channel name, only within the channel's own country ("" = the rest).
SHARE = "https://epgshare01.online/epgshare01/epg_ripper_{}.xml.gz"
BY_NAME = {
    "au": ["https://i.mjh.nz/au/all/epg.xml.gz", SHARE.format("AU1")],
    "uk": [SHARE.format("UK1")],
    "us": [SHARE.format("US2")],
    "": [SHARE.format("AE1")],
}
HOURS_BACK, HOURS_AHEAD = 3, 72
MAX_DESC = 300
OUT = pathlib.Path(__file__).resolve().parent / "guide.xml.gz"


def simplify(name):
    """Channel name without quality tags, spaces and punctuation, for comparing."""
    name = re.sub(r"\([^)]*\)|\[[^]]*\]", "", name.lower()).replace("&", "and").replace(".", " ")
    name = re.sub(r"\b(hd|sd|fhd|uhd|4k|tv|channel)\b", "", name)
    return re.sub(r"[^a-z0-9؀-ۿ+]", "", name)


def parse_time(text):
    m = re.match(r"(\d{14})\s*([+-]\d{4})?", text or "")
    return dt.datetime.strptime(m[1] + (m[2] or "+0000"), "%Y%m%d%H%M%S%z") if m else None


def load(url, start, end):
    """Return ({id: [programme]}, {simplified name: id}) for programmes in the time window."""
    req = urllib.request.Request(url, headers={"User-Agent": update.AGENT})
    with urllib.request.urlopen(req, timeout=120) as r:
        data = r.read()
    if data[:2] == b"\x1f\x8b":
        data = gzip.decompress(data)
    shows, names = collections.defaultdict(list), {}
    for _, el in ET.iterparse(io.BytesIO(data)):
        if el.tag == "channel":
            cid = el.get("id")
            for n in [d.text or "" for d in el.findall("display-name")] + [re.sub(r"\.[a-z]{2}\d?$", "", cid)]:
                if simplify(n):
                    names.setdefault(simplify(n), cid)
            el.clear()
        elif el.tag == "programme":
            a, b = parse_time(el.get("start")), parse_time(el.get("stop"))
            title = el.findtext("title")
            if a and b and title and b > start and a < end:
                shows[el.get("channel")].append((a, b, title, (el.findtext("desc") or "")[:MAX_DESC]))
            el.clear()
    # A name is only useful if that channel has programmes.
    return dict(shows), {n: c for n, c in names.items() if c in shows}


def drop_filler(shows, names):
    """Remove schedules that several differently named channels share."""
    same = collections.defaultdict(set)
    for cid, programmes in shows.items():
        # "en: 2M Monde" and "ar: 2M Monde" are the same channel as "2M Monde".
        plain = simplify(re.sub(r"\.[a-z]{2}\d?$", "", re.sub(r"^\w\w:\.?", "", cid)))
        same[tuple(sorted(p[:3] for p in programmes))].add(plain)
    good = {c: p for c, p in shows.items() if len(same[tuple(sorted(x[:3] for x in p))]) == 1}
    return good, {n: c for n, c in names.items() if c in good}


def main():
    now = dt.datetime.now(dt.timezone.utc)
    start, end = now - dt.timedelta(hours=HOURS_BACK), now + dt.timedelta(hours=HOURS_AHEAD)
    guides = {}
    for url in [*SAME_ID.values(), *BY_LINK.values(), *(u for us in BY_NAME.values() for u in us)]:
        try:
            guides[url] = load(url, start, end)
            if url in HAS_FILLER:
                guides[url] = drop_filler(*guides[url])
            print(f"{len(guides[url][0]):5} channels with programmes  {url}")
        except Exception as e:  # one broken source must not stop the others
            print(f"SKIPPED {url}: {e}")

    def find(channel_id, name, link):
        for url in SAME_ID.values():
            shows, _ = guides.get(url, ({}, {}))
            if channel_id in shows:
                return shows[channel_id]
        m = re.search(r"jmp2\.uk/(\w+)-([^./?]+)", link)
        if m and m[1] in BY_LINK:
            shows, _ = guides.get(BY_LINK[m[1]], ({}, {}))
            if m[2] in shows:
                return shows[m[2]]
        country = channel_id.split("@")[0].rsplit(".", 1)[-1]
        for url in BY_NAME.get(country, BY_NAME[""]):
            shows, names = guides.get(url, ({}, {}))
            cid = names.get(simplify(name))
            if cid:
                return shows[cid]
        return None

    root, body, done, total = ET.Element("tv", {"generator-info-name": "tv-channels"}), [], set(), 0
    for playlist in PLAYLISTS:
        channels, hits = update.download(playlist), 0
        for c in channels:
            m = re.search(r'tvg-id="([^"]+)"', c.lines[0])
            if not m:
                continue
            cid, name = m[1], c.lines[0].rsplit(",", 1)[-1]
            if cid in done:
                hits += 1
                continue
            shows = find(cid, name, c.url)
            if not shows:
                continue
            done.add(cid)
            hits += 1
            ET.SubElement(ET.SubElement(root, "channel", id=cid), "display-name").text = name
            for a, b, title, desc in sorted(shows):
                p = ET.Element("programme", start=a.strftime("%Y%m%d%H%M%S %z"), stop=b.strftime("%Y%m%d%H%M%S %z"), channel=cid)
                ET.SubElement(p, "title").text = title
                if desc:
                    ET.SubElement(p, "desc").text = desc
                body.append(p)
        total += hits
        print(f"{playlist}: guide for {hits} of {len(channels)} channels")
    if total < 100:
        sys.exit("Almost nothing matched, so the sources are probably down. The old guide stays.")
    root.extend(body)
    with gzip.open(OUT, "wb") as f:
        f.write(ET.tostring(root, encoding="utf-8", xml_declaration=True))
    print(f"guide.xml.gz: {len(done)} channels, {len(body)} programmes, {OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
