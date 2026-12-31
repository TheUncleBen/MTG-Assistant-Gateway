package local.mtgassistantgateway.app

import org.json.JSONException
import org.json.JSONObject

object Push {
    const val PATH = "/app/notifications/stream"

    private val KEY = Regex("^mtg-[A-Za-z0-9_-]{22}$")
    private val ID = Regex("^[A-Za-z0-9]{8,24}$")
    private val GROUP = Regex("^(deck|a)-[0-9]{1,12}$")
    private val ALERT = Regex("^a-[0-9]{1,12}$")

    enum class Level { HIGH, DEFAULT, LOW }

    data class Channel(val id: String, val level: Level)

    val KINDS: Map<String, Pair<Level, Pair<String, String>>> = linkedMapOf(
        "waiting" to (Level.HIGH to ("change waiting for you" to "changes waiting for you")),
        "account" to (Level.HIGH to ("new assistant" to "new assistants")),
        "price" to (Level.DEFAULT to ("price alert" to "price alerts")),
        "report" to (Level.DEFAULT to ("report ready" to "reports ready")),
        "archidekt" to (Level.DEFAULT to ("Archidekt alert" to "Archidekt alerts")),
        "applied" to (Level.DEFAULT to ("change applied for you" to "changes applied for you")),
        "gateway" to (Level.DEFAULT to ("gateway alert" to "gateway alerts")),
        "summary" to (Level.LOW to ("summary" to "summaries")),
    )

    const val GENERAL = "messages"

    fun channelFor(kind: String): Channel {
        val k = KINDS[kind] ?: return Channel(GENERAL, Level.DEFAULT)
        return Channel(kind, k.first)
    }

    fun channelName(kind: String): String = when (kind) {
        "waiting" -> "Waiting for you"
        "applied" -> "Applied for you"
        "report" -> "Deck reports"
        "price" -> "Price alerts"
        "archidekt" -> "From Archidekt"
        "account" -> "New assistant"
        "summary" -> "Summaries"
        "gateway" -> "Gateway (admins)"
        else -> "MTG Gateway"
    }

    fun channelHint(kind: String): String = when (kind) {
        "waiting" -> "An assistant left proposals for you to apply or reject."
        "applied" -> "An assistant changed a deck without asking, as your approval mode allows."
        "report" -> "A test or deck report finished."
        "price" -> "A watched card crossed your price alert."
        "archidekt" -> "A comment, a reply, a new follower or news in your Archidekt alerts."
        "account" -> "An assistant connected to your account: each new connection, never a renewal of its access."
        "summary" -> "Your daily or weekly summary."
        "gateway" -> "A newer gateway release, or a nightly backup that failed."
        else -> ""
    }

    fun groupText(kind: String, count: Int): String {
        val words = KINDS[kind]?.second ?: ("alert" to "alerts")
        return "$count ${if (count == 1) words.first else words.second}"
    }

    fun markable(tag: String): Boolean = ALERT.matches(tag)

    fun readBody(tag: String): String = JSONObject().put("tag", tag).toString()

    const val READ_PATH = "/app/notifications/read"

    fun isKey(key: String?): Boolean = key != null && KEY.matches(key)

    sealed class Action {
        object Alive : Action()

        data class Show(
            val id: String,
            val tag: String,
            val title: String,
            val text: String,
            val click: String?,
            val kind: String = "",
        ) : Action()

        data class Remove(val tag: String) : Action()

        object Skip : Action()
    }

    fun parse(line: String): Action {
        val o = try {
            JSONObject(line)
        } catch (e: JSONException) {
            return Action.Skip
        }
        val group = o.optString("sequence_id").takeIf { GROUP.matches(it) }
        return when (o.optString("event")) {
            "open", "keepalive" -> Action.Alive
            "message" -> {
                val id = o.optString("id").takeIf { ID.matches(it) } ?: return Action.Skip
                Action.Show(
                    id = id,
                    tag = group ?: id,
                    title = o.optString("title").take(120).ifBlank { "MTG Gateway" },
                    text = o.optString("message").take(1000),
                    click = o.optString("click").takeIf { it.startsWith("https://") },
                    kind = o.optJSONArray("tags")?.optString(0)?.takeIf { it in KINDS } ?: "",
                )
            }
            "message_delete", "message_clear" -> if (group != null) Action.Remove(group) else Action.Skip
            else -> Action.Skip
        }
    }

    fun since(lastId: String?, lastTime: Long? = null): String? =
        lastId?.takeIf { ID.matches(it) }
            ?: lastTime?.takeIf { it in TIMES }?.let { (it - SINCE_MARGIN_S).toString() }

    const val SINCE_MARGIN_S = 60L

    fun lineTime(line: String): Long? {
        val t = try {
            JSONObject(line).optLong("time", 0L)
        } catch (e: JSONException) {
            return null
        }
        return t.takeIf { it in TIMES }
    }

    private val TIMES = 1_000_000_000L..9_999_999_999L

    fun backoffSeconds(failures: Int, jitter: Double): Long {
        val base = if (failures <= 1) 5L else minOf(MAX_BACKOFF_S, 5L shl minOf(failures - 1, 6))
        return minOf(MAX_BACKOFF_S, base + (base * 0.2 * jitter.coerceIn(0.0, 1.0)).toLong())
    }

    enum class Refusal {
        NONE,
        STOP,
        RETRY,
    }

    fun refusal(status: Int, body: String?): Refusal {
        if (status == 200) return Refusal.NONE
        val error = try {
            JSONObject(body ?: "").optString("error")
        } catch (e: JSONException) {
            ""
        }
        val stop = (status == 401 && error == "unknown_key") || (status == 403 && error == "off") ||
            (status == 404 && error == "not_set_up")
        return if (stop) Refusal.STOP else Refusal.RETRY
    }

    class Seen(stored: String?, private val size: Int = 50) {
        private val ids = ArrayDeque((stored ?: "").split(',').filter { ID.matches(it) }.takeLast(size))

        fun first(id: String): Boolean {
            if (id in ids) return false
            ids.addLast(id)
            while (ids.size > size) ids.removeFirst()
            return true
        }

        fun stored(): String = ids.joinToString(",")
    }

    fun nextAlarm(connected: Boolean, retryAt: Long, lastLineAt: Long): Long =
        if (connected) lastLineAt + READ_TIMEOUT_MS + ALARM_SLACK_MS else retryAt

    fun stale(lastLineAt: Long, now: Long): Boolean = now - lastLineAt > READ_TIMEOUT_MS

    const val MAX_BACKOFF_S = 300L
    const val WORKED_MS = 30_000L
    const val READ_TIMEOUT_MS = 90_000
    const val ALARM_SLACK_MS = 5_000L
    const val TRY_HOLD_MS = 30_000L
}
