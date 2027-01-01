package local.mtgassistantgateway.app

import java.net.URI
import java.net.URISyntaxException
import java.net.URLEncoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

object BrowserSignIn {
    const val SCHEME = "mtgassistant-signin"
    const val HOST = "signin"
    const val FINISH_PATH = "/login/app"
    const val RETURN_PATH = "/login/app-return"
    const val SCHEME_RETURN = "scheme"
    const val CHROME = "com.android.chrome"
    const val MAX_AGE_MS = 10 * 60 * 1000L
    private val CODE = Regex("[A-Za-z0-9_-]{43}")
    private val VERIFIER = Regex("[A-Za-z0-9_-]{43,128}")

    private fun b64url(bytes: ByteArray): String = Base64.getUrlEncoder().withoutPadding().encodeToString(bytes)

    fun newVerifier(random: SecureRandom = SecureRandom()): String = b64url(ByteArray(32).also(random::nextBytes))

    fun challengeOf(verifier: String): String =
        b64url(MessageDigest.getInstance("SHA-256").digest(verifier.toByteArray(Charsets.US_ASCII)))

    fun safeNext(next: String?): String =
        if (next != null && next.startsWith("/") && !next.startsWith("//") && '\\' !in next && next.length <= 200) next else "/"

    const val INTENT_RETURN = "intent"

    fun startUrl(
        origin: String,
        next: String?,
        challenge: String,
        fresh: Boolean,
        schemeReturn: Boolean = false,
        customTab: Boolean = false,
    ): String =
        origin + "/login?next=" + URLEncoder.encode(safeNext(next), "UTF-8") +
            "&app_challenge=" + challenge + (if (fresh) "&fresh=1" else "") +
            (if (schemeReturn) "&app_return=$SCHEME_RETURN" else if (customTab) "&app_return=$INTENT_RETURN" else "")

    fun returnStatus(authTabBrowser: String?): String = if (authTabBrowser != null) "auto" else "tap"

    fun pickAuthTabBrowser(
        default: String?,
        installed: List<String>,
        isSystemApp: (String) -> Boolean,
        hasAuthTab: (String) -> Boolean,
    ): String? {
        if (default != null && hasAuthTab(default)) return default
        return if (CHROME != default && CHROME in installed && isSystemApp(CHROME) && hasAuthTab(CHROME)) CHROME else null
    }

    fun customTabBrowser(default: String?, browsers: List<String>, self: String, isSystemApp: (String) -> Boolean): String? {
        val others = browsers.filter { it != self }.distinct()
        if (default != null && default in others) return default
        return others.filter(isSystemApp).singleOrNull()
    }

    fun authTabHost(origin: String): String? {
        val uri = try { URI(origin) } catch (e: URISyntaxException) { return null }
        val host = uri.host ?: return null
        return if (uri.scheme == "https" && uri.port == -1 && (uri.rawPath ?: "").isEmpty() && uri.rawQuery == null &&
            uri.rawUserInfo == null) host else null
    }

    fun codeOfReturn(origin: String, returned: String?): String? {
        val host = authTabHost(origin) ?: return null
        val uri = try { URI(returned ?: return null) } catch (e: URISyntaxException) { return null }
        if (uri.scheme != "https" || uri.host != host || uri.port != -1 || uri.rawUserInfo != null || uri.rawPath != RETURN_PATH) {
            return null
        }
        val params = (uri.rawQuery ?: "").split('&').filter { it.isNotEmpty() }
        if (params.size != 1 || !params[0].startsWith("code=")) return null
        val code = params[0].removePrefix("code=")
        return if (CODE.matches(code)) code else null
    }

    const val SCHEME_REFUSED = "$SCHEME://$HOST?error=sign_in_not_fresh"

    fun isSchemeRefusal(returned: String?): Boolean = returned == SCHEME_REFUSED

    fun codeOfSchemeReturn(returned: String?): String? {
        val uri = try { URI(returned ?: return null) } catch (e: URISyntaxException) { return null }
        if (uri.scheme != SCHEME || uri.rawAuthority != HOST || !(uri.rawPath ?: "").isEmpty() || uri.rawFragment != null) {
            return null
        }
        val params = (uri.rawQuery ?: "").split('&').filter { it.isNotEmpty() }
        if (params.size != 1 || !params[0].startsWith("code=")) return null
        val code = params[0].removePrefix("code=")
        return if (CODE.matches(code)) code else null
    }

    fun codeOf(scheme: String?, host: String?, code: String?): String? =
        if (scheme == SCHEME && host == HOST && code != null && CODE.matches(code)) code else null

    fun finishBody(code: String, verifier: String): ByteArray {
        require(CODE.matches(code) && VERIFIER.matches(verifier))
        return "code=$code&verifier=$verifier".toByteArray(Charsets.US_ASCII)
    }
}
