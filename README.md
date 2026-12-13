# TV channels

Two things for an IPTV app: a daily **TV guide** for the published iptv-org playlists, and a merged backup playlist.

## TV guide (updates itself every day)

```
https://github.com/BeShO-ShO/tv-channels/releases/download/guide/guide.xml.gz
```

It matches these playlists, which can be added to the app directly:

- Arabic: `https://iptv-org.github.io/iptv/languages/ara.m3u`
- Australia: `https://iptv-org.github.io/iptv/countries/au.m3u`
- UK: `https://iptv-org.github.io/iptv/countries/uk.m3u`
- USA: `https://iptv-org.github.io/iptv/countries/us.m3u`

About a third of the channels have programme times; the rest are in no public guide used here. The sources (kanya.io,
i.mjh.nz, epgshare01.online) are listed at the top of `guide.py`. To refresh it sooner: **Actions → Update guide →
Run workflow**.

## Merged playlist (backup, updated by hand)

One playlist of free channels for an IPTV app such as TiviMate: Arabic, Australian, British, American and news.

**Playlist link for the TV:**

```
https://raw.githubusercontent.com/BeShO-ShO/tv-channels/main/channels.m3u
```

### Update the channels

1. Open **Actions → Update channels** in this repository.
2. Press **Run workflow**. It takes a few minutes and shows how many channels are in each group.
3. On the TV, reload the playlist. In TiviMate Premium: **Settings → Playlists → My TV → Update playlist**.
   The free version can't update a playlist, so delete it there and add it again with the link above.

It also runs on any computer with Python 3: `python3 update.py`, then commit `channels.m3u`.

### What it does

- Downloads the current lists from [iptv-org/iptv](https://github.com/iptv-org/iptv) and merges them into `channels.m3u`.
- Leaves out channels that are gone (page not found, or the server no longer exists). Channels that only time out or are
  blocked in some countries stay in, because GitHub's servers may be in another country than the TV.
- Leaves out the links in `exclude.txt`. Add any channel you don't want there.
- Keeps the old list if the download fails or the new list is less than half the size.

`python3 update.py --learn-blocked`, run at home, adds channels that refuse your own connection to `exclude.txt`.
To change countries, edit `REGIONS` at the top of `update.py`.

## Notes

This repository holds only links, no video. The links come from iptv-org, whose users submit them; a channel can stop
working or be limited to its own country at any time. To report a link, use the iptv-org project.
