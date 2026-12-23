package local.mtgassistantgateway.app

import android.content.Context
import android.content.SharedPreferences

class Prefs(context: Context) {
    private val p: SharedPreferences = context.getSharedPreferences("mtgassistant", Context.MODE_PRIVATE)

    var gatewayOrigin: String?
        get() = p.getString(KEY_ORIGIN, null)
        set(value) {
            p.edit().apply { if (value == null) remove(KEY_ORIGIN) else putString(KEY_ORIGIN, value) }.apply()
        }

    fun providerFor(gateway: String): String? =
        if (p.getString(KEY_PROVIDER_FOR, null) == gateway) p.getString(KEY_PROVIDER, null) else null

    fun setProvider(gateway: String, provider: String) {
        p.edit().putString(KEY_PROVIDER_FOR, gateway).putString(KEY_PROVIDER, provider).apply()
    }

    fun setPendingSignIn(gateway: String, verifier: String, now: Long) {
        p.edit().putString(KEY_SIGNIN_FOR, gateway).putString(KEY_SIGNIN_VERIFIER, verifier).putLong(KEY_SIGNIN_AT, now).apply()
    }

    fun takePendingSignIn(gateway: String, now: Long): String? {
        val forGateway = p.getString(KEY_SIGNIN_FOR, null)
        val verifier = p.getString(KEY_SIGNIN_VERIFIER, null)
        val at = p.getLong(KEY_SIGNIN_AT, 0L)
        p.edit().remove(KEY_SIGNIN_FOR).remove(KEY_SIGNIN_VERIFIER).remove(KEY_SIGNIN_AT).apply()
        return if (forGateway == gateway && verifier != null && now >= at && now - at <= BrowserSignIn.MAX_AGE_MS) verifier else null
    }

    var lastUpdateCheck: Long
        get() = p.getLong(KEY_UPDATE_CHECK, 0L)
        set(value) {
            p.edit().putLong(KEY_UPDATE_CHECK, value).apply()
        }

    var snoozedUpdateCode: Int
        get() = p.getInt(KEY_UPDATE_SNOOZED, 0)
        set(value) {
            p.edit().putInt(KEY_UPDATE_SNOOZED, value).apply()
        }

    var snoozedUpdateAt: Long
        get() = p.getLong(KEY_UPDATE_SNOOZED_AT, 0L)
        set(value) {
            p.edit().putLong(KEY_UPDATE_SNOOZED_AT, value).apply()
        }

    var pushKey: String?
        get() = p.getString(KEY_PUSH, null)
        set(value) {
            p.edit().apply {
                if (value == null) remove(KEY_PUSH).remove(KEY_PUSH_LAST).remove(KEY_PUSH_TIME).remove(KEY_PUSH_SEEN) else putString(KEY_PUSH, value)
            }.apply()
        }

    var pushLastId: String?
        get() = p.getString(KEY_PUSH_LAST, null)
        set(value) {
            p.edit().putString(KEY_PUSH_LAST, value).apply()
        }

    var pushLastTime: Long?
        get() = p.getLong(KEY_PUSH_TIME, 0L).takeIf { it > 0L }
        set(value) {
            p.edit().apply { if (value == null) remove(KEY_PUSH_TIME) else putLong(KEY_PUSH_TIME, value) }.apply()
        }

    var pushSeen: String?
        get() = p.getString(KEY_PUSH_SEEN, null)
        set(value) {
            p.edit().putString(KEY_PUSH_SEEN, value).apply()
        }

    var batteryAsked: Boolean
        get() = p.getBoolean(KEY_BATTERY_ASKED, false)
        set(value) {
            p.edit().putBoolean(KEY_BATTERY_ASKED, value).apply()
        }

    var notifyAsked: Boolean
        get() = p.getBoolean(KEY_NOTIFY_ASKED, false)
        set(value) {
            p.edit().putBoolean(KEY_NOTIFY_ASKED, value).apply()
        }

    companion object {
        private const val KEY_ORIGIN = "gateway_origin"
        private const val KEY_PROVIDER = "idp_origin"
        private const val KEY_PROVIDER_FOR = "idp_origin_gateway"
        private const val KEY_SIGNIN_FOR = "signin_gateway"
        private const val KEY_SIGNIN_VERIFIER = "signin_verifier"
        private const val KEY_SIGNIN_AT = "signin_started_at"
        private const val KEY_UPDATE_CHECK = "update_checked_at"
        private const val KEY_UPDATE_SNOOZED = "update_snoozed_code"
        private const val KEY_UPDATE_SNOOZED_AT = "update_snoozed_at"
        private const val KEY_PUSH = "push_key"
        private const val KEY_PUSH_LAST = "push_last_id"
        private const val KEY_PUSH_TIME = "push_last_time"
        private const val KEY_PUSH_SEEN = "push_seen"
        private const val KEY_BATTERY_ASKED = "battery_asked"
        private const val KEY_NOTIFY_ASKED = "notify_asked"
    }
}
