package com.bunatv.app

import android.annotation.SuppressLint
import android.app.Activity
import android.app.UiModeManager
import android.content.res.Configuration
import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.view.View
import android.webkit.JavascriptInterface
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.FrameLayout
import android.widget.TextView

/** Shows the channel guide from GitHub Pages and hands playback to the native player. */
class MainActivity : Activity() {
    companion object {
        const val GUIDE_URL = "https://bereketd643-bit.github.io/4kilo-streams/"
    }

    private lateinit var web: WebView
    private lateinit var splash: View
    private val handler = Handler(Looper.getMainLooper())
    private val startedAt = SystemClock.elapsedRealtime()
    private var loadFailed = false
    private var fullView: View? = null
    private var fullCallback: WebChromeClient.CustomViewCallback? = null

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        splash = findViewById(R.id.splash)
        splash.setOnClickListener { if (loadFailed) retry() }
        web = findViewById<WebView>(R.id.web).apply {
            setBackgroundColor(0xFF0B0D12.toInt())
            settings.javaScriptEnabled = true
            settings.domStorageEnabled = true
            settings.mediaPlaybackRequiresUserGesture = false
            settings.mixedContentMode = WebSettings.MIXED_CONTENT_ALWAYS_ALLOW
            webViewClient = object : WebViewClient() {
                override fun onPageFinished(view: WebView, url: String) {
                    if (!loadFailed) hideSplash()
                }

                override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                    if (request.isForMainFrame) showError()
                }
            }
            // Lets YouTube's player go full screen
            webChromeClient = object : WebChromeClient() {
                override fun onShowCustomView(view: View, callback: CustomViewCallback) {
                    hideFullScreen()
                    fullView = view
                    fullCallback = callback
                    (window.decorView as FrameLayout).addView(view, FrameLayout.LayoutParams(-1, -1))
                }

                override fun onHideCustomView() = hideFullScreen()
            }
            addJavascriptInterface(Bridge(), "Android")
        }
        web.isFocusable = true
        web.isFocusableInTouchMode = true
        web.requestFocus()
        if (savedInstanceState != null) {
            web.restoreState(savedInstanceState)
            splash.visibility = View.GONE
        } else {
            web.loadUrl(GUIDE_URL)
        }
    }

    private fun hideFullScreen() {
        val v = fullView ?: return
        (window.decorView as FrameLayout).removeView(v)
        fullView = null
        fullCallback?.onCustomViewHidden()
        fullCallback = null
    }

    /** Keep the loading screen up for at least 1.5 s, then fade it out. */
    private fun hideSplash() {
        val wait = (1500 - (SystemClock.elapsedRealtime() - startedAt)).coerceAtLeast(0)
        handler.postDelayed({
            if (loadFailed || splash.visibility != View.VISIBLE) return@postDelayed
            splash.animate().alpha(0f).setDuration(400).withEndAction {
                splash.visibility = View.GONE
                web.requestFocus()
            }.start()
        }, wait)
    }

    private fun showError() {
        loadFailed = true
        splash.animate().cancel()
        splash.alpha = 1f
        splash.visibility = View.VISIBLE
        findViewById<View>(R.id.splashProgress).visibility = View.INVISIBLE
        findViewById<TextView>(R.id.splashStatus).text =
            "No internet connection.\nCheck your connection, then tap to try again."
        splash.requestFocus()
    }

    private fun retry() {
        loadFailed = false
        findViewById<View>(R.id.splashProgress).visibility = View.VISIBLE
        findViewById<TextView>(R.id.splashStatus).text = "Developed by Bereket Daniel"
        web.reload()
    }

    override fun onDestroy() {
        handler.removeCallbacksAndMessages(null)
        super.onDestroy()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    @Deprecated("Deprecated in Java")
    override fun onBackPressed() {
        if (fullView != null) hideFullScreen()
        else if (!loadFailed && web.canGoBack()) web.goBack() else super.onBackPressed()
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

        /** Same as play(), with backup links (one per line) tried in order. */
        @JavascriptInterface
        fun playList(urls: String, name: String, userAgent: String, referrer: String) {
            val list = ArrayList(urls.split("\n").map { it.trim() }.filter { it.isNotEmpty() })
            if (list.isEmpty()) return
            runOnUiThread {
                startActivity(
                    Intent(this@MainActivity, PlayerActivity::class.java)
                        .putExtra(PlayerActivity.EXTRA_URL, list[0])
                        .putStringArrayListExtra(PlayerActivity.EXTRA_URLS, list)
                        .putExtra(PlayerActivity.EXTRA_NAME, name)
                        .putExtra(PlayerActivity.EXTRA_UA, userAgent)
                        .putExtra(PlayerActivity.EXTRA_REF, referrer)
                )
            }
        }

        /** Opens a link outside the app, e.g. a YouTube live stream in the YouTube app. */
        @JavascriptInterface
        fun openUrl(url: String) {
            if (!url.startsWith("https://")) return
            runOnUiThread {
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
                } catch (e: Exception) {
                }
            }
        }

        @JavascriptInterface
        fun isTv(): Boolean {
            val ui = getSystemService(UI_MODE_SERVICE) as UiModeManager
            return ui.currentModeType == Configuration.UI_MODE_TYPE_TELEVISION
        }
    }
}
