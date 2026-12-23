package local.mtgassistantgateway.app

import java.net.URI
import java.net.URISyntaxException

object SharedLink {
    sealed class Target {
        data class Open(val url: String) : Target()
        data class Other(val first: String) : Target()
        object File : Target()
        object None : Target()
    }

    private val URL = Regex("https://[^\\s<>\"'()\\[\\]{}`|\\\\^]+", RegexOption.IGNORE_CASE)
    private const val TRAILING = ".,;:!?*_~"

    fun urlsIn(text: String?): List<String> {
        if (text.isNullOrEmpty() || text.length > 100_000) return emptyList()
        return URL.findAll(text).mapNotNull { m ->
            val url = m.value.trimEnd { it in TRAILING }
            val origin = GatewayUrl.originOf(url)
            if (origin != null && origin.startsWith("https://")) url else null
        }.toList()
    }

    fun archidektDeckId(url: String): String? {
        val uri = try {
            URI(url)
        } catch (e: URISyntaxException) {
            return null
        }
        if (uri.scheme?.lowercase() != "https" || uri.rawUserInfo != null) return null
        if (uri.port != -1 && uri.port != 443) return null
        val host = uri.host?.lowercase() ?: return null
        if (host != "archidekt.com" && host != "www.archidekt.com") return null
        val parts = (uri.path ?: return null).split('/').filter { it.isNotEmpty() }
        if (parts.size < 2 || parts[0] != "decks") return null
        val id = parts[1]
        return if (id.length in 1..12 && id.all { it in '0'..'9' }) id else null
    }

    fun hostOf(url: String): String? = try {
        URI(url).host?.lowercase()?.takeIf { it.isNotEmpty() }
    } catch (e: URISyntaxException) {
        null
    }

    fun isDiscord(url: String): Boolean {
        val host = hostOf(url) ?: return false
        return listOf("discord.com", "discordapp.com", "discord.gg").any { host == it || host.endsWith(".$it") }
    }

    fun resolve(origin: String, texts: List<String?>, file: Boolean = false): Target {
        val urls = texts.flatMap { urlsIn(it) }.distinct()
        if (urls.isEmpty()) return if (file) Target.File else Target.None
        urls.firstOrNull { GatewayUrl.isGateway(origin, it) }?.let { return Target.Open(it) }
        for (u in urls) {
            val id = archidektDeckId(u) ?: continue
            return Target.Open(GatewayUrl.join(origin, "/decks/$id"))
        }
        return Target.Other(urls.first())
    }
}
