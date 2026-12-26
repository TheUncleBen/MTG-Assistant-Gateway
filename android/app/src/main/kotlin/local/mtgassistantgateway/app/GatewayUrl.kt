package local.mtgassistantgateway.app

import java.net.URI
import java.net.URISyntaxException

object GatewayUrl {
    enum class Problem { EMPTY, INVALID, NOT_HTTPS, USER_INFO }

    sealed class Result {
        data class Ok(val origin: String) : Result()
        data class Bad(val reason: Problem) : Result()
    }

    fun normalize(typed: String): Result {
        var s = typed.trim()
        if (s.isEmpty()) return Result.Bad(Problem.EMPTY)
        if (!s.contains("://")) s = "https://$s"
        val uri = try {
            URI(s)
        } catch (e: URISyntaxException) {
            return Result.Bad(Problem.INVALID)
        }
        val scheme = uri.scheme?.lowercase() ?: return Result.Bad(Problem.INVALID)
        if (scheme != "https") return Result.Bad(Problem.NOT_HTTPS)
        if (uri.rawUserInfo != null) return Result.Bad(Problem.USER_INFO)
        val host = uri.host ?: return Result.Bad(Problem.INVALID)
        if (host.isEmpty() || !host.all { it.isLetterOrDigit() || it == '.' || it == '-' || it == '[' || it == ']' || it == ':' }) {
            return Result.Bad(Problem.INVALID)
        }
        val port = if (uri.port == -1 || uri.port == 443) "" else ":${uri.port}"
        return Result.Ok("https://${host.lowercase()}$port")
    }

    fun originOf(url: String): String? {
        val uri = try {
            URI(url)
        } catch (e: URISyntaxException) {
            return null
        }
        val scheme = uri.scheme?.lowercase() ?: return null
        val host = uri.host?.lowercase() ?: return null
        val default = when (scheme) {
            "https" -> 443
            "http" -> 80
            else -> -1
        }
        val port = if (uri.port == -1 || uri.port == default) "" else ":${uri.port}"
        return "$scheme://$host$port"
    }

    fun isGateway(origin: String, url: String?): Boolean =
        url != null && originOf(url) == origin

    fun pathStartsWith(url: String?, path: String): Boolean {
        if (url == null) return false
        val p = try {
            URI(url).path ?: return false
        } catch (e: URISyntaxException) {
            return false
        }
        return p == path || p.startsWith("$path/")
    }

    fun join(origin: String, path: String): String = origin.trimEnd('/') + (if (path.startsWith("/")) path else "/$path")

    val SHORTCUTS: List<Pair<String, String>> = listOf(
        "decks" to "/decks",
        "scan" to "/scan",
        "proposals" to "/proposals",
        "reports" to "/reports",
        "watchlist" to "/watchlist",
    )

    val DYNAMIC_SHORTCUTS: Set<String> = setOf("watchlist")

    fun dynamicShortcutId(page: String): String = "page_$page"

    fun watchlistShortcutWanted(probeResult: String?): Boolean? = when (probeResult) {
        "\"on\"" -> true
        "\"off\"" -> false
        else -> null
    }

    const val WATCHLIST_PROBE =
        "(function(){var b=document.body;if(!b||!document.querySelector('.tabbar'))return '';" +
            "return b.hasAttribute('data-watchlist')?'on':'off';})()"

    const val SHORTCUT_ACTION = "local.mtgassistantgateway.app.OPEN_PAGE"
    const val SHORTCUT_PAGE = "page"

    fun shortcutPath(page: String?): String? = SHORTCUTS.firstOrNull { it.first == page }?.second

    fun isSignInStart(origin: String, url: String?): Boolean =
        isGateway(origin, url) && pathStartsWith(url, "/login")

    fun isConsentPage(origin: String, url: String?): Boolean =
        isGateway(origin, url) && pathStartsWith(url, "/authorize/confirm")

    const val APP_CONFIG_PATH = "/.well-known/mtg-gateway"

