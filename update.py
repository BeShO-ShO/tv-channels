#!/usr/bin/env python3
"""Build channels.m3u from the public iptv-org playlists.

  python3 update.py                 refresh the list, drop channels that are clearly dead
  python3 update.py --no-check      refresh only, test nothing
  python3 update.py --learn-blocked run at home: also add channels that refuse this
                                    connection (HTTP 403/451) to exclude.txt

Only the Python standard library is needed.
"""
import argparse
import collections
import concurrent.futures
import pathlib
import re
import socket
import sys
import urllib.error
import urllib.request

BASE = "https://iptv-org.github.io/iptv/"
HERE = pathlib.Path(__file__).resolve().parent
OUT = HERE / "channels.m3u"
EXCLUDE = HERE / "exclude.txt"

# Country/language lists, in the order they appear on the TV.
# split=True makes one group per category ("USA - Movies") because the list is long.
REGIONS = [
    ("Arabic", "languages/ara", True),
    ("Australia", "countries/au", False),
    ("UK", "countries/uk", True),
    ("USA", "countries/us", True),
]
# News groups: channels in the news list that are also in the language list.
NEWS = [("News - Arabic", "languages/ara"), ("News - English", "languages/eng")]
MIN_GROUP = 8        # smaller categories go into "<region> - Other"
MIN_KEEP = 0.5       # refuse to write if the list shrinks below this share
AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"

Channel = collections.namedtuple("Channel", "lines url category")


def download(name):
    req = urllib.request.Request(f"{BASE}{name}.m3u", headers={"User-Agent": AGENT})
    with urllib.request.urlopen(req, timeout=60) as r:
        channels = parse(r.read().decode("utf-8"))
    if not channels:
        raise RuntimeError(f"{name}: no channels in the upstream list")
    return channels


def parse(text):
    """Return channels, keeping extra lines such as #EXTVLCOPT that some streams need."""
    channels, lines = [], None
    for line in map(str.strip, text.splitlines()):
        if line.startswith("#EXTINF"):
            lines = [line]
        elif lines and line.startswith("#"):
            lines.append(line)
        elif lines and line:
            m = re.search(r'group-title="([^"]*)"', lines[0])
            category = (m.group(1) if m else "").split(";")[0]
            channels.append(Channel(lines, line, category or "Undefined"))
            lines = None
    return channels


def with_group(channel, group):
    first = channel.lines[0]
    if 'group-title="' in first:
        first = re.sub(r'group-title="[^"]*"', lambda _: f'group-title="{group}"', first, count=1)
    else:
        first = re.sub(r"^(#EXTINF:\S+)", lambda m: f'{m[1]} group-title="{group}"', first)
    return [first, *channel.lines[1:]]


def probe(channel):
    """'ok', 'dead' (gone for everyone), 'blocked' (refused here) or 'unsure'."""
    headers = {"User-Agent": AGENT}
    for line in channel.lines[1:]:
        m = re.match(r"#EXTVLCOPT:http-(user-agent|referrer)=(.+)", line)
        if m:
            headers["User-Agent" if m[1] == "user-agent" else "Referer"] = m[2]
    result = "unsure"
    for _ in range(2):
        try:
            req = urllib.request.Request(channel.url, headers=headers)
            with urllib.request.urlopen(req, timeout=12) as r:
                r.read(512)
            return "ok"
        except urllib.error.HTTPError as e:
            if e.code in (404, 410):
                result = "dead"
            elif e.code in (403, 451):
                result = "blocked"
            else:
                result = "unsure"
        except urllib.error.URLError as e:
            gone = isinstance(e.reason, socket.gaierror) and e.reason.errno == socket.EAI_NONAME
            result = "dead" if gone else "unsure"
        except Exception:  # timeouts, bad TLS, odd replies: not proof that it is gone
            result = "unsure"
    return result


def read_exclude():
    if not EXCLUDE.exists():
        return set()
    lines = (l.strip() for l in EXCLUDE.read_text(encoding="utf-8").splitlines())
    return {l for l in lines if l and not l.startswith("#")}


def build(sources, skip):
    """Return [(group, channel)] in TV order."""
    result = []
    news = {c.url for c in sources["categories/news"]}
    for group, lang in NEWS:
        result += [(group, c) for c in sources[lang] if c.url in news]
    for region, name, split in REGIONS:
        channels = sources[name]
        if not split:
            result += [(region, c) for c in channels]
            continue
        # News has its own groups above, so it is not repeated here if already listed.
        listed = {c.url for g, c in result if g.startswith("News")}
        channels = [c for c in channels if c.url not in listed and c.url not in skip]
        sizes = collections.Counter(c.category for c in channels)
        def name_of(c):
            small = sizes[c.category] < MIN_GROUP or c.category == "Undefined"
            return f"{region} - {'Other' if small else c.category}"
        order = sorted(channels, key=lambda c: (name_of(c).endswith("- Other"), name_of(c)))
        result += [(name_of(c), c) for c in order]
    seen, final = set(), []
    for group, c in result:
        if c.url in skip or (group, c.url) in seen:
            continue
        seen.add((group, c.url))
        final.append((group, c))
    return final


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-check", action="store_true")
    ap.add_argument("--learn-blocked", action="store_true")
    args = ap.parse_args()

    names = {n for _, n, _ in REGIONS} | {n for _, n in NEWS} | {"categories/news"}
    sources = {n: download(n) for n in sorted(names)}
    skip = read_exclude()

    if not args.no_check:
        todo = {c.url: c for _, c in build(sources, skip)}
        print(f"Testing {len(todo)} channels...")
        with concurrent.futures.ThreadPoolExecutor(40) as pool:
            state = dict(zip(todo, pool.map(probe, todo.values())))
        print("Result:", dict(collections.Counter(state.values())))
        dead = {u for u, s in state.items() if s == "dead"}
        if len(dead) > len(todo) * MIN_KEEP:
            sys.exit("Most channels look dead: probably a network problem. Nothing was changed.")
        if args.learn_blocked:
            blocked = {u for u, s in state.items() if s == "blocked"}
            if blocked:
                with EXCLUDE.open("a", encoding="utf-8") as f:
                    f.writelines(u + "\n" for u in sorted(blocked))
            skip |= blocked
        skip |= dead

    entries = build(sources, skip)
    before = OUT.read_text(encoding="utf-8").count("#EXTINF") if OUT.exists() else 0
    if len(entries) < before * MIN_KEEP:
        sys.exit(f"List would shrink from {before} to {len(entries)}. Nothing was changed.")
    text = "#EXTM3U\n" + "".join("\n".join([*with_group(c, g), c.url]) + "\n" for g, c in entries)
    OUT.write_text(text, encoding="utf-8")
    print(f"channels.m3u: {before} -> {len(entries)} channels")
    for group, n in collections.Counter(g for g, _ in entries).items():
        print(f"  {n:4}  {group}")


if __name__ == "__main__":
    main()
