package local.mtgassistantgateway.app

import android.Manifest
import android.content.ActivityNotFoundException
import android.content.ClipboardManager
import android.content.ContentValues
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.content.pm.PackageManager
import android.content.pm.ShortcutInfo
import android.content.pm.ShortcutManager
import android.graphics.drawable.Icon
import android.net.ConnectivityManager
import android.net.Network
import android.net.NetworkCapabilities
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Message
import android.os.PowerManager
import android.os.SystemClock
import android.provider.MediaStore
import android.util.Log
import android.view.KeyEvent
import android.view.View
import android.view.ViewGroup
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.ServiceWorkerClient
import android.webkit.ServiceWorkerController
import android.webkit.URLUtil
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebResourceResponse
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.PopupMenu
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.ComponentActivity
import androidx.activity.OnBackPressedCallback
import androidx.browser.auth.AuthTabIntent
import androidx.browser.customtabs.CustomTabsClient
import androidx.browser.customtabs.CustomTabsIntent
import androidx.browser.customtabs.CustomTabsService
import androidx.core.util.Consumer
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout
import androidx.window.java.layout.WindowInfoTrackerCallbackAdapter
import androidx.window.layout.FoldingFeature
import androidx.window.layout.WindowInfoTracker
import androidx.window.layout.WindowLayoutInfo
import java.io.ByteArrayInputStream
import java.util.concurrent.Executors

class MainActivity : ComponentActivity() {
    private lateinit var prefs: Prefs
    private lateinit var origin: String
    private lateinit var web: WebView
    private lateinit var refresh: SwipeRefreshLayout
    @Volatile private var pagePull = true
    private lateinit var progress: ProgressBar
    private lateinit var errorBox: View
    private lateinit var errorText: TextView

    private lateinit var nav: NavPolicy
    @Volatile private var pageGen = 0
    @Volatile private var gatewayPage = false
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var fileMultiple = false
    private var pendingCameraPermission: PermissionRequest? = null
    private var pendingCamera = false
    private var pendingAuto = false
    private var scanReloaded = false
    private var layerOpen = false
    private val backCallback: OnBackPressedCallback = object : OnBackPressedCallback(false) {
        override fun handleOnBackPressed() {
            if (camera != null) {
                closeCamera()
                return
            }
            if (gatewayPage) {
                web.evaluateJavascript(BACK_KEY) { closed -> if (closed != "true") historyBack() }
            } else {
                historyBack()
            }
        }

        private fun historyBack() {
            layerOpen = false
            if (web.canGoBack()) {
                web.goBack()
            } else {
                syncBackCallback()
                if (!isEnabled) onBackPressedDispatcher.onBackPressed()
            }
        }
    }
    private val windowInfo = WindowInfoTrackerCallbackAdapter(WindowInfoTracker.getOrCreate(this))
    private val foldListener = Consumer<WindowLayoutInfo> { info ->
        fold = info.displayFeatures.filterIsInstance<FoldingFeature>().firstOrNull()
        camera?.onFold(fold)
    }
    private var fold: FoldingFeature? = null
    private var camera: CameraPanel? = null
    private var nightMode = 0
    private var themePending = false
    private val glueNonce = java.security.SecureRandom().let { r -> ByteArray(16).also(r::nextBytes) }.joinToString("") { "%02x".format(it) }
    @Volatile private var photo: Pair<Int, ByteArray>? = null
    private var photoSeq = 0
    private lateinit var root: FrameLayout
    private lateinit var fab: ImageButton
    private var retryHome = false
    private lateinit var updater: Updater
    private lateinit var updateBar: View
    private lateinit var updateText: TextView
    private lateinit var updateNow: Button
    private lateinit var updateLater: Button
    private var updateOffer: AppUpdate.Offer? = null
    private var signInPosted = false
    private val reconnect = Reconnect()
    private var networkCallback: ConnectivityManager.NetworkCallback? = null