    fun parseProvider(json: String): String? {
        val m = Regex("\"idp_origin\"\\s*:\\s*\"([^\"\\\\]{1,300})\"").find(json) ?: return null
        val value = m.groupValues[1]
        val o = originOf(value) ?: return null
        return if (o.startsWith("https://") && o == value.lowercase()) o else null
    }

    fun isSignInPage(origin: String, url: String?): Boolean =
        isGateway(origin, url) &&
            (pathStartsWith(url, "/login") || pathStartsWith(url, "/authorize") || pathStartsWith(url, "/auth"))
}

enum class Nav { STAY, BROWSER, DROP }

class NavPolicy(private val origin: String, pinned: String? = null) {
    var pinnedProvider: String? = pinned
        private set
    private var learnedProvider: String? = null
    val knownProvider: String?
        get() = pinnedProvider ?: learnedProvider
    var signInOrigin: String? = null
        private set
    var signingIn = false
        private set
    private var afterSignInStart = false
    private var afterConsent = false
    private var lastHandOff = Long.MIN_VALUE / 2
    private var lastUnasked = Long.MIN_VALUE / 2
    private var refusedSinceHome = false

    fun pin(provider: String) {
        pinnedProvider = provider
    }

    fun decide(url: String, mainFrame: Boolean, redirect: Boolean, gesture: Boolean): Nav {
        val scheme = try {
            URI(url).scheme?.lowercase()
        } catch (e: URISyntaxException) {
            null
        } ?: return Nav.DROP
        if (scheme != "https" && scheme != "http") return if (mainFrame && gesture) Nav.BROWSER else Nav.DROP
        if (!mainFrame) return Nav.STAY
        val target = GatewayUrl.originOf(url) ?: return Nav.DROP
        if (target == origin) {
            noteGatewayPage(url)
            return Nav.STAY
        }
        return if (admit(target, scheme, redirect)) Nav.STAY else Nav.BROWSER
    }

    private fun admit(target: String, scheme: String, redirect: Boolean): Boolean {
        val fromLogin = afterSignInStart
        val fromConsent = afterConsent
        afterSignInStart = false
        afterConsent = false
        if (redirect && (fromLogin || fromConsent) && scheme == "https") {
            if (pinnedProvider == null && fromLogin) learnedProvider = target
            if (target == knownProvider) {
                signInOrigin = target
                signingIn = true
                return true
            }
            return false
        }
        return signingIn && target == signInOrigin
    }

    fun pageStarted(url: String): Boolean {
        val scheme = try {
            URI(url).scheme?.lowercase()
        } catch (e: URISyntaxException) {
            null
        }
        if (scheme == "https" || scheme == "http") {
            val target = GatewayUrl.originOf(url)
            if (target != origin) {
                if (target != null && admit(target, scheme, redirect = true)) return true
                if (target != null && target == knownProvider) {
                    signInOrigin = target
                    signingIn = true
                    return true
                }
                afterSignInStart = false
                afterConsent = false
                refusedSinceHome = true
                return false
            }
        }
        noteGatewayPage(url)
        return true
    }

    fun handOff(nowMs: Long): Boolean {
        if (nowMs - lastHandOff < LOOP_GUARD_MS) return false
        lastHandOff = nowMs
        return true
    }

    fun openUnasked(nowMs: Long): Boolean {
        if (nowMs - lastUnasked < UNASKED_GUARD_MS) return false
        lastUnasked = nowMs
        return true
    }

    private fun noteGatewayPage(url: String) {
        afterSignInStart = GatewayUrl.isSignInStart(origin, url)
        afterConsent = GatewayUrl.isConsentPage(origin, url)
        if (afterSignInStart) signingIn = true
    }

    fun pageFinished(url: String): Boolean {
        if (GatewayUrl.isGateway(origin, url) && !GatewayUrl.isSignInPage(origin, url)) {
            val clear = signingIn || refusedSinceHome
            signingIn = false
            signInOrigin = null
            afterSignInStart = false
            afterConsent = false
            refusedSinceHome = false
            return clear
        }
        return false
    }

    companion object {
        const val LOOP_GUARD_MS = 10_000L
        const val UNASKED_GUARD_MS = 3_000L
    }
}
