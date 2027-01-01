package local.mtgassistantgateway.app

import java.net.URI
import java.net.URISyntaxException

object PullRefresh {
    const val HEADER = "X-MTG-Pull"
    val HEADERS: Map<String, String> = mapOf(HEADER to "1")

    private val NEVER = setOf("/login", "/logout", "/signed-out", "/data-deleted")
    private val NEVER_UNDER = listOf("/scan/", "/login/", "/auth/")
    private val GOLDFISH = Regex("^/decks/\\d+/goldfish$")

    fun offered(origin: String, url: String?): Boolean {
        if (!GatewayUrl.isGateway(origin, url)) return false
        val path = pathOf(url!!) ?: return false
        if (path == "/scan" || path in NEVER || GOLDFISH.matches(path)) return false
        return NEVER_UNDER.none { path.startsWith(it) }
    }

    fun target(url: String): String = url.substringBefore('#')

    private fun pathOf(url: String): String? {
        val p = try {
            URI(url).path ?: return null
        } catch (e: URISyntaxException) {
            return null
        }
        return if (p.length > 1) p.trimEnd('/') else "/"
    }
}
