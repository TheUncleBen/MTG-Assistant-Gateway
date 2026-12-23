package local.mtgassistantgateway.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class AppUpdateTest {
    private val origin = "https://mtg.example.com"
    private val cert = "ab".repeat(32)
    private val sum = "cd".repeat(32)
    private fun offer(
        name: String? = "0.7.24",
        code: Int? = 7024,
        installed: Int = 7023,
        size: Long = 2_000_000,
        sha256: String? = sum,
        certSum: String? = cert,
    ) = AppUpdate.offer(origin, installed, name, code, size, sha256, certSum)

    @Test fun versionCodeMatchesTheBuild() {
        assertEquals(7012, AppUpdate.versionCode("v0.7.12"))
        assertEquals(7047, AppUpdate.versionCode("0.7.47"))
        for (bad in listOf("v0.7", "0.7.12-rc1", "latest", "v01.2.3", "", null)) assertNull(bad, AppUpdate.versionCode(bad))
        for (bad in listOf("1.2.3", "27.0.0", "3000.1.1", "2026.1.5", "999.0.0")) assertNull(bad, AppUpdate.versionCode(bad))
    }

    @Test fun datedVersionsHaveRisingCodes() {
        assertEquals(26_122_400, AppUpdate.versionCode("2026.12.24"))
        assertEquals(26_122_401, AppUpdate.versionCode("v2026.12.24.1"))
        assertEquals(27_010_500, AppUpdate.versionCode("2027.01.05"))
        assertEquals(2_099_123_199, AppUpdate.versionCode("4099.12.31.99"))
        val order = listOf("0.7.47", "2026.12.24", "2026.12.24.1", "2026.12.24.99", "2026.12.25", "2027.01.05", "2099.12.31.99")
        val codes = order.map { AppUpdate.versionCode(it)!! }
        assertEquals(codes.sorted(), codes)
        assertEquals(codes.size, codes.toSet().size)
        assertTrue(codes.last() <= 2_100_000_000)
        for (bad in listOf("2026.12.24.0", "2026.12.24.100", "2026.13.01", "2026.02.30", "2026.1.5", "1999.12.31", "4100.01.01", "2026.12.24-rc1")) {
            assertNull(bad, AppUpdate.versionCode(bad))
        }
    }

    @Test fun aDatedAppIsOfferedOverTheLastNumberedOne() {
        val o = offer(name = "2027.01.05", code = 27_010_500, installed = 7047)!!
        assertEquals("2027.01.05", o.version)
        assertNull(offer(name = "2026.12.24", code = 26_122_400, installed = 26_122_401))
        assertEquals(26_122_401, offer(name = "2026.12.24.1", code = null, installed = 26_122_400)!!.versionCode)
    }

    @Test fun theGatewayIsAskedNotGitHub() {
        assertEquals("https://mtg.example.com/app/latest.json", AppUpdate.latestUrl(origin))
        assertEquals("https://mtg.example.com/app/latest.json", AppUpdate.latestUrl("$origin/"))
        assertNull(AppUpdate.latestUrl(null))
        assertNull(AppUpdate.latestUrl("http://mtg.example.com"))
    }

    @Test fun aNewerAppIsOfferedFromTheGatewayItself() {
        val o = offer()!!
        assertEquals("0.7.24", o.version)
        assertEquals(7024, o.versionCode)
        assertEquals("https://mtg.example.com/app/mtg-assistant-gateway.apk", o.apk.url)
        assertEquals(2_000_000L, o.apk.size)
        assertEquals(sum, o.sha256)
        assertEquals(cert, o.cert)
        assertEquals("https://mtg.example.com/app", o.page)
        // the version code may be left out; the name alone gives it
        assertEquals(7024, offer(code = null)!!.versionCode)
        // fingerprints in apksigner's colon form are read too
        assertEquals(cert, offer(certSum = cert.uppercase().chunked(2).joinToString(":"))!!.cert)
    }

    @Test fun sameOrOlderIsNotOffered() {
        assertNull(offer(installed = 7024))
        assertNull(offer(installed = 8000))
    }

    @Test fun oddAnswersAreSkipped() {
        assertNull(offer(name = "nightly"))
        assertNull(offer(name = null))
        assertNull(offer(code = 7025)) // the code does not match the name
        assertNull(offer(sha256 = null))
        assertNull(offer(sha256 = "abc"))
        assertNull(offer(certSum = null))
    }

    @Test fun anOddSizeIsRefused() {
        assertNull(offer(size = 0))
        assertNull(offer(size = AppUpdate.MAX_APK_BYTES + 1))
    }

    @Test fun onlyTheSameSignerCounts() {
        assertTrue(AppUpdate.sameSigner(listOf(cert), cert))
        assertTrue(AppUpdate.sameSigner(listOf(cert), cert.uppercase().chunked(2).joinToString(":")))
        assertTrue(AppUpdate.sameSigner(listOf("cd".repeat(32), cert), cert)) // a rotated key's history
        assertFalse(AppUpdate.sameSigner(listOf("cd".repeat(32)), cert))
        assertFalse(AppUpdate.sameSigner(listOf(cert), null))
        assertFalse(AppUpdate.sameSigner(listOf(cert), "abc"))
        assertFalse(AppUpdate.sameSigner(emptyList(), cert))
    }

    @Test fun checksAreTwiceADayAtMost() {
        val now = 1_800_000_000_000L
        assertTrue(AppUpdate.due(0, now))
        assertFalse(AppUpdate.due(now - 1000, now))
        assertTrue(AppUpdate.due(now - AppUpdate.INTERVAL_MS, now))
        assertTrue(AppUpdate.due(now + 60_000, now)) // the clock went back
    }

    @Test fun setPointChecksAreHourlyAtMost() {
        // Cold launch and sign-in: due after an hour, not after twelve; a check minutes ago blocks it.
        val now = 1_800_000_000_000L
        assertTrue(AppUpdate.due(0, now, AppUpdate.MIN_GAP_MS))
        assertFalse(AppUpdate.due(now - 10 * 60_000, now, AppUpdate.MIN_GAP_MS))
        assertTrue(AppUpdate.due(now - AppUpdate.MIN_GAP_MS, now, AppUpdate.MIN_GAP_MS))
        assertFalse(AppUpdate.due(now - AppUpdate.MIN_GAP_MS, now))
        assertTrue(AppUpdate.MIN_GAP_MS >= 3600_000L)
    }

    @Test fun laterKeepsThatVersionQuietForThreeDays() {
        // "Later" on the update bar puts that version off for three days; a newer one is offered at once.
        val now = 1_800_000_000_000L
        val code = 7_046
        assertTrue(AppUpdate.snoozed(code, code, now - 60_000, now))
        assertTrue(AppUpdate.snoozed(code, code, now - AppUpdate.SNOOZE_MS + 1, now))
        assertFalse(AppUpdate.snoozed(code, code, now - AppUpdate.SNOOZE_MS, now))
        assertFalse(AppUpdate.snoozed(code + 1, code, now - 60_000, now))
        assertFalse(AppUpdate.snoozed(code, 0, 0, now)) // never put off
        assertFalse(AppUpdate.snoozed(code, code, now + 60_000, now)) // the clock went back
        assertTrue(AppUpdate.SNOOZE_MS == 3L * 24 * 3600 * 1000)
    }

    /** 0.7.47: the update is saved to Downloads under a name with its version (no in-app installer). */
    @Test fun theSavedUpdateIsNamedByItsVersion() {
        assertEquals("MTG-Gateway-0.7.47.apk", AppUpdate.downloadName("0.7.47"))
        assertEquals("MTG-Gateway-0.7.47.apk", AppUpdate.downloadName("v0.7.47"))
        assertEquals("MTG-Gateway-update.apk", AppUpdate.downloadName("../"))
        assertEquals("application/vnd.android.package-archive", AppUpdate.APK_TYPE)
    }
}
