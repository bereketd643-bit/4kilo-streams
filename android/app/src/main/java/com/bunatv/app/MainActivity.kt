package com.bunatv.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.UiModeManager
import android.content.res.Configuration
import android.content.Intent
import android.os.Bundle
import android.webkit.JavascriptInterface
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient

/** Shows the channel guide from GitHub Pages and hands playback to the native player. */
class MainActivity : Activity() {
    companion object {
        const val GUIDE_URL = "https://bereketd643-bit.github.io/4kilo-streams/"
    }

    private lateinit var web: WebView

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        web = WebView(this).apply {
            setBackgroundColor(0xFF0B0D12.toInt())
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            webViewClient = WebViewClient()
            addJavascriptInterface(Bridge(), "Android")
        }
        setContentView(web)
        web.isFocusable = true
        web.isFocusableInTouchMode = true
        web.requestFocus()
        if (savedInstanceState != null) web.restoreState(savedInstanceState)
        else web.loadUrl(GUIDE_URL)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (web.canGoBack()) web.goBack() else super.onBackPressed()
    }

    inner class Bridge {
        @JavascriptInterface
        fun play(url: String, name: String, userAgent: String, referrer: String) {
            runOnUiThread {
                startActivity(
                    Intent(this@MainActivity, PlayerActivity::class.java)
                        .putExtra(PlayerActivity.EXTRA_URL, url)
                        .putExtra(PlayerActivity.EXTRA_NAME, name)
                        .putExtra(PlayerActivity.EXTRA_UA, userAgent)
                        .putExtra(PlayerActivity.EXTRA_REF, referrer)
                )
            }
        }

        @JavascriptInterface
        fun isTv(): Boolean {
            val ui = getSystemService(UI_MODE_SERVICE) as UiModeManager
            return ui.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION
        }
    }
}
