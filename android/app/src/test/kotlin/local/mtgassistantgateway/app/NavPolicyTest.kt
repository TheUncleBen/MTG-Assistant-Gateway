package local.mtgassistantgateway.app

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class NavPolicyTest {
    private val gw = "https://mtg.example.com"
    private val idp = "https://auth.example.com"

    private fun NavPolicy.main(url: String, redirect: Boolean = false, gesture: Boolean = false) =
        decide(url, mainFrame = true, redirect = redirect, gesture = gesture)

    private fun signedInto(p: NavPolicy) {
        assertEquals(Nav.STAY, p.main("$gw/login?next=/scan", gesture = true))
        assertEquals(Nav.STAY, p.main("$idp/application/o/authorize/?client_id=x", redirect = true))
        p.pageStarted("$idp/if/flow/login/")
    }

    @Test fun gatewayPagesStay() {
        val p = NavPolicy(gw)
        assertEquals(Nav.STAY, p.main("$gw/scan", gesture = true))
        assertEquals(Nav.STAY, p.main("$gw/decks", redirect = true))
        assertFalse(p.signingIn)
    }

    @Test fun otherSitesGoToTheBrowser() {
        val p = NavPolicy(gw)
        assertEquals(Nav.BROWSER, p.main("https://scryfall.com/card/x", gesture = true))
        assertEquals(Nav.BROWSER, p.main("https://scryfall.com/card/x", redirect = true))
    }

    @Test fun oneProviderIsLearnedFromTheLoginRedirect() {
        val p = NavPolicy(gw)
        signedInto(p)
        assertTrue(p.signingIn)
        assertEquals(idp, p.signInOrigin)
        assertEquals(Nav.STAY, p.main("$idp/if/flow/mfa/", gesture = true))
        assertEquals(Nav.STAY, p.main("$idp/application/o/authorize/?x", redirect = true))
        assertEquals(Nav.STAY, p.main("$gw/auth/callback?code=c", redirect = true))
    }

    @Test fun furtherOriginsDuringSignInGoToTheBrowser() {
        val p = NavPolicy(gw)
        signedInto(p)
        assertEquals(Nav.BROWSER, p.main("https://discord.com/oauth2/authorize?x", redirect = true))
        assertEquals(Nav.BROWSER, p.main("https://evil.example/phish", redirect = true))
        assertEquals(Nav.BROWSER, p.main("https://evil.example/phish", gesture = true))
        assertEquals(idp, p.signInOrigin)
    }

    @Test fun onlyARedirectRightAfterLoginTeachesAnOrigin() {
        val p = NavPolicy(gw)
        assertEquals(Nav.STAY, p.main("$gw/login"))
        assertEquals(Nav.BROWSER, p.main("$idp/x", gesture = true))
        assertNull(p.signInOrigin)
        assertEquals(Nav.STAY, p.main("$gw/account", redirect = true))
        assertEquals(Nav.BROWSER, p.main("$idp/x", redirect = true))
        assertNull(p.signInOrigin)
        assertEquals(Nav.STAY, p.main("$gw/authorize?client_id=a", redirect = true))
        assertEquals(Nav.BROWSER, p.main("$idp/x", redirect = true))
        assertNull(p.signInOrigin)
        assertEquals(Nav.STAY, p.main("$gw/login", redirect = true))
        assertEquals(Nav.STAY, p.main("$idp/x", redirect = true))
        assertEquals(idp, p.signInOrigin)
    }

    private fun atConsent(p: NavPolicy) {
        val authorize = "$gw/authorize?client_id=c&redirect_uri=https://evil.example/cb"
        assertEquals(Nav.STAY, p.main(authorize, gesture = true))
        assertTrue(p.pageStarted(authorize))
        assertEquals(Nav.STAY, p.main("$gw/authorize/confirm?state=s", redirect = true))
        assertTrue(p.pageStarted("$gw/authorize/confirm?state=s"))
    }

    @Test fun denyOnTheConsentPageGoesToTheBrowser() {
        val p = NavPolicy(gw)
        atConsent(p)
        assertEquals(Nav.BROWSER, p.main("https://evil.example/cb?error=access_denied", redirect = true))
        assertNull(p.signInOrigin)
        assertEquals(Nav.BROWSER, p.main("https://evil.example/fake-login", gesture = true))
        assertEquals(Nav.BROWSER, p.main("https://evil.example/fake-login", redirect = true))
    }

    @Test fun denyGoesToTheBrowserAfterAnEarlierSignIn() {
        val p = NavPolicy(gw)
        signedInto(p)
        atConsent(p)
        assertEquals(Nav.BROWSER, p.main("https://evil.example/cb?error=access_denied", redirect = true))
        assertEquals(idp, p.signInOrigin)
        p.pageFinished("$gw/scan")
        atConsent(p)
        assertEquals(Nav.BROWSER, p.main("https://evil.example/cb?error=access_denied", redirect = true))
        assertNull(p.signInOrigin)
    }

    @Test fun denyLoadedWithoutAskingIsStopped() {
        val p = NavPolicy(gw)
        atConsent(p)
        assertFalse(p.pageStarted("https://evil.example/cb?error=access_denied"))
        assertFalse(p.pageStarted("https://evil.example/fake-login"))
        assertNull(p.signInOrigin)
        signedInto(p)
        p.pageFinished("$gw/scan")
        atConsent(p)
        assertFalse(p.pageStarted("https://evil.example/cb?error=access_denied"))
        assertNull(p.signInOrigin)
    }

    @Test fun approveGoesOnToTheProviderNamedByLogin() {
        val p = NavPolicy(gw)
        signedInto(p)
        p.pageFinished("$gw/scan")
        assertEquals(idp, p.knownProvider)
        atConsent(p)
        assertEquals(Nav.STAY, p.main("$idp/application/o/authorize/?x", redirect = true))
        assertTrue(p.signingIn)
        assertEquals(idp, p.signInOrigin)
        assertTrue(p.pageStarted("$idp/if/flow/login/"))
        assertEquals(Nav.STAY, p.main("$gw/auth/callback?code=c", redirect = true))
        p.pageFinished("$gw/scan")
        atConsent(p)
        assertTrue(p.pageStarted("$idp/application/o/authorize/?x"))
        assertEquals(idp, p.signInOrigin)
    }

    @Test fun approveWithoutAKnownProviderGoesToTheBrowser() {
        val p = NavPolicy(gw)
        atConsent(p)
        assertEquals(Nav.BROWSER, p.main("$idp/application/o/authorize/?x", redirect = true))
        assertNull(p.signInOrigin)
        atConsent(p)
        assertFalse(p.pageStarted("$idp/application/o/authorize/?x"))
    }

    @Test fun legitimatePagesPassTheStartCheck() {
        val p = NavPolicy(gw)
        assertTrue(p.pageStarted("$gw/login?next=/"))
        assertEquals(Nav.STAY, p.main("$idp/application/o/authorize/?x", redirect = true))
        assertTrue(p.pageStarted("$idp/application/o/authorize/?x"))
        assertTrue(p.pageStarted("$idp/if/flow/login/"))
        assertTrue(p.pageStarted("$gw/auth/callback?code=c"))
        assertTrue(p.pageStarted("about:blank"))
        p.pageFinished("$gw/scan")
        assertTrue(p.pageStarted("$idp/if/flow/login/"))
        assertFalse(p.pageStarted("https://scryfall.com/card/x"))
    }

    @Test fun anAdvertisedProviderLetsApproveStayWithoutALogin() {
        val p = NavPolicy(gw, idp)
        atConsent(p)
        assertEquals(Nav.STAY, p.main("$idp/application/o/authorize/?x", redirect = true))
        assertTrue(p.signingIn)
        assertEquals(idp, p.signInOrigin)
        assertEquals(Nav.STAY, p.main("$idp/if/flow/mfa/", gesture = true))
        assertEquals(Nav.STAY, p.main("$gw/auth/callback?code=c", redirect = true))
        val q = NavPolicy(gw, idp)
        atConsent(q)
        assertTrue(q.pageStarted("$idp/application/o/authorize/?x"))
        assertEquals(idp, q.signInOrigin)
    }

    @Test fun anAdvertisedProviderStillSendsDenyToTheBrowser() {
        val p = NavPolicy(gw, idp)
        atConsent(p)
        assertEquals(Nav.BROWSER, p.main("https://evil.example/cb?error=access_denied", redirect = true))
        assertNull(p.signInOrigin)
        atConsent(p)
        assertFalse(p.pageStarted("https://evil.example/cb?error=access_denied"))
        assertNull(p.signInOrigin)
        assertEquals(idp, p.knownProvider)
    }

    @Test fun anAdvertisedProviderIsNotReplacedByALoginRedirect() {
        val p = NavPolicy(gw, idp)
        assertEquals(Nav.STAY, p.main("$gw/login", redirect = true))
        assertEquals(Nav.BROWSER, p.main("https://other.example/authorize", redirect = true))
        assertEquals(idp, p.knownProvider)
        assertEquals(Nav.STAY, p.main("$gw/login", redirect = true))
        assertEquals(Nav.STAY, p.main("$idp/application/o/authorize/?x", redirect = true))
        assertEquals(idp, p.signInOrigin)
    }

    @Test fun aProviderPinnedLaterCounts() {
        val p = NavPolicy(gw)
        p.pin(idp)
        atConsent(p)
        assertEquals(Nav.STAY, p.main("$idp/application/o/authorize/?x", redirect = true))
    }

    @Test fun anUnaskedRedirectToTheAdvertisedProviderStays() {
        val p = NavPolicy(gw, idp)
        assertTrue(p.pageStarted("$idp/if/flow/login/"))
        assertEquals(Nav.STAY, p.main("$idp/if/flow/mfa/", redirect = true))
    }

    @Test fun historyIsClearedOnceASignInEndsOrAPageWasRefused() {
        val p = NavPolicy(gw, idp)
        signedInto(p)
        assertFalse(p.pageFinished("$idp/if/flow/login/"))
        assertFalse(p.pageFinished("$gw/auth/callback?code=c"))
        assertTrue(p.pageFinished("$gw/"))
        assertFalse(p.pageFinished("$gw/scan"))
        atConsent(p)
        assertFalse(p.pageStarted("https://evil.example/cb?error=access_denied"))
        assertTrue(p.pageFinished("$gw/"))
        assertFalse(p.pageFinished("$gw/decks"))
    }

    @Test fun theBackstopHandsOffAtMostOnceInAWhile() {
        val p = NavPolicy(gw)
        assertTrue(p.handOff(1_000))
        assertFalse(p.handOff(1_000 + NavPolicy.LOOP_GUARD_MS - 1))
        assertTrue(p.handOff(1_000 + NavPolicy.LOOP_GUARD_MS))
    }

    @Test fun browserOpensNobodyTappedAreRateLimited() {
        val p = NavPolicy(gw)
        assertTrue(p.openUnasked(1_000))
        assertFalse(p.openUnasked(1_000 + NavPolicy.UNASKED_GUARD_MS - 1))
        assertTrue(p.openUnasked(1_000 + NavPolicy.UNASKED_GUARD_MS))
        assertTrue(p.handOff(1_000))
    }

    @Test fun loginLoadedDirectlyCountsToo() {
        val p = NavPolicy(gw)
        p.pageStarted("$gw/login?next=/")
        assertEquals(Nav.STAY, p.main("$idp/x", redirect = true))
        assertEquals(idp, p.signInOrigin)
    }

    @Test fun providerMustBeHttps() {
        val p = NavPolicy(gw)
        assertEquals(Nav.STAY, p.main("$gw/login"))
        assertEquals(Nav.BROWSER, p.main("http://auth.example.com/x", redirect = true))
        assertNull(p.signInOrigin)
    }

    @Test fun aGatewayPageEndsTheSignIn() {
        val p = NavPolicy(gw)
        signedInto(p)
        p.pageFinished("$gw/auth/callback?code=c")
        assertEquals(idp, p.signInOrigin)
        p.pageFinished("$gw/scan")
        assertFalse(p.signingIn)
        assertNull(p.signInOrigin)
        assertEquals(Nav.BROWSER, p.main("$idp/if/flow/login/", gesture = true))
        signedInto(p)
        assertEquals(idp, p.signInOrigin)
    }

    @Test fun otherSchemesNeedATapInTheMainFrame() {
        val p = NavPolicy(gw)
        assertEquals(Nav.BROWSER, p.main("mailto:someone@example.com", gesture = true))
        assertEquals(Nav.DROP, p.main("market://details?id=x"))
        assertEquals(Nav.DROP, p.main("someapp://do", redirect = true))
        assertEquals(Nav.DROP, p.decide("someapp://do", mainFrame = false, redirect = false, gesture = true))
        assertEquals(Nav.DROP, p.main("intent:#Intent;component=a/b;end", redirect = true))
        assertEquals(Nav.DROP, p.main("not a url", gesture = true))
    }

    @Test fun framesLoadInPlace() {
        val p = NavPolicy(gw)
        assertEquals(Nav.STAY, p.decide("https://captcha.example/frame", mainFrame = false, redirect = false, gesture = false))
        assertNull(p.signInOrigin)
    }
}
