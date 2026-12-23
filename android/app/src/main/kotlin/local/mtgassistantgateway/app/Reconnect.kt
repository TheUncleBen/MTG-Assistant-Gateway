package local.mtgassistantgateway.app

class Reconnect(private val minGapMs: Long = MIN_GAP_MS) {
    private var usable: Boolean? = null
    private var lastReload: Long? = null

    fun onNetwork(usable: Boolean, errorShowing: Boolean, nowMs: Long): Boolean {
        val was = this.usable
        this.usable = usable
        if (!usable || was == true || !errorShowing) return false
        val last = lastReload
        if (last != null && nowMs - last < minGapMs) return false
        lastReload = nowMs
        return true
    }

    fun reset() {
        usable = null
    }

    companion object {
        const val MIN_GAP_MS = 10_000L
    }
}
