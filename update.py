#!/usr/bin/env python3
"""Build channels.m3u from the public iptv-org playlists and the i.mjh.nz Sydney list.

  python3 update.py                 refresh the list, drop channels that are clearly dead
  python3 update.py --no-check      refresh only, test nothing
  python3 update.py --learn-blocked run at home: also add channels that refuse this
                                    connection (HTTP 403/451) to exclude.txt

Only the Python standard library is needed.
"""
import argparse
import collections
import concurrent.futures
import itertools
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
AUSTRALIA = HERE / "australia.txt"

# Country/language lists, in the order they appear on the TV.
# Each stream is listed once, in the first group that has it; Australian channels always go to Australia.
# Australia takes its groups from australia.txt.
# split=True makes one group per category ("USA - Movies") because the list is long.
REGIONS = [
    ("Arabic", "languages/ara", True),
    ("Australia", "countries/au", True),
    ("UK", "countries/uk", True),
    ("USA", "countries/us", True),
]
# News groups: channels in the news list that are also in the language list.
NEWS = [("News - Arabic", "languages/ara"), ("News - English", "languages/eng")]
# Free-to-air and free streaming channels for Sydney, with their real channel numbers. They are merged
# into Australia and win over the same channel from iptv-org. Never tested here: they only answer in Australia.
LOCAL, LOCAL_REGION = "https://i.mjh.nz/au/Sydney/raw-tv.m3u8", "Australia"
LOCAL_SKIP = {"al jazeera", "channel news asia (cna)", "dw english", "euronews", "france 24"}  # in News - English
# For Australian channels that are not in australia.txt: source category -> group there.
AU_CATEGORY = {"Sydney": "Free-to-air", "News": "News", "Weather": "News", "Business": "News", "Sports": "Sports",
               "Kids": "Kids", "Animation": "Kids", "Movies": "Movies", "Series": "Series", "Comedy": "Series",
               "Documentary": "Documentary", "Education": "Documentary", "Lifestyle": "Lifestyle", "Shop": "Lifestyle",
               "Cooking": "Lifestyle", "Travel": "Lifestyle", "Music": "Music and Radio", "Religious": "Religious"}
MIN_GROUP = 8        # smaller categories go into "<region> - Other"
MIN_KEEP = 0.5       # refuse to write if the list shrinks below this share
AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36"

Channel = collections.namedtuple("Channel", "lines url category")


def download(name):
    url = name if "://" in name else f"{BASE}{name}.m3u"
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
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


def title(channel):
    return channel.lines[0].rsplit(",", 1)[-1].strip()


def full_name(channel):
    """The name without quality and notes: "ABC TV (720p) [Geo-blocked]" -> "abc tv"."""
    return " ".join(re.sub(r"\(\d+[pi]\)|\[[^]]*\]", "", title(channel)).lower().split())


def short_name(channel):
    """Looser, to match the same Australian channel in two lists: "ABC News (Australia)" = "ABC NEWS"."""
    name = re.sub(r"\([^)]*\)|\[[^]]*\]", "", title(channel).lower())
    return re.sub(r"\b(tv|hd|au|australia|channel)\b|[^\w+&]", "", name)


def merge_local(local, channels):
    """One Australian list: local channels first, then the others that are not the same channel."""
    result, names = [], set()
    for c in local:
        if full_name(c) not in names | LOCAL_SKIP:
            names.add(full_name(c))
            result.append(c)
    have = {short_name(c) for c in result}
    result += [c for c in channels if short_name(c) not in have]

    return result


def australian_groups(channels):
    """Return [(group, channel)] in the order of australia.txt."""
    place, groups = {}, []
    for line in map(str.strip, AUSTRALIA.read_text(encoding="utf-8").splitlines()):
        if line.startswith("["):
            groups.append(line.strip("[]"))
        elif line and not line.startswith("#"):
            place[line.lower()] = (len(groups) - 1, len(place))

    def find(c):
        known = place.get(full_name(c))
        if known:
            return known
        group = AU_CATEGORY.get(c.category, "Other")
        print(f"not in australia.txt: {title(c)} -> {group}")
        return groups.index(group), len(place)
    placed = sorted(((find(c), c) for c in channels), key=lambda x: x[0])
    return [(f"{LOCAL_REGION} - {groups[g]}", c) for (g, _), c in placed]


def number_of(channel):
    m = re.search(r'tvg-chno="(\d+)"', channel.lines[0])
    return int(m[1]) if m else None


def numbered(entries):
    """Real channel numbers stay; the other channels get the free numbers in list order."""
    taken = {number_of(c) for _, c in entries} - {None}
    free = (n for n in itertools.count(1) if n not in taken)
    used, result = set(), []
    for group, c in entries:
        n = number_of(c)
        if n is None or n in used:
            n = next(free)
        used.add(n)
        first = re.sub(r'\s*tvg-chno="[^"]*"', "", c.lines[0])
        first = re.sub(r"^(#EXTINF:\S+)", lambda m: f'{m[1]} tvg-chno="{n}"', first)
        result.append((group, c._replace(lines=[first, *c.lines[1:]])))
    return result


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
    """Return [(group, channel)] in TV order, each stream once."""
    sources = {n: [c for c in channels if c.url not in skip] for n, channels in sources.items()}
    news = {c.url for c in sources["categories/news"]}
    regions = {region: sources[name] for region, name, _ in REGIONS}
    local_urls = {c.url for c in regions[LOCAL_REGION]}  # these leave the news and other groups
    regions[LOCAL_REGION] = merge_local(sources[LOCAL], regions[LOCAL_REGION])

    result, seen = [], set()

    def add(group, channels):
        for c in channels:
            if c.url not in seen:
                seen.add(c.url)
                result.append((group, c))

    for group, lang in NEWS:
        add(group, [c for c in sources[lang] if c.url in news and c.url not in local_urls])
    for region, _, split in REGIONS:
        channels = [c for c in regions[region] if c.url not in seen]
        if region == LOCAL_REGION:
            for group, c in australian_groups(channels):
                add(group, [c])
            continue
        channels = [c for c in channels if c.url not in local_urls]
        if not split:
            add(region, channels)
            continue
        sizes = collections.Counter(c.category for c in channels)

        def name_of(c):
            small = sizes[c.category] < MIN_GROUP or c.category == "Undefined"
            return f"{region} - {'Other' if small else c.category}"
        for c in sorted(channels, key=lambda c: (name_of(c).endswith("- Other"), name_of(c))):
            add(name_of(c), [c])
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--no-check", action="store_true")
    ap.add_argument("--learn-blocked", action="store_true")
    args = ap.parse_args()

    names = {n for _, n, _ in REGIONS} | {n for _, n in NEWS} | {"categories/news", LOCAL}
    sources = {n: download(n) for n in sorted(names)}
    skip = read_exclude()

    if not args.no_check:
        local = {c.url for c in sources[LOCAL]}
        todo = {c.url: c for _, c in build(sources, skip) if c.url not in local}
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

    entries = numbered(build(sources, skip))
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
