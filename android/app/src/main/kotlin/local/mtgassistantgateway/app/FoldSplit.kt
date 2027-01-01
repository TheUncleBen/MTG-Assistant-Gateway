package local.mtgassistantgateway.app

object FoldSplit {
    data class Split(val horizontal: Boolean, val first: Int, val second: Int)

    fun compute(
        panelWidth: Int,
        panelHeight: Int,
        hingeLeft: Int,
        hingeTop: Int,
        hingeRight: Int,
        hingeBottom: Int,
        horizontal: Boolean,
    ): Split? {
        if (panelWidth <= 0 || panelHeight <= 0) return null
        val size = if (horizontal) panelHeight else panelWidth
        val start = if (horizontal) hingeTop else hingeLeft
        val end = if (horizontal) hingeBottom else hingeRight
        if (end < start) return null
        if (start <= 0 || end >= size) return null
        val quarter = size / 4
        if (start < quarter || size - end < quarter) return null
        return Split(horizontal, start, end)
    }
}
