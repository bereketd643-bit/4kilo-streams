# Buna TV

Live TV in your browser and on Android: Ethiopian, News, Sports and Entertainment channels with logos, search and favourites.

**Watch now:** https://bereketd643-bit.github.io/buna-tv/

- `index.html` is the web app (served by GitHub Pages).
- `android/` is the Android Studio project. It opens the same guide and plays channels in a full-screen native player (Media3 ExoPlayer).

Channel lists load live from the free, public [iptv-org](https://github.com/iptv-org/iptv) playlists. YouTube links are skipped. Some channels go offline or are blocked in some countries; if one doesn't play, try another.

## Build the Android app
1. Open the `android` folder in Android Studio.
2. Let Gradle sync.
3. Build > Build APK(s).
