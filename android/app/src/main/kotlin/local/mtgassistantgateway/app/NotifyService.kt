package local.mtgassistantgateway.app

import android.Manifest
import android.app.AlarmManager
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.net.ConnectivityManager
import android.net.Network
import android.net.Uri
import android.os.Build
import android.os.IBinder
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import java.io.BufferedReader
import java.io.IOException
import java.io.InputStreamReader
import java.net.HttpURLConnection
import java.net.URL
import java.net.URLEncoder
import java.util.concurrent.TimeUnit
import kotlin.random.Random

class NotifyService : Service() {
    private lateinit var prefs: Prefs
    @Volatile private var running = false
    @Volatile private var connection: HttpURLConnection? = null
    private var worker: Thread? = null
    private val wake = Object()
    private var networkCallback: ConnectivityManager.NetworkCallback? = null
    @Volatile private var retryAt = 0L
    @Volatile private var lastLineAt = 0L
    private var hold: PowerManager.WakeLock? = null

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        prefs = Prefs(this)
        channels(this)
        hold = getSystemService(PowerManager::class.java)
            ?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mtgassistant:connect")
            ?.apply { setReferenceCounted(false) }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
                startForeground(ONGOING_ID, ongoing(), ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
            } else {
                startForeground(ONGOING_ID, ongoing())
            }
        } catch (e: RuntimeException) {
            Log.w(TAG, "not started: ${e.javaClass.simpleName}")
            stopSelf()
            return START_NOT_STICKY
        }
        val key = prefs.pushKey
        val origin = prefs.gatewayOrigin
        if (!Push.isKey(key) || origin == null) {
            stopForeground(STOP_FOREGROUND_REMOVE)
            stopSelf()
            return START_NOT_STICKY
        }
        if (!running) {
            running = true
            watchNetwork()
            worker = Thread({ loop(origin, key!!) }, "notifications").also { it.start() }
        }
        if (intent?.action == ACTION_TICK) tick()
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        cancelAlarm()
        unwatchNetwork()
        connection?.disconnect()
        releaseHold()
        synchronized(wake) { wake.notifyAll() }
        worker?.interrupt()
        super.onDestroy()
    }

    private fun loop(origin: String, key: String) {
        var failures = 0
        while (running) {
            val started = SystemClock.elapsedRealtime()
            var outcome = try {
                listen(origin, key)
            } catch (e: IOException) {
                Log.i(TAG, "connection ended: ${e.javaClass.simpleName}")
                Push.Refusal.RETRY
            }
            if (outcome == Push.Refusal.NONE && SystemClock.elapsedRealtime() - started < Push.WORKED_MS) {
                outcome = Push.Refusal.RETRY
            }
            if (!running) return
            when (outcome) {
                Push.Refusal.STOP -> {
                    Log.i(TAG, "the gateway refused this phone's key; notifications stop")
                    prefs.pushKey = null
                    stopSelf()
                    return
                }
                Push.Refusal.NONE -> failures = 0
                Push.Refusal.RETRY -> failures++
            }
            val waitS = if (failures == 0) 1L else Push.backoffSeconds(failures, Random.nextDouble())
            retryAt = SystemClock.elapsedRealtime() + TimeUnit.SECONDS.toMillis(waitS)
            schedule()
            releaseHold()
            synchronized(wake) {
                try {
                    while (running) {
                        val left = retryAt - SystemClock.elapsedRealtime()
                        if (left <= 0) break
                        wake.wait(left)
                    }
                } catch (e: InterruptedException) {
                    return
                }
            }
            holdAwake()
        }
    }

    private fun listen(origin: String, key: String): Push.Refusal {
        val since = Push.since(prefs.pushLastId, prefs.pushLastTime)
        val url = GatewayUrl.join(origin, Push.PATH) +
            (if (since != null) "?since=" + URLEncoder.encode(since, "UTF-8") else "")
        val c = URL(url).openConnection() as HttpURLConnection
        connection = c
        try {
            c.connectTimeout = 20_000
            c.readTimeout = Push.READ_TIMEOUT_MS
            c.instanceFollowRedirects = false
            c.useCaches = false
            c.setRequestProperty("Authorization", "Bearer $key")
            c.setRequestProperty("Accept", "application/x-ndjson")
            c.setRequestProperty("User-Agent", "MTGAssistant/" + BuildConfig.VERSION_NAME)
            lastLineAt = SystemClock.elapsedRealtime()
            val status = c.responseCode
            if (status != 200) {
                val body = try {
                    c.errorStream?.use { it.readBytes().take(2048).toByteArray().toString(Charsets.UTF_8) }
                } catch (e: IOException) {
                    null
                }
                return Push.refusal(status, body)
            }
            val seen = Push.Seen(prefs.pushSeen)
            lastLineAt = SystemClock.elapsedRealtime()
            schedule()
            releaseHold()
            BufferedReader(InputStreamReader(c.inputStream, Charsets.UTF_8)).use { r ->
                while (running) {
                    val line = r.readLine() ?: break
                    lastLineAt = SystemClock.elapsedRealtime()
                    handle(Push.parse(line), seen)
                    if (prefs.pushLastId == null) Push.lineTime(line)?.let { prefs.pushLastTime = it }
                }
            }
            return Push.Refusal.NONE
        } finally {
            connection = null
            c.disconnect()
        }
    }

    private fun tick() {
        if (!running) return
        holdAwake()
        val c = connection
        if (c != null && Push.stale(lastLineAt, SystemClock.elapsedRealtime())) {
            Log.i(TAG, "no line from the gateway for too long; connecting again")
            Thread({ c.disconnect() }, "notifications-drop").start()
        } else if (c != null) {
            schedule()
        }
        synchronized(wake) { wake.notifyAll() }
    }

    private fun alarmIntent(): PendingIntent = PendingIntent.getBroadcast(
        this, 0, Intent(this, Tick::class.java), PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
    )

    private fun schedule() {
        if (!running) return
        val at = Push.nextAlarm(connection != null, retryAt, lastLineAt)
        try {
            getSystemService(AlarmManager::class.java)
                ?.setAndAllowWhileIdle(AlarmManager.ELAPSED_REALTIME_WAKEUP, at, alarmIntent())
        } catch (e: RuntimeException) {
            Log.w(TAG, "alarm not set: ${e.javaClass.simpleName}")
        }
    }

    private fun cancelAlarm() {
        try {
            getSystemService(AlarmManager::class.java)?.cancel(alarmIntent())
        } catch (e: RuntimeException) {
            Log.w(TAG, "alarm not cancelled: ${e.javaClass.simpleName}")
        }
    }

    private fun holdAwake() {
        try {
            hold?.acquire(Push.TRY_HOLD_MS)
        } catch (e: RuntimeException) {
            Log.w(TAG, "wake lock not taken: ${e.javaClass.simpleName}")
        }
    }

    private fun releaseHold() {
        try {
            if (hold?.isHeld == true) hold?.release()
        } catch (e: RuntimeException) {
            Log.i(TAG, "wake lock already released")
        }
    }

    private fun handle(action: Push.Action, seen: Push.Seen) {
        val nm = getSystemService(NotificationManager::class.java) ?: return
        when (action) {
            is Push.Action.Show -> {
                prefs.pushLastId = action.id
                if (!seen.first(action.id)) return
                prefs.pushSeen = seen.stored()
                val wl = getSystemService(PowerManager::class.java)
                    ?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mtgassistant:notify")
                wl?.acquire(10_000)
                try {
                    if (canPost(this, action.kind)) {
                        nm.notify(action.tag, MESSAGE_ID, message(action))
                        summarize(this, action.kind)
                    }
                } finally {
                    if (wl?.isHeld == true) wl.release()
                }
            }
            is Push.Action.Remove -> {
                val kind = nm.activeNotifications.firstOrNull { it.tag == action.tag && it.id == MESSAGE_ID }
                    ?.notification?.group?.removePrefix(GROUP_PREFIX)
                nm.cancel(action.tag, MESSAGE_ID)
                if (kind != null) summarize(this, kind)
            }
            Push.Action.Alive, Push.Action.Skip -> Unit
        }
    }

    private fun message(m: Push.Action.Show): Notification {
        val open = Intent(this, MainActivity::class.java).apply {
            action = Intent.ACTION_VIEW
            data = Uri.parse(m.click ?: (prefs.gatewayOrigin + "/"))
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val tap = PendingIntent.getActivity(
            this, m.tag.hashCode(), open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val channel = Push.channelFor(m.kind)
        val b = Notification.Builder(this, channel.id)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(m.title)
            .setContentText(m.text)
            .setStyle(Notification.BigTextStyle().bigText(m.text))
            .setContentIntent(tap)
            .setAutoCancel(true)
            .setOnlyAlertOnce(true)
            .setCategory(if (m.kind == "waiting" || m.kind == "account") Notification.CATEGORY_REMINDER else Notification.CATEGORY_STATUS)
            .setGroup(GROUP_PREFIX + m.kind.ifEmpty { Push.GENERAL })
            .setSubText(Push.channelName(m.kind))
        if (Push.markable(m.tag)) {
            val read = Intent(this, MarkRead::class.java).putExtra(EXTRA_TAG, m.tag)
            val pi = PendingIntent.getBroadcast(
                this, ("read:" + m.tag).hashCode(), read, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            b.addAction(Notification.Action.Builder(null, getString(R.string.notify_mark_read), pi).build())
        }
        return b.build()
    }

    private fun ongoing(): Notification {
        val open = Intent(this, MainActivity::class.java).apply {
            action = Intent.ACTION_VIEW
            data = Uri.parse(prefs.gatewayOrigin + "/account/details#notifications")
            flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
        }
        val tap = PendingIntent.getActivity(this, 0, open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        return Notification.Builder(this, CHANNEL_CONNECTION)
            .setSmallIcon(R.drawable.ic_launcher_monochrome)
            .setContentTitle(getString(R.string.notify_connected))
            .setContentText(getString(R.string.notify_connected_text))
            .setContentIntent(tap)
            .setOngoing(true)
            .setShowWhen(false)
            .setCategory(Notification.CATEGORY_SERVICE)
            .build()
    }

    private fun watchNetwork() {
        val cm = getSystemService(ConnectivityManager::class.java) ?: return
        val cb = object : ConnectivityManager.NetworkCallback() {
            override fun onAvailable(network: Network) {
                if (connection == null) {
                    holdAwake()
                    retryAt = 0L
                }
                synchronized(wake) { wake.notifyAll() }
            }
        }
        try {
            cm.registerDefaultNetworkCallback(cb)
            networkCallback = cb
        } catch (e: RuntimeException) {
            Log.w(TAG, "network callback not registered", e)
        }
    }

    private fun unwatchNetwork() {
        val cb = networkCallback ?: return
        networkCallback = null
        try {
            getSystemService(ConnectivityManager::class.java)?.unregisterNetworkCallback(cb)
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "network callback already gone", e)
        }
    }

    class Restart : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
            start(context)
        }
    }

    class Tick : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            context.getSystemService(PowerManager::class.java)
                ?.newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "mtgassistant:tick")
                ?.acquire(10_000)
            if (!Push.isKey(Prefs(context).pushKey)) return
            try {
                context.startService(Intent(context, NotifyService::class.java).setAction(ACTION_TICK))
            } catch (e: RuntimeException) {
                Log.w(TAG, "tick not delivered: ${e.javaClass.simpleName}")
            }
        }
    }

    class MarkRead : BroadcastReceiver() {
        override fun onReceive(context: Context, intent: Intent) {
            val tag = intent.getStringExtra(EXTRA_TAG) ?: return
            if (!Push.markable(tag)) return
            val nm = context.getSystemService(NotificationManager::class.java)
            val kind = nm?.activeNotifications?.firstOrNull { it.tag == tag && it.id == MESSAGE_ID }
                ?.notification?.group?.removePrefix(GROUP_PREFIX)
            nm?.cancel(tag, MESSAGE_ID)
            if (kind != null) summarize(context, kind)
            val prefs = Prefs(context)
            val key = prefs.pushKey
            val origin = prefs.gatewayOrigin
            if (!Push.isKey(key) || origin == null) return
            val done = goAsync()
            Thread {
                try {
                    val c = URL(GatewayUrl.join(origin, Push.READ_PATH)).openConnection() as HttpURLConnection
                    try {
                        c.connectTimeout = 15_000
                        c.readTimeout = 15_000
                        c.instanceFollowRedirects = false
                        c.useCaches = false
                        c.requestMethod = "POST"
                        c.doOutput = true
                        c.setRequestProperty("Authorization", "Bearer $key")
                        c.setRequestProperty("Content-Type", "application/json")
                        c.setRequestProperty("User-Agent", "MTGAssistant/" + BuildConfig.VERSION_NAME)
                        c.outputStream.use { it.write(Push.readBody(tag).toByteArray(Charsets.UTF_8)) }
                        c.responseCode
                    } finally {
                        c.disconnect()
                    }
                } catch (e: IOException) {
                    Log.i(TAG, "mark read not sent: ${e.javaClass.simpleName}")
                } finally {
                    done.finish()
                }
            }.start()
        }
    }

    companion object {
        private const val TAG = "MtgNotify"
        private const val ACTION_TICK = "local.mtgassistantgateway.app.NOTIFY_TICK"
        private const val ONGOING_ID = 1
        private const val MESSAGE_ID = 2
        const val CHANNEL_MESSAGES = "messages"
        const val CHANNEL_CONNECTION = "connection"

        private const val SUMMARY_ID = 3
        private const val GROUP_PREFIX = "mtg-"
        private const val EXTRA_TAG = "tag"

        fun channels(context: Context) {
            val nm = context.getSystemService(NotificationManager::class.java) ?: return
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_MESSAGES, context.getString(R.string.notify_channel_messages), NotificationManager.IMPORTANCE_DEFAULT),
            )
            for (kind in Push.KINDS.keys) {
                val c = Push.channelFor(kind)
                val importance = when (c.level) {
                    Push.Level.HIGH -> NotificationManager.IMPORTANCE_HIGH
                    Push.Level.DEFAULT -> NotificationManager.IMPORTANCE_DEFAULT
                    Push.Level.LOW -> NotificationManager.IMPORTANCE_LOW
                }
                nm.createNotificationChannel(
                    NotificationChannel(c.id, Push.channelName(kind), importance).apply {
                        description = Push.channelHint(kind)
                    },
                )
            }
            nm.createNotificationChannel(
                NotificationChannel(CHANNEL_CONNECTION, context.getString(R.string.notify_channel_connection), NotificationManager.IMPORTANCE_MIN).apply {
                    description = context.getString(R.string.notify_channel_connection_text)
                    setShowBadge(false)
                },
            )
        }

        fun canPost(context: Context, kind: String = ""): Boolean {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU &&
                context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
            ) return false
            val nm = context.getSystemService(NotificationManager::class.java) ?: return false
            if (!nm.areNotificationsEnabled()) return false
            return nm.getNotificationChannel(Push.channelFor(kind).id)?.importance != NotificationManager.IMPORTANCE_NONE
        }

        fun summarize(context: Context, kind: String) {
            val nm = context.getSystemService(NotificationManager::class.java) ?: return
            val group = GROUP_PREFIX + kind.ifEmpty { Push.GENERAL }
            val tag = "group:$group"
            val n = nm.activeNotifications.count { it.id == MESSAGE_ID && it.notification.group == group }
            if (n < 2) {
                nm.cancel(tag, SUMMARY_ID)
                return
            }
            val open = Intent(context, MainActivity::class.java).apply {
                action = Intent.ACTION_VIEW
                data = Uri.parse((Prefs(context).gatewayOrigin ?: "") + "/notifications" + if (kind.isEmpty()) "" else "?type=$kind")
                flags = Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP
            }
            val tap = PendingIntent.getActivity(
                context, tag.hashCode(), open, PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            val summary = Notification.Builder(context, Push.channelFor(kind).id)
                .setSmallIcon(R.drawable.ic_launcher_monochrome)
                .setContentTitle(Push.groupText(kind, n))
                .setSubText(Push.channelName(kind))
                .setGroup(group)
                .setGroupSummary(true)
                .setOnlyAlertOnce(true)
                .setAutoCancel(true)
                .setContentIntent(tap)
                .build()
            nm.notify(tag, SUMMARY_ID, summary)
        }

        fun start(context: Context) {
            val prefs = Prefs(context)
            if (!Push.isKey(prefs.pushKey) || prefs.gatewayOrigin == null) return
            try {
                context.startForegroundService(Intent(context, NotifyService::class.java))
            } catch (e: RuntimeException) {
                Log.w(TAG, "not started: ${e.javaClass.simpleName}")
            }
        }

        fun stop(context: Context) {
            Prefs(context).pushKey = null
            context.stopService(Intent(context, NotifyService::class.java))
        }

    }
}
