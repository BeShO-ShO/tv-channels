# TV channels

A merged **playlist** of free channels and a **TV guide** for an IPTV app. Both update themselves every day.

| | Link |
|---|---|
| Playlist | `https://raw.githubusercontent.com/BeShO-ShO/tv-channels/main/channels.m3u` |
| Guide | `https://github.com/BeShO-ShO/tv-channels/releases/download/guide/guide.xml.gz` |
| Guide for the Sydney channels | `https://i.mjh.nz/au/Sydney/epg.xml.gz` |

Add all three to the app and let it refresh them, for example every 12 hours.

## The playlist

- Groups: news, Arabic, Australia, UK and USA, split by kind ("USA - Movies"). To move an Australian channel to
  another group, edit `australia.txt`.
- Sources: [iptv-org/iptv](https://github.com/iptv-org/iptv), plus the Sydney list from [i.mjh.nz](https://i.mjh.nz).
- Each stream is listed once. Australian channels are always in the Australia groups; when both sources have one, the i.mjh.nz
  version is used. Sydney channels keep their real channel numbers.
- Channels that are gone (page not found, or the server no longer exists) are left out. Channels that only time out or
  are blocked in some countries stay in, because GitHub's servers may be in another country than the TV.
- The links in `exclude.txt` are left out. Add any channel you don't want there.
- The old list stays if a download fails or the new list is less than half the size.

To update sooner: **Actions → Update channels → Run workflow**, then refresh the playlist in the app. It also runs on any
computer with Python 3: `python3 update.py`, then commit `channels.m3u`. `python3 update.py --learn-blocked`, run at home,
adds channels that refuse your own connection to `exclude.txt`. To change countries, edit `REGIONS` in `update.py`.

## The guide

About a third of the channels have programme times; the rest are in no public guide used here. The sources (kanya.io,
i.mjh.nz, epgshare01.online) are listed at the top of `guide.py`. To refresh it sooner: **Actions → Update guide →
Run workflow**.

## Notes

This repository holds only links, no video. Most links come from iptv-org, whose users submit them; a channel can stop
working or be limited to its own country at any time. To report a link, use the project it comes from.
