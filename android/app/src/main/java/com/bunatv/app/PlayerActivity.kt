package com.bunatv.app

import android.app.Activity
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.view.KeyEvent
import android.view.View
import android.view.WindowManager
import android.widget.TextView
import android.widget.Toast
import androidx.media3.common.MediaItem
import androidx.media3.common.MimeTypes
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import androidx.media3.ui.PlayerView

/** Full-screen native player for live HLS channels. */
class PlayerActivity : Activity() {
    companion object {
        const val EXTRA_URL = "url"
        const val EXTRA_URLS = "urls"
        const val EXTRA_NAME = "name"
        const val EXTRA_UA = "ua"
        const val EXTRA_REF = "ref"
    }

    private var player: ExoPlayer? = null
    private var urls: List<String> = emptyList()
    private var index = 0
    private val stallCheck = Runnable { if (player?.playbackState == Player.STATE_BUFFERING) nextLink() }
    private lateinit var playerView: PlayerView
    private val handler = Handler(Looper.getMainLooper())

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        setContentView(R.layout.activity_player)
        playerView = findViewById(R.id.playerView)
        @Suppress("DEPRECATION")
        window.decorView.systemUiVisibility = (View.SYSTEM_UI_FLAG_FULLSCREEN
            or View.SYSTEM_UI_FLAG_HIDE_NAVIGATION
            or View.SYSTEM_UI_FLAG_IMMERSIVE_STICKY)

        val title = findViewById<TextView>(R.id.title)
        title.text = intent.getStringExtra(EXTRA_NAME) ?: ""
        handler.postDelayed({ title.visibility = View.GONE }, 4000)
    }

    override fun onStart() {
        super.onStart()
        urls = intent.getStringArrayListExtra(EXTRA_URLS) ?: listOfNotNull(intent.getStringExtra(EXTRA_URL))
        if (urls.isEmpty()) return finish()
        index = index.coerceAtMost(urls.size - 1)
        val ua = intent.getStringExtra(EXTRA_UA).orEmpty()
        val ref = intent.getStringExtra(EXTRA_REF).orEmpty()
        val http = DefaultHttpDataSource.Factory()
            .setAllowCrossProtocolRedirects(true)
            .setUserAgent(ua.ifEmpty { "Mozilla/5.0 (Linux; Android) 4kiloStreams/1.0" })
            .setConnectTimeoutMs(15000)
            .setReadTimeoutMs(15000)
        if (ref.isNotEmpty()) {
            http.setDefaultRequestProperties(mapOf("Referer" to ref))
        }

        player = ExoPlayer.Builder(this)
            .setMediaSourceFactory(DefaultMediaSourceFactory(http))
            .build().also { p ->
                playerView.player = p
                p.addListener(object : Player.Listener {
                    override fun onPlayerError(error: PlaybackException) = nextLink()

                    // A link that stays buffering for 15 seconds is treated as broken
                    override fun onPlaybackStateChanged(state: Int) {
                        handler.removeCallbacks(stallCheck)
                        if (state == Player.STATE_BUFFERING) handler.postDelayed(stallCheck, 15000)
                    }
                })
                p.setMediaItem(mediaItem(urls[index]))
                p.prepare()
                p.playWhenReady = true
            }
    }

    /** Rotate to the next working link, or close if none is left. */
    private fun nextLink() {
        val p = player ?: return
        handler.removeCallbacks(stallCheck)
        if (index + 1 < urls.size) {
            index++
            Toast.makeText(this, "Trying a backup link (${index + 1}/${urls.size})…", Toast.LENGTH_SHORT).show()
            p.setMediaItem(mediaItem(urls[index]))
            p.prepare()
            p.playWhenReady = true
        } else {
            Toast.makeText(this, "This channel is not available right now. Try another one.", Toast.LENGTH_LONG).show()
            finish()
        }
    }

    private fun mediaItem(url: String): MediaItem = MediaItem.Builder().setUri(url).apply {
        if (url.contains(".m3u8", ignoreCase = true) || url.contains(".m3u", ignoreCase = true)) {
            setMimeType(MimeTypes.APPLICATION_M3U8)
        }
    }.build()

    /** TV remote: OK and arrow keys show the player controls. */
    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        when (event.keyCode) {
            KeyEvent.KEYCODE_BACK, KeyEvent.KEYCODE_VOLUME_UP, KeyEvent.KEYCODE_VOLUME_DOWN,
            KeyEvent.KEYCODE_VOLUME_MUTE -> return super.dispatchKeyEvent(event)
        }
        if (!playerView.isControllerFullyVisible && event.action == KeyEvent.ACTION_DOWN) {
            playerView.showController()
            return true
        }
        return playerView.dispatchKeyEvent(event) || super.dispatchKeyEvent(event)
    }

    override fun onStop() {
        super.onStop()
        handler.removeCallbacks(stallCheck)
        player?.release()
        player = null
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }
}
