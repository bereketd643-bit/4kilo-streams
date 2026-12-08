# 4kilo Streams

Developed by **Bereket Daniel**.

Live TV for the web, Android phones and Android TV: Ethiopian, News, Sports and Entertainment channels with logos, search and favourites. The app speaks English, Amharic (አማርኛ), Afaan Oromoo, Tigrinya (ትግርኛ) and Somali.

**Watch now:** https://bereketd643-bit.github.io/4kilo-streams/
**Android / Android TV app:** [latest APK](https://github.com/bereketd643-bit/4kilo-streams/releases/latest)

## How it works
- `scripts/check_channels.py` takes channels from the free [iptv-org](https://github.com/iptv-org/iptv) database, **tests every stream**, and writes only the working ones to `channels.json`, each with its logo. It runs on GitHub twice a day (`.github/workflows/channels.yml`).
- Ethiopian channels also come from iptv-org's Ethiopia, Amharic, Oromo, Tigrinya and Somali playlists, and from `extra-streams.m3u` in this repo, where you can add your own links (they're tested too).
- Official YouTube channels of Ethiopian stations (EBC, Fana, Amhara, OBN, Kana, Nahoo, Ahadu, Arts and more, listed in `youtube-channels.json`) are checked every 15 minutes (`scripts/check_youtube.py`). The ones live right now go to the top of the Ethiopia tab and play with YouTube's own player.
- Logos come from iptv-org's logo list, then `logos-extra.json` (add your own: channel id → image URL), then the channel website's icon.
- `index.html` is the app (served by GitHub Pages). Channels marked *App only* need the Android app, which can send the headers some streams require.
- `android/` is the Android app. It opens the same guide and plays channels in a full-screen native player. It also shows up on Android TV, where the remote moves between channels.
- Every push to `android/` builds a new APK and publishes it under Releases (`.github/workflows/android.yml`).
