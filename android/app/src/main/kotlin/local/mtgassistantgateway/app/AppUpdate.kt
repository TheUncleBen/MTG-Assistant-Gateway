package local.mtgassistantgateway.app

object AppUpdate {
    const val LATEST_PATH = "/app/latest.json"
    const val APK_PATH = "/app/mtg-assistant-gateway.apk"
    const val APK_TYPE = "application/vnd.android.package-archive"

    fun downloadName(version: String): String {
        val v = version.trim()
        return "MTG-Gateway-" + (if (versionCode(v) != null) v.removePrefix("v") else "update") + ".apk"
    }
    const val INTERVAL_MS = 12L * 3600 * 1000
    const val MIN_GAP_MS = 3600L * 1000
    const val MAX_API_BYTES = 16 * 1024
    const val MAX_APK_BYTES = 100L * 1024 * 1024

    private val SEMVER = Regex("""^v?0\.(0|[1-9]\d{0,2})\.(0|[1-9]\d{0,2})$""")
    private val DATED = Regex("""^v?(\d{4})\.(\d{2})\.(\d{2})(?:\.([1-9]\d?))?$""")

    fun versionCode(tag: String?): Int? {
        val text = tag?.trim() ?: return null
        DATED.find(text)?.let { m ->
            val (year, month, day) = m.groupValues.subList(1, 4).map(String::toInt)
            if (year !in 2000..4099 || month !in 1..12) return null
            if (day !in 1..java.time.YearMonth.of(year, month).lengthOfMonth()) return null
            return ((year * 10_000 + month * 100 + day) - 20_000_000) * 100 + m.groupValues[4].ifEmpty { "0" }.toInt()
        }
        val m = SEMVER.find(text) ?: return null
        val (minor, patch) = m.destructured.toList().map(String::toInt)
        return minor * 1_000 + patch
    }

    fun latestUrl(origin: String?): String? =
        if (origin != null && origin.startsWith("https://")) origin.trimEnd('/') + LATEST_PATH else null

    data class Asset(val name: String, val url: String, val size: Long)

    data class Offer(val version: String, val versionCode: Int, val apk: Asset, val sha256: String, val cert: String, val page: String)

    fun offer(
        origin: String,
        installedCode: Int,
        versionName: String?,
        versionCodeGiven: Int?,
        size: Long,
        sha256: String?,
        cert: String?,
    ): Offer? {
        val code = versionCode(versionName) ?: return null
        if (versionCodeGiven != null && versionCodeGiven != code) return null
        if (code <= installedCode) return null
        if (size <= 0 || size > MAX_APK_BYTES) return null
        val fileSum = fingerprint(sha256) ?: return null
        val certSum = fingerprint(cert) ?: return null
        val base = origin.trimEnd('/')
        val apk = Asset(APK_PATH.substringAfterLast('/'), base + APK_PATH, size)
        return Offer(versionName!!.trim().removePrefix("v"), code, apk, fileSum, certSum, "$base/app")
    }

    fun fingerprint(value: String?): String? {
        val hex = value?.replace(":", "")?.trim()?.lowercase() ?: return null
        return if (hex.length == 64 && hex.all { it in '0'..'9' || it in 'a'..'f' }) hex else null
    }

    fun sameSigner(installed: Collection<String>, published: String?): Boolean {
        val p = fingerprint(published) ?: return false
        return installed.mapNotNull(::fingerprint).contains(p)
    }

    fun due(lastCheck: Long, now: Long, every: Long = INTERVAL_MS): Boolean =
        lastCheck <= 0 || now < lastCheck || now - lastCheck >= every

    const val SNOOZE_MS = 3L * 24 * 3600 * 1000

    fun snoozed(offerCode: Int, snoozedCode: Int, snoozedAt: Long, now: Long): Boolean =
        snoozedAt > 0 && snoozedCode == offerCode && now >= snoozedAt && now - snoozedAt < SNOOZE_MS
}