    override fun onConfigurationChanged(newConfig: android.content.res.Configuration) {
        super.onConfigurationChanged(newConfig)
        val night = newConfig.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK
        themePending = night != nightMode
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        nightMode = resources.configuration.uiMode and android.content.res.Configuration.UI_MODE_NIGHT_MASK
        prefs = Prefs(this)
        val saved = prefs.gatewayOrigin
        if (saved == null) {
            startActivity(Intent(this, SetupActivity::class.java))
            finish()
            return
        }
        origin = saved
        nav = NavPolicy(origin, prefs.providerFor(origin))
        fetchProvider()
        onBackPressedDispatcher.addCallback(this, backCallback)
        setContentView(R.layout.activity_main)
        root = findViewById(R.id.root)
        Insets.padSystemBars(root)
        web = findViewById(R.id.web)
        setUpPullRefresh()
        progress = findViewById(R.id.progress)
        errorBox = findViewById(R.id.error_box)
        errorText = findViewById(R.id.error_text)
        findViewById<Button>(R.id.error_retry).setOnClickListener {
            errorBox.visibility = View.GONE
            if (retryHome) web.loadUrl(origin + "/") else web.reload()
            retryHome = false
        }
        findViewById<Button>(R.id.error_change).setOnClickListener { changeGateway() }
        shortcutWork.execute { dropDynamicShortcuts() }
        fab = findViewById(R.id.fab)
        fab.setOnClickListener { showMenu(it) }
        fab.visibility = View.GONE
        setUpUpdates()
        if (savedInstanceState == null) updater.checkAtSetPoint()
        NotifyService.start(this)
        configureWebView()
        val signInCode = takeSignInCode(intent)
        val linked = if (signInCode != null) null else linkedPage(takeLink(intent))
        when {
            signInCode != null -> if (!finishBrowserSignIn(signInCode)) web.loadUrl(origin + "/")
            savedInstanceState != null -> {
                val restored = web.restoreState(savedInstanceState)
                if (restored == null || restored.currentItem?.url in listOf(null, BLANK)) web.loadUrl(origin + "/")
            }
            linked != null -> web.loadUrl(linked)
            else -> web.loadUrl(origin + "/")
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        takeSignInCode(intent)?.let { finishBrowserSignIn(it); return }
        val url = linkedPage(takeLink(intent)) ?: return
        if (camera != null) closeCamera()
        web.loadUrl(url)
    }

    override fun onStart() {
        super.onStart()
        windowInfo.addWindowLayoutInfoListener(this, mainExecutor, foldListener)
        watchNetwork()
    }

    override fun onStop() {
        unwatchNetwork()
        windowInfo.removeWindowLayoutInfoListener(foldListener)
        super.onStop()
    }

    private fun watchNetwork() {
        if (networkCallback != null || !this::web.isInitialized) return
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val callback = object : ConnectivityManager.NetworkCallback() {
            override fun onCapabilitiesChanged(network: Network, caps: NetworkCapabilities) {
                networkChanged(
                    caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET) &&
                        caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED),
                )
            }

            override fun onLost(network: Network) = networkChanged(false)
        }
        try {
            cm.registerDefaultNetworkCallback(callback, Handler(mainLooper))
            networkCallback = callback
        } catch (e: RuntimeException) {
            Log.w(TAG, "network callback not registered", e)
        }
    }

    private fun unwatchNetwork() {
        val callback = networkCallback ?: return
        networkCallback = null
        reconnect.reset()
        try {
            getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(callback)
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "network callback already gone", e)
        }
    }

    private fun networkChanged(usable: Boolean) {
        if (networkCallback == null || isFinishing || isDestroyed) return
        val errorShowing = errorBox.visibility == View.VISIBLE && !retryHome
        if (reconnect.onNetwork(usable, errorShowing, SystemClock.elapsedRealtime())) {
            errorBox.visibility = View.GONE
            web.reload()
        }
    }

    override fun dispatchKeyEvent(event: KeyEvent): Boolean {
        if (event.keyCode == KeyEvent.KEYCODE_REFRESH && this::web.isInitialized) return web.dispatchKeyEvent(event)
        return super.dispatchKeyEvent(event)
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
    }

    private fun configureWebView() {
        val s: WebSettings = web.settings
        s.javaScriptEnabled = true
        s.domStorageEnabled = true
        s.mediaPlaybackRequiresUserGesture = false
        s.allowFileAccess = false
        s.allowContentAccess = false
        s.setSupportMultipleWindows(true)
        s.javaScriptCanOpenWindowsAutomatically = false
        s.mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
        s.safeBrowsingEnabled = true
        s.setSupportZoom(false)
        s.textZoom = Math.round(resources.configuration.fontScale * 100)
        s.userAgentString = s.userAgentString + " MTGAssistant/" + BuildConfig.VERSION_NAME
        CookieManager.getInstance().setAcceptCookie(true)
        CookieManager.getInstance().setAcceptThirdPartyCookies(web, false)
        web.addJavascriptInterface(NativeBridge(), "MtgNative")
        web.webViewClient = Client()
        ServiceWorkerController.getInstance().setServiceWorkerClient(ServiceWorkerClients.photo(this))
        web.webChromeClient = Chrome()
        web.setDownloadListener { url, userAgent, contentDisposition, mimeType, _ ->
            download(url, userAgent, contentDisposition, mimeType)
        }
    }


    private fun setUpPullRefresh() {
        refresh = findViewById(R.id.refresh)
        refresh.setProgressBackgroundColorSchemeResource(R.color.accent)
        refresh.setColorSchemeResources(R.color.on_accent)
        val dp = resources.displayMetrics.density
        refresh.setProgressViewOffset(false, (8 * dp).toInt(), (72 * dp).toInt())
        refresh.setOnChildScrollUpCallback { _, _ -> !pagePull || web.canScrollVertically(-1) }
        refresh.setOnRefreshListener { pull() }
        refresh.isEnabled = false
    }

    private fun pull() {
        val url = web.url
        if (url == null || !PullRefresh.offered(origin, url)) {
            pullDone()
            return
        }
        web.loadUrl(PullRefresh.target(url), PullRefresh.HEADERS)
    }

    private fun pullDone() {
        if (refresh.isRefreshing) refresh.isRefreshing = false
    }


    private fun setUpUpdates() {
        updateBar = findViewById(R.id.update_bar)
        updateText = findViewById(R.id.update_text)
        updateNow = findViewById(R.id.update_now)
        updateLater = findViewById(R.id.update_later)
        updateLater.setOnClickListener {
            updateOffer?.let(updater::later)
            updateBar.visibility = View.GONE
        }
        updateNow.setOnClickListener { updateOffer?.let(updater::install) }
        updater = Updater(this, object : Updater.Ui {
            override fun showOffer(offer: AppUpdate.Offer) {
                updateOffer = offer
                updateText.text = getString(R.string.update_available, offer.version)
                updateNow.visibility = View.VISIBLE
                updateLater.visibility = View.VISIBLE
                updateBar.visibility = View.VISIBLE
            }

            override fun showWorking(text: String) {
                updateText.text = text
                updateNow.visibility = View.GONE
                updateLater.visibility = View.GONE
                updateBar.visibility = View.VISIBLE
            }

            override fun hideOffer() {
                updateBar.visibility = View.GONE
            }
        })
    }


    private fun showMenu(anchor: View) {
        val menu = PopupMenu(this, anchor)
        menu.menuInflater.inflate(R.menu.main, menu.menu)
        menu.setOnMenuItemClickListener { item ->
            when (item.itemId) {
                R.id.menu_scan -> startScan(auto = false)
                R.id.menu_reload -> web.reload()
                R.id.menu_paste -> pasteLink()
                R.id.menu_gateway -> changeGateway()
                R.id.menu_update -> checkForUpdates()
            }
            true
        }
        menu.show()
    }

    private fun checkForUpdates() {
        Toast.makeText(this, getString(R.string.update_checking), Toast.LENGTH_SHORT).show()
        updater.check(manual = true)
    }


    private var pendingPushKey: String? = null

    private fun startNotifications(key: String) {
        if (!Push.isKey(key)) return
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            pendingPushKey = key
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_PERM_NOTIFY)
            return
        }
        if (!NotifyService.canPost(this)) {
            web.reload()
            return
        }
        if (prefs.pushKey != key) {
            NotifyService.stop(this)
            prefs.pushKey = key
        }
        NotifyService.start(this)
        askToRunInBackground()
        web.reload()
    }

    private fun askToRunInBackground() {
        if (prefs.batteryAsked) return
        val power = getSystemService(PowerManager::class.java) ?: return
        if (power.isIgnoringBatteryOptimizations(packageName)) return
        prefs.batteryAsked = true
        try {
            @android.annotation.SuppressLint("BatteryLife")
            val ask = Intent(android.provider.Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS, Uri.fromParts("package", packageName, null))
            startActivity(ask)
        } catch (e: ActivityNotFoundException) {
            Log.w(TAG, "no battery settings screen")
        }
    }

    private fun notificationsState(key: String): String = when {
        !NotifyService.canPost(this) &&
            (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU || prefs.notifyAsked) -> "blocked"
        prefs.pushKey == key && Push.isKey(key) && NotifyService.canPost(this) -> "connected"
        else -> "off"
    }

    private fun changeGateway() {
        startActivity(Intent(this, SetupActivity::class.java))
        finish()
    }

    private fun dropDynamicShortcuts() {
        val sm = getSystemService(ShortcutManager::class.java) ?: return
        try {
            val old = sm.dynamicShortcuts.map { it.id }.filter { it in setOf("decks", "scan", "proposals") }
            if (old.isNotEmpty()) sm.removeDynamicShortcuts(old)
        } catch (e: IllegalStateException) {
            Log.w(TAG, "old shortcuts not removed: ${e.message}")
        }
    }

    private fun syncWatchlistShortcut(on: Boolean) {
        val sm = getSystemService(ShortcutManager::class.java) ?: return
        val id = GatewayUrl.dynamicShortcutId("watchlist")
        try {
            val has = sm.dynamicShortcuts.any { it.id == id }
            if (on && !has) {
                val intent = Intent(GatewayUrl.SHORTCUT_ACTION)
                    .setClassName(packageName, MainActivity::class.java.name)
                    .putExtra(GatewayUrl.SHORTCUT_PAGE, "watchlist")
                val info = ShortcutInfo.Builder(this, id)
                    .setShortLabel(getString(R.string.shortcut_watchlist))
                    .setIcon(Icon.createWithResource(this, R.mipmap.ic_launcher))
                    .setIntent(intent)
                    .setRank(0)
                    .build()
                sm.addDynamicShortcuts(listOf(info))
            } else if (!on && has) {
                sm.removeDynamicShortcuts(listOf(id))
            }
        } catch (e: IllegalStateException) {
            Log.w(TAG, "watchlist shortcut not changed: ${e.message}")
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "watchlist shortcut not changed: ${e.message}")
        }
    }

    private fun pasteLink() {
        val clip = getSystemService(ClipboardManager::class.java)?.primaryClip
        val texts = mutableListOf<String?>()
        if (clip != null) {
            for (i in 0 until clip.itemCount) {
                val item = clip.getItemAt(i)
                texts.add(item.text?.toString())
                texts.add(item.uri?.toString())
            }
        }
        val url = linkedPage(SharedLink.resolve(origin, texts), copied = true) ?: return
        if (camera != null) closeCamera()
        web.loadUrl(url)
    }

    private fun syncFab() {
        fab.visibility = if (camera == null && !gatewayPage) View.VISIBLE else View.GONE
    }

    private fun startScan(auto: Boolean = pendingAuto) {
        if (camera != null) return
        pendingAuto = auto
        if (checkSelfPermission(Manifest.permission.CAMERA) != PackageManager.PERMISSION_GRANTED) {
            pendingCamera = true
            requestPermissions(arrayOf(Manifest.permission.CAMERA), REQ_PERM_NATIVE_CAMERA)
            return
        }
        if (onScanPage()) {
            web.evaluateJavascript(ScanGlue.OWN_CAMERA) { own ->
                if (own == "true") {
                    pendingCamera = false
                    pendingAuto = false
                    web.evaluateJavascript(ScanGlue.SHOW_CAMERA, null)
                } else {
                    openPanelOnPage()
                }
            }
        } else {
            pendingCamera = true
            web.loadUrl(GatewayUrl.join(origin, "/scan"))
        }
    }

    private fun openPanelOnPage() {
        web.evaluateJavascript(ScanGlue.READY) { ready ->
            if (ready == "true") {
                scanReloaded = false
                web.evaluateJavascript(ScanGlue.BEGIN) {
                    if (camera == null && !isDestroyed) openCamera(pendingAuto)
                    pendingAuto = false
                }
            } else if (!scanReloaded) {
                scanReloaded = true
                pendingCamera = true
                web.loadUrl(GatewayUrl.join(origin, "/scan"))
            } else {
                scanReloaded = false
                Toast.makeText(this, getString(R.string.scan_page_too_old), Toast.LENGTH_LONG).show()
            }
        }
    }


    private val authTab = AuthTabIntent.registerActivityResultLauncher(this) { onAuthTabResult(it) }
    private enum class SignInLeg { HTTPS_AUTH_TAB, SCHEME_AUTH_TAB, CUSTOM_TAB }
    private data class AuthTabSignIn(val next: String?, val fresh: Boolean, val leg: SignInLeg)
    private var authTabSignIn: AuthTabSignIn? = null

    private fun authTabBrowser(): String? {
        val default = CustomTabsClient.getPackageName(this, emptyList())
        @Suppress("DEPRECATION")
        val installed = packageManager.queryIntentServices(Intent(CustomTabsService.ACTION_CUSTOM_TABS_CONNECTION), 0)
            .mapNotNull { it.serviceInfo?.packageName }
        val browser = BrowserSignIn.pickAuthTabBrowser(default, installed, ::isSystemApp) {
            CustomTabsClient.isAuthTabSupported(this, it)
        }
        Log.i(TAG, "sign-in: default browser $default, Custom Tabs browsers $installed, Auth Tab in ${browser ?: "none"}")
        return browser
    }

    private fun customTabBrowser(): String? {
        val probe = Intent(Intent.ACTION_VIEW, Uri.parse("https://example.com/")).addCategory(Intent.CATEGORY_BROWSABLE)
        @Suppress("DEPRECATION")
        val default = packageManager.resolveActivity(probe, PackageManager.MATCH_DEFAULT_ONLY)?.activityInfo?.packageName
        @Suppress("DEPRECATION")
        val browsers = packageManager.queryIntentActivities(probe, PackageManager.MATCH_ALL).mapNotNull { it.activityInfo?.packageName }
        return BrowserSignIn.customTabBrowser(default, browsers, packageName, ::isSystemApp)
    }

    private fun isSystemApp(pkg: String): Boolean = try {
        val flags = packageManager.getApplicationInfo(pkg, 0).flags
        flags and (ApplicationInfo.FLAG_SYSTEM or ApplicationInfo.FLAG_UPDATED_SYSTEM_APP) != 0
    } catch (e: PackageManager.NameNotFoundException) {
        false
    }

    private fun startBrowserSignIn(next: String?, fresh: Boolean, first: SignInLeg = SignInLeg.HTTPS_AUTH_TAB) {
        val verifier = BrowserSignIn.newVerifier()
        prefs.setPendingSignIn(origin, verifier, System.currentTimeMillis())
        val challenge = BrowserSignIn.challengeOf(verifier)
        val browser = if (first != SignInLeg.CUSTOM_TAB) authTabBrowser() else null
        if (browser != null) {
            val host = if (first == SignInLeg.HTTPS_AUTH_TAB) BrowserSignIn.authTabHost(origin) else null
            val leg = if (host != null) SignInLeg.HTTPS_AUTH_TAB else SignInLeg.SCHEME_AUTH_TAB
            if (first == SignInLeg.HTTPS_AUTH_TAB && host == null) {
                Log.i(TAG, "sign-in: the gateway's address can't take an https Auth Tab return; the app's scheme instead")
            }
            try {
                val url = Uri.parse(BrowserSignIn.startUrl(origin, next, challenge, fresh, schemeReturn = host == null))
                val tab = AuthTabIntent.Builder().build()
                tab.intent.setPackage(browser)
                if (host != null) tab.launch(authTab, url, host, BrowserSignIn.RETURN_PATH)
                else tab.launch(authTab, url, BrowserSignIn.SCHEME)
                authTabSignIn = AuthTabSignIn(next, fresh, leg)
                Log.i(TAG, "sign-in: Auth Tab ($leg) opened in $browser")
                return
            } catch (e: ActivityNotFoundException) {
                Log.i(TAG, "sign-in: Auth Tab could not open in $browser; a Custom Tab instead")
            }
        }
        val url = Uri.parse(BrowserSignIn.startUrl(origin, next, challenge, fresh, customTab = true))
        try {
            val tab = CustomTabsIntent.Builder().setShowTitle(true).build()
            val pick = customTabBrowser()
            if (pick != null) {
                tab.intent.setPackage(pick)
                tab.launchUrl(this, url)
            } else {
                tab.intent.data = url
                startActivity(
                    Intent.createChooser(tab.intent, null)
                        .putExtra(Intent.EXTRA_EXCLUDE_COMPONENTS, arrayOf(ComponentName(this, MainActivity::class.java))),
                )
            }
            Log.i(TAG, "sign-in: Custom Tab opened in ${pick ?: "the browser picked"}; it ends on the page that opens the app")
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, getString(R.string.sign_in_no_browser), Toast.LENGTH_LONG).show()
        }
    }

    private fun onAuthTabResult(result: AuthTabIntent.AuthResult) {
        val started = authTabSignIn
        authTabSignIn = null
        Log.i(TAG, "sign-in: Auth Tab (${started?.leg}) result ${result.resultCode}")
        when (result.resultCode) {
            AuthTabIntent.RESULT_OK -> {
                val returned = result.resultUri?.toString()
                val code = BrowserSignIn.codeOfReturn(origin, returned) ?: BrowserSignIn.codeOfSchemeReturn(returned)
                when {
                    code != null -> finishBrowserSignIn(code)
                    BrowserSignIn.isSchemeRefusal(returned) -> {
                        Log.i(TAG, "sign-in: the gateway refused the scheme return; a Custom Tab instead")
                        Toast.makeText(this, getString(R.string.sign_in_finish_in_browser), Toast.LENGTH_LONG).show()
                        started?.let { startBrowserSignIn(it.next, it.fresh, SignInLeg.CUSTOM_TAB) }
                    }
                    else -> Toast.makeText(this, getString(R.string.sign_in_not_started), Toast.LENGTH_LONG).show()
                }
            }
            AuthTabIntent.RESULT_VERIFICATION_FAILED, AuthTabIntent.RESULT_VERIFICATION_TIMED_OUT -> {
                if (started == null) {
                    Log.i(TAG, "sign-in: Auth Tab could not verify the app, and the sign-in it ran is gone")
                    Toast.makeText(this, getString(R.string.sign_in_interrupted), Toast.LENGTH_LONG).show()
                } else {
                    val nextLeg = if (started.leg == SignInLeg.HTTPS_AUTH_TAB) SignInLeg.SCHEME_AUTH_TAB else SignInLeg.CUSTOM_TAB
                    Log.i(TAG, "sign-in: Auth Tab could not verify the app; trying $nextLeg")
                    startBrowserSignIn(started.next, started.fresh, nextLeg)
                }
            }
            else -> Unit
        }
    }

    private fun finishBrowserSignIn(code: String): Boolean {
        val verifier = prefs.takePendingSignIn(origin, System.currentTimeMillis())
        if (verifier == null) {
            Toast.makeText(this, getString(R.string.sign_in_not_started), Toast.LENGTH_LONG).show()
            return false
        }
        if (camera != null) closeCamera()
        errorBox.visibility = View.GONE
        signInPosted = true
        web.postUrl(GatewayUrl.join(origin, BrowserSignIn.FINISH_PATH), BrowserSignIn.finishBody(code, verifier))
        return true
    }

    private fun takeSignInCode(intent: Intent?): String? {
        if (intent?.action != Intent.ACTION_VIEW) return null
        val data = intent.data ?: return null
        val code = BrowserSignIn.codeOf(data.scheme, data.host, data.getQueryParameter("code")) ?: return null
        intent.action = null
        return code
    }

    private fun onScanPage(): Boolean =
        GatewayUrl.isGateway(origin, web.url) && GatewayUrl.pathStartsWith(web.url, "/scan")

    private fun scanPageReady() {
        web.evaluateJavascript(ScanGlue.install(glueNonce)) {
            if (pendingCamera) {
                pendingCamera = false
                startScan()
            }
        }
    }


    private fun openCamera(auto: Boolean = false) {
        lateinit var panel: CameraPanel
        panel = CameraPanel(this, root, object : CameraPanel.Host {
            override fun photo(jpeg: ByteArray, guide: FloatArray?) {
                if (!onScanPage()) {
                    panel.handoffFailed()
                    return
                }
                val n = ++photoSeq
                val js = try {
                    ScanGlue.onPhoto(ScanGlue.photoUrl(origin, n), guide)
                } catch (e: IllegalArgumentException) {
                    panel.handoffFailed()
                    return
                }
                photo = n to jpeg
                web.evaluateJavascript(js) { result ->
                    val seq = ScanGlue.acceptedSeq(result)
                    if (seq != null) panel.photoAccepted(seq) else panel.handoffFailed()
                }
            }

            override fun continuous(on: Boolean) {
                web.evaluateJavascript(ScanGlue.setContinuous(on), null)
            }

            override fun photoDirect(seq: Int) {
                if (!onScanPage()) return
                val current = photo
                val jpeg = if (current != null && current.first == seq) current.second else ByteArray(0)
                if (current != null && current.first == seq) photo = null
                val b64 = android.util.Base64.encodeToString(jpeg, android.util.Base64.NO_WRAP)
                web.evaluateJavascript(ScanGlue.photoData(seq, b64), null)
            }

            override fun undo() {
                web.evaluateJavascript(ScanGlue.UNDO, null)
            }

            override fun close() = closeCamera()
        }, glueNonce)
        camera = panel
        root.addView(panel.view, root.indexOfChild(fab))
        fab.visibility = View.GONE
        panel.onFold(fold)
        panel.resume()
        if (auto) panel.startAuto()
        syncBackCallback()
    }

    private fun closeCamera() {
        val panel = camera ?: return
        camera = null
        root.removeView(panel.view)
        photo = null
        syncFab()
        syncBackCallback()
        panel.destroy {
            if (!isDestroyed && onScanPage()) web.evaluateJavascript(ScanGlue.END, null)
        }
    }


    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        when (requestCode) {
            REQ_FILE -> {
                val cb = fileCallback ?: return
                fileCallback = null
                val clip = data?.clipData
                val uris = if (resultCode != android.app.Activity.RESULT_OK || data == null) emptyList() else FilePick.picked(
                    data.data,
                    if (clip == null) emptyList() else (0 until clip.itemCount).mapNotNull { clip.getItemAt(it).uri },
                    fileMultiple,
                )
                if (uris.isEmpty()) {
                    cb.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
                    return
                }
                Thread({
                    val out = FilePick.forPage(applicationContext, uris)
                    runOnUiThread { cb.onReceiveValue(out) }
                }, "file-pick").start()
            }
            else -> super.onActivityResult(requestCode, resultCode, data)
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<String>, grantResults: IntArray) {
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        when (requestCode) {
            REQ_PERM_WEB_CAMERA -> {
                val req = pendingCameraPermission
                pendingCameraPermission = null
                if (req == null) return
                if (granted) req.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) else req.deny()
            }
            REQ_PERM_NOTIFY -> {
                prefs.notifyAsked = true
                val key = pendingPushKey
                pendingPushKey = null
                if (key != null && granted) {
                    startNotifications(key)
                } else {
                    if (key != null) Toast.makeText(this, getString(R.string.notify_permission_denied), Toast.LENGTH_LONG).show()
                    web.reload()
                }
            }
            REQ_PERM_NATIVE_CAMERA -> {
                if (granted && pendingCamera) {
                    pendingCamera = false
                    startScan()
                } else {
                    pendingCamera = false
                    if (!shouldShowRequestPermissionRationale(Manifest.permission.CAMERA)) {
                        Toast.makeText(this, getString(R.string.camera_permission_settings), Toast.LENGTH_LONG).show()
                        try {
                            startActivity(
                                Intent(android.provider.Settings.ACTION_APPLICATION_DETAILS_SETTINGS, Uri.fromParts("package", packageName, null))
                            )
                        } catch (e: ActivityNotFoundException) {
                        }
                    } else {
                        Toast.makeText(this, getString(R.string.camera_permission_needed), Toast.LENGTH_LONG).show()
                    }
                }
            }
            else -> super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        }
    }


    private fun fetchProvider() {
        val gateway = origin
        val app = applicationContext
        Thread {
            val provider = try {
                val conn = java.net.URL(gateway + GatewayUrl.APP_CONFIG_PATH).openConnection() as java.net.HttpURLConnection
                try {
                    conn.instanceFollowRedirects = false
                    conn.useCaches = false
                    conn.connectTimeout = 10_000
                    conn.readTimeout = 10_000
                    if (conn.responseCode != 200) null
                    else GatewayUrl.parseProvider(String(conn.inputStream.use { it.readNBytesCompat(4096) }, Charsets.UTF_8))
                } finally {
                    conn.disconnect()
                }
            } catch (e: java.io.IOException) {
                null
            } ?: return@Thread
            Handler(app.mainLooper).post {
                Prefs(app).setProvider(gateway, provider)
                if (!isDestroyed && origin == gateway) nav.pin(provider)
            }
        }.start()
    }

    private fun java.io.InputStream.readNBytesCompat(max: Int): ByteArray {
        val out = java.io.ByteArrayOutputStream()
        val buf = ByteArray(1024)
        while (out.size() < max) {
            val n = read(buf, 0, minOf(buf.size, max - out.size()))
            if (n < 0) break
            out.write(buf, 0, n)
        }
        return out.toByteArray()
    }

    private fun openExternal(uri: Uri) {
        val intent = Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE)
        intent.component = null
        intent.selector = null
        try {
            startActivity(intent)
        } catch (e: ActivityNotFoundException) {
            Toast.makeText(this, getString(R.string.no_app_for_link), Toast.LENGTH_SHORT).show()
        }
    }

    private fun download(url: String, userAgent: String, contentDisposition: String, mimeType: String) {
        if (!GatewayUrl.isGateway(origin, url)) {
            val scheme = Uri.parse(url).scheme?.lowercase()
            if (scheme == "https" || scheme == "http") openExternal(Uri.parse(url))
            return
        }
        val name = URLUtil.guessFileName(url, contentDisposition, mimeType)
        val type = mimeType.ifBlank { "application/octet-stream" }
        val cookie = CookieManager.getInstance().getCookie(url)
        val app = applicationContext
        Toast.makeText(this, getString(R.string.downloading, name), Toast.LENGTH_SHORT).show()
        Thread {
            val message = try {
                fetchToDownloads(app, url, userAgent, cookie, name, type)
            } catch (e: java.io.IOException) {
                app.getString(R.string.download_failed, name)
            }
            Handler(app.mainLooper).post { Toast.makeText(app, message, Toast.LENGTH_LONG).show() }
        }.start()
    }

    private fun fetchToDownloads(app: Context, url: String, userAgent: String, cookie: String?, name: String, type: String): String {
        val resolver = app.contentResolver
        val conn = java.net.URL(url).openConnection() as java.net.HttpURLConnection
        try {
            conn.instanceFollowRedirects = false
            conn.connectTimeout = 15_000
            conn.readTimeout = 30_000
            conn.setRequestProperty("User-Agent", userAgent)
            if (cookie != null) conn.setRequestProperty("Cookie", cookie)
            val code = conn.responseCode
            if (code in 300..399 || code == 401) return app.getString(R.string.download_signed_out)
            if (code != 200) return app.getString(R.string.download_failed, name)
            val values = ContentValues().apply {
                put(MediaStore.Downloads.DISPLAY_NAME, name)
                put(MediaStore.Downloads.MIME_TYPE, type)
                put(MediaStore.Downloads.IS_PENDING, 1)
            }
            val item = resolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                ?: return app.getString(R.string.download_failed, name)
            try {
                val out = resolver.openOutputStream(item) ?: throw java.io.IOException("no output stream")
                out.use { o -> conn.inputStream.use { it.copyTo(o) } }
                values.clear()
                values.put(MediaStore.Downloads.IS_PENDING, 0)
                resolver.update(item, values, null, null)
            } catch (e: java.io.IOException) {
                resolver.delete(item, null, null)
                throw e
            }
            return app.getString(R.string.download_saved, name)
        } finally {
            conn.disconnect()
        }
    }

    private fun syncBackCallback() {
        backCallback.isEnabled = camera != null || web.canGoBack() || layerOpen
    }

    private fun takeLink(intent: Intent?): SharedLink.Target? {
        if (intent == null) return null
        val target = when (intent.action) {
            Intent.ACTION_VIEW -> {
                val raw = intent.dataString?.trim()
                when {
                    raw == null -> SharedLink.Target.None
                    GatewayUrl.isGateway(origin, raw) -> SharedLink.Target.Open(raw)
                    else -> SharedLink.resolve(origin, listOf(raw))
                }
            }
            Intent.ACTION_SEND -> {
                val texts = mutableListOf<String?>(
                    intent.getCharSequenceExtra(Intent.EXTRA_TEXT)?.toString(),
                    intent.getStringExtra(Intent.EXTRA_HTML_TEXT),
                )
                intent.clipData?.let { clip ->
                    for (i in 0 until clip.itemCount) {
                        val item = clip.getItemAt(i)
                        texts.add(item.text?.toString())
                        texts.add(item.htmlText)
                        texts.add(item.uri?.toString())
                    }
                }
                texts.add(intent.getCharSequenceExtra(Intent.EXTRA_SUBJECT)?.toString())
                texts.add(intent.getCharSequenceExtra(Intent.EXTRA_TITLE)?.toString())
                val stream = if (android.os.Build.VERSION.SDK_INT >= 33) {
                    intent.getParcelableExtra(Intent.EXTRA_STREAM, Uri::class.java)
                } else {
                    @Suppress("DEPRECATION") intent.getParcelableExtra(Intent.EXTRA_STREAM)
                }
                texts.add(stream?.toString())
                SharedLink.resolve(origin, texts, file = stream != null)
            }
            GatewayUrl.SHORTCUT_ACTION -> {
                val path = GatewayUrl.shortcutPath(intent.getStringExtra(GatewayUrl.SHORTCUT_PAGE)) ?: "/"
                SharedLink.Target.Open(GatewayUrl.join(origin, path))
            }
            else -> return null
        }
        intent.action = null
        return target
    }

    private fun linkedPage(target: SharedLink.Target?, copied: Boolean = false): String? {
        val message = when (target) {
            null -> return null
            is SharedLink.Target.Open -> return target.url
            is SharedLink.Target.Other -> {
                val host = SharedLink.hostOf(target.first) ?: target.first
                when {
                    copied -> getString(R.string.clip_other, host)
                    SharedLink.isDiscord(target.first) -> getString(R.string.link_discord_message)
                    else -> getString(R.string.link_other_gateway, host)
                }
            }
            SharedLink.Target.File -> getString(R.string.link_file_shared)
            SharedLink.Target.None -> getString(if (copied) R.string.clip_none else R.string.link_none_shared)
        }
        Toast.makeText(this, message, Toast.LENGTH_LONG).show()
        return null
    }

    override fun onPause() {
        Updater.inFront = false
        camera?.pause()
        web.onPause()
        CookieManager.getInstance().flush()
        super.onPause()
    }

    override fun onResume() {
        super.onResume()
        web.onResume()
        camera?.resume()
        Updater.inFront = true
        if (this::updater.isInitialized) updater.checkIfDue()
    }

    override fun onDestroy() {
        camera?.destroy {}
        camera = null
        ServiceWorkerClients.release(this)
        if (this::web.isInitialized) web.destroy()
        super.onDestroy()
    }


    internal fun photoResponse(url: String): WebResourceResponse? {
        if (!this::origin.isInitialized) return null
        val wanted = ScanGlue.photoSeqOf(origin, url) ?: return null
        val current = photo
        if (current == null || wanted != current.first) {
            return WebResourceResponse("text/plain", "utf-8", 404, "Gone", emptyMap(), ByteArrayInputStream(ByteArray(0)))
        }
        val headers = mapOf("Cache-Control" to "no-store", "Content-Length" to current.second.size.toString())
        return WebResourceResponse("image/jpeg", null, 200, "OK", headers, ByteArrayInputStream(current.second))
    }

    private inner class Client : WebViewClient() {
        override fun shouldInterceptRequest(view: WebView, request: WebResourceRequest): WebResourceResponse? =
            photoResponse(request.url.toString())

        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            return when (nav.decide(request.url.toString(), request.isForMainFrame, request.isRedirect, request.hasGesture())) {
                Nav.STAY -> false
                Nav.BROWSER -> {
                    if (request.hasGesture() || nav.openUnasked(SystemClock.elapsedRealtime())) {
                        openExternal(request.url)
                    }
                    true
                }
                Nav.DROP -> true
            }
        }

        override fun onPageStarted(view: WebView, url: String, favicon: android.graphics.Bitmap?) {
            if (url == BLANK) return
            progress.progress = 0
            progress.visibility = View.VISIBLE
            errorBox.visibility = View.GONE
            val allowed = nav.pageStarted(url)
            gatewayPage = GatewayUrl.isGateway(origin, url)
            pageGen++
            layerOpen = false
            syncFab()
            pagePull = true
            refresh.isEnabled = allowed && PullRefresh.offered(origin, url)
            if (!allowed) {
                view.stopLoading()
                if (nav.handOff(SystemClock.elapsedRealtime())) {
                    openExternal(Uri.parse(url))
                    view.loadUrl(origin + "/")
                } else {
                    view.loadUrl(BLANK)
                    progress.visibility = View.GONE
                    retryHome = true
                    errorText.text = getString(R.string.page_elsewhere)
                    errorBox.visibility = View.VISIBLE
                }
            }
        }

        override fun onPageFinished(view: WebView, url: String) {
            progress.visibility = View.GONE
            pullDone()
            if (url == BLANK) {
                view.clearHistory()
                syncBackCallback()
                return
            }
            val gateway = GatewayUrl.isGateway(origin, url)
            val signedIn = gateway && !GatewayUrl.isSignInPage(origin, url) && (nav.signingIn || signInPosted)
            if (nav.pageFinished(url)) view.clearHistory()
            syncBackCallback()
            if (signedIn) {
                signInPosted = false
                updater.checkAtSetPoint()
            }
            if (themePending && fileCallback == null) {
                themePending = false
                recreate()
                return
            }
            if (camera != null) closeCamera()
            if (gateway) {
                view.evaluateJavascript(GatewayUrl.WATCHLIST_PROBE) { v ->
                    GatewayUrl.watchlistShortcutWanted(v)?.let { on -> shortcutWork.execute { syncWatchlistShortcut(on) } }
                }
            }
            if (gateway && GatewayUrl.pathStartsWith(url, "/scan")) {
                scanPageReady()
            } else {
                pendingCamera = false
            }
        }

        override fun onReceivedHttpError(view: WebView, request: WebResourceRequest, errorResponse: WebResourceResponse) {
            if (!request.isForMainFrame) return
            val url = request.url.toString()
            if (GatewayUrl.isGateway(origin, url) && errorResponse.statusCode in 502..504) {
                progress.visibility = View.GONE
                pullDone()
                val names = errorResponse.responseHeaders?.keys
                if (names?.any { it.equals(BUSY_HEADER, ignoreCase = true) } == true) return
                val offline = names?.any { it.equals(OFFLINE_HEADER, ignoreCase = true) } == true
                errorText.text = getString(if (offline) R.string.page_offline else R.string.gateway_down)
                errorBox.visibility = View.VISIBLE
                return
            }
            if (!pendingCamera) return
            if (GatewayUrl.isGateway(origin, url) && GatewayUrl.pathStartsWith(url, "/scan") && errorResponse.statusCode == 404) {
                pendingCamera = false
                scanReloaded = false
                Toast.makeText(this@MainActivity, getString(R.string.scan_page_missing), Toast.LENGTH_LONG).show()
            }
        }

        override fun doUpdateVisitedHistory(view: WebView, url: String?, isReload: Boolean) {
            syncBackCallback()
        }

        override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
            if (!request.isForMainFrame) return
            progress.visibility = View.GONE
            pullDone()
            errorText.text = when (error.errorCode) {
                WebViewClient.ERROR_HOST_LOOKUP, WebViewClient.ERROR_CONNECT, WebViewClient.ERROR_TIMEOUT -> getString(R.string.page_offline)
                else -> {
                    Log.w(TAG, "page failed: ${error.errorCode} ${error.description}")
                    getString(R.string.page_error)
                }
            }
            errorBox.visibility = View.VISIBLE
        }

        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            if (view !== web) return true
            val url = view.url?.takeIf { GatewayUrl.isGateway(origin, it) } ?: (origin + "/")
            if (camera != null) closeCamera()
            pullDone()
            val params = view.layoutParams
            val holder = view.parent as ViewGroup
            val index = holder.indexOfChild(view)
            holder.removeView(view)
            view.destroy()
            web = WebView(this@MainActivity).also { holder.addView(it, index, params) }
            configureWebView()
            web.loadUrl(url)
            Toast.makeText(this@MainActivity, getString(R.string.page_reloaded), Toast.LENGTH_LONG).show()
            return true
        }
    }

    private inner class Chrome : WebChromeClient() {
        override fun onProgressChanged(view: WebView, newProgress: Int) {
            progress.progress = newProgress
        }

        override fun onPermissionRequest(request: PermissionRequest) {
            val wantsOnlyCamera = request.resources.toList() == listOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE)
            if (!wantsOnlyCamera || !GatewayUrl.isGateway(origin, request.origin.toString())) {
                request.deny()
                return
            }
            if (checkSelfPermission(Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
                request.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE))
            } else {
                pendingCameraPermission = request
                requestPermissions(arrayOf(Manifest.permission.CAMERA), REQ_PERM_WEB_CAMERA)
            }
        }

        override fun onShowFileChooser(
            webView: WebView,
            filePathCallback: ValueCallback<Array<Uri>>,
            fileChooserParams: FileChooserParams,
        ): Boolean {
            if (!GatewayUrl.isGateway(origin, web.url)) return false
            fileCallback?.onReceiveValue(null)
            fileCallback = filePathCallback
            fileMultiple = fileChooserParams.mode == FileChooserParams.MODE_OPEN_MULTIPLE
            val intent = fileChooserParams.createIntent()
            if (fileMultiple) intent.putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
            try {
                startActivityForResult(intent, REQ_FILE)
            } catch (e: ActivityNotFoundException) {
                fileCallback = null
                return false
            }
            return true
        }

        override fun onCreateWindow(view: WebView, isDialog: Boolean, isUserGesture: Boolean, resultMsg: Message): Boolean {
            if (!isUserGesture) return false
            val popup = WebView(this@MainActivity)
            popup.webViewClient = object : WebViewClient() {
                override fun shouldOverrideUrlLoading(v: WebView, request: WebResourceRequest): Boolean {
                    val url = request.url.toString()
                    if (GatewayUrl.isGateway(origin, url)) web.loadUrl(url) else openExternal(request.url)
                    v.post { v.destroy() }
                    return true
                }
            }
            popup.postDelayed({ popup.destroy() }, 10_000)
            (resultMsg.obj as WebView.WebViewTransport).webView = popup
            resultMsg.sendToTarget()
            return true
        }
    }

    private inner class NativeBridge {
        private fun onGatewayPage(action: () -> Unit) {
            val gen = pageGen
            if (!gatewayPage) return
            web.post { if (gen == pageGen && gatewayPage && GatewayUrl.isGateway(origin, web.url)) action() }
        }

        @JavascriptInterface
        fun openCamera() = onGatewayPage { startScan(auto = false) }

        @JavascriptInterface
        fun openCameraAuto() = onGatewayPage { startScan(auto = true) }

        @JavascriptInterface
        fun version(): String = if (gatewayPage) BuildConfig.VERSION_NAME else ""

        @JavascriptInterface
        fun layer(open: Boolean) = onGatewayPage {
            layerOpen = open
            syncBackCallback()
        }

        @JavascriptInterface
        fun backKey(): Boolean = true

        @JavascriptInterface
        fun reload() = onGatewayPage { web.reload() }

        @JavascriptInterface
        fun pullAllowed(allowed: Boolean) {
            if (gatewayPage) pagePull = allowed
        }

        @JavascriptInterface
        fun share(title: String?, archidektUrl: String?, gatewayUrl: String?, deckList: String?) =
            onGatewayPage { DeckShare.open(this@MainActivity, title, archidektUrl, gatewayUrl, deckList) }

        @JavascriptInterface
        fun checkForUpdates() = onGatewayPage { this@MainActivity.checkForUpdates() }

        @JavascriptInterface
        fun startNotifications(key: String?) = onGatewayPage { if (key != null) this@MainActivity.startNotifications(key) }

        @JavascriptInterface
        fun notificationsState(key: String?): String =
            if (gatewayPage && key != null) this@MainActivity.notificationsState(key) else ""

        @JavascriptInterface
        fun openCopiedLink() = onGatewayPage { pasteLink() }

        @JavascriptInterface
        fun changeGateway() = onGatewayPage {
            startActivity(Intent(this@MainActivity, SetupActivity::class.java))
            finish()
        }

        @JavascriptInterface
        fun signInWithBrowser(next: String?, fresh: Boolean) = onGatewayPage { startBrowserSignIn(next, fresh) }

        @JavascriptInterface
        fun signInReturn(): String = if (gatewayPage) BrowserSignIn.returnStatus(authTabBrowser()) else ""

        @JavascriptInterface
        fun scanEvent(json: String) = onGatewayPage { camera?.onScanEvent(json) }
    }

    companion object {
        private const val TAG = "MtgAssistant"
        private const val BLANK = "about:blank"
        private val shortcutWork = Executors.newSingleThreadExecutor()

        private const val BACK_KEY =
            "(function(){try{return !!(window.MtgBackKey&&window.MtgBackKey());}catch(e){return false;}})();"
        private const val OFFLINE_HEADER = "X-MTG-Offline"
        private const val BUSY_HEADER = "X-MTG-Busy"
        private const val REQ_FILE = 2
        private const val REQ_PERM_WEB_CAMERA = 3
        private const val REQ_PERM_NATIVE_CAMERA = 4
        private const val REQ_PERM_NOTIFY = 5
    }
}

private object ServiceWorkerClients {
    private var owner: java.lang.ref.WeakReference<MainActivity>? = null

    fun photo(activity: MainActivity): ServiceWorkerClient {
        val ref = java.lang.ref.WeakReference(activity)
        owner = ref
        return object : ServiceWorkerClient() {
            override fun shouldInterceptRequest(request: WebResourceRequest): WebResourceResponse? =
                ref.get()?.photoResponse(request.url.toString())
        }
    }

    fun release(activity: MainActivity) {
        if (owner?.get() !== activity) return
        owner = null
        ServiceWorkerController.getInstance().setServiceWorkerClient(null)
    }
}
