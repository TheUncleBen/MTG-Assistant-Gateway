package local.mtgassistantgateway.app

object ShotLine {
    sealed class Outcome {
        object PhotoLost : Outcome()
        data class Failed(val error: String) : Outcome()
        data class Found(val name: String, val where: String, val autoPaused: Boolean) : Outcome()
        data class NoMatch(val read: String, val blurry: Boolean, val autoPaused: Boolean) : Outcome()
        data class Unreadable(val pageStatus: String) : Outcome()
        data class PageSaid(val status: String) : Outcome()
        object Next : Outcome()
    }

    fun of(
        error: String,
        status: String,
        pending: Boolean,
        matched: Boolean,
        name: String,
        set: String,
        number: String,
        read: String,
        blurry: Boolean,
        auto: Boolean,
    ): Outcome = when {
        error == ScanGlue.PHOTO_LOST -> Outcome.PhotoLost
        error.isNotEmpty() -> Outcome.Failed(error)
        pending && matched && name.isNotEmpty() -> Outcome.Found(name, where(set, number), auto)
        pending -> Outcome.NoMatch(read, blurry, auto)
        auto && status.isNotEmpty() -> Outcome.PageSaid(status)
        status.isNotEmpty() -> Outcome.Unreadable(status)
        else -> Outcome.Next
    }

    fun where(set: String, number: String): String {
        val s = set.trim().uppercase()
        val n = number.trim()
        return when {
            s.isEmpty() -> ""
            n.isEmpty() -> " ($s)"
            else -> " ($s $n)"
        }
    }
}

class OnceGate(private val go: () -> Unit) {
    var fired = false
        private set

    fun fire() {
        if (fired) return
        fired = true
        go()
    }
}
