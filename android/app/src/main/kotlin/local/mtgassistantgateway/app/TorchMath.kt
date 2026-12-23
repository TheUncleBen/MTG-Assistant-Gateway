package local.mtgassistantgateway.app

object TorchMath {
    fun levelFor(position: Int, steps: Int, maxLevel: Int): Int {
        if (maxLevel <= 1 || steps <= 1) return 1
        val p = position.coerceIn(0, steps - 1)
        val level = 1 + Math.round(p.toDouble() * (maxLevel - 1) / (steps - 1)).toInt()
        return level.coerceIn(1, maxLevel)
    }

    fun zoomFor(position: Int, steps: Int, min: Float, max: Float): Float {
        if (steps <= 1 || max <= min) return min
        val p = position.coerceIn(0, steps - 1)
        return (min + (max - min) * p / (steps - 1)).coerceIn(min, max)
    }

    fun exposureFor(position: Int, low: Int, high: Int): Int {
        if (high <= low) return low
        return (low + position).coerceIn(low, high)
    }

    fun exposurePosition(index: Int, low: Int, high: Int): Int = (index - low).coerceIn(0, maxOf(0, high - low))

    fun uprightSize(width: Int, height: Int, rotationDegrees: Int): IntArray {
        val quarter = (((rotationDegrees % 360) + 360) % 360) % 180 != 0
        return if (quarter) intArrayOf(height, width) else intArrayOf(width, height)
    }

    fun jpegOrientation(sensorOrientation: Int, displayRotationDegrees: Int, frontFacing: Boolean): Int {
        val rotation = ((displayRotationDegrees % 360) + 360) % 360
        return if (frontFacing) (sensorOrientation + rotation) % 360
        else (sensorOrientation - rotation + 360) % 360
    }

    fun guideWidthShare(viewW: Int, viewH: Int, bufW: Int, bufH: Int): Float? {
        if (viewW <= 0 || viewH <= 0 || bufW <= 0 || bufH <= 0) return null
        val scale = maxOf(viewW.toFloat() / bufW, viewH.toFloat() / bufH)
        return (CARD_SHARE * bufW * scale / viewW).coerceIn(0.3f, 0.9f)
    }

    const val CARD_SHARE = 0.4f

    fun guideFractions(viewW: Int, viewH: Int, bufW: Int, bufH: Int, gx: Float, gy: Float, gw: Float, gh: Float): FloatArray? {
        if (viewW <= 0 || viewH <= 0 || bufW <= 0 || bufH <= 0 || gw <= 0f || gh <= 0f) return null
        val scale = maxOf(viewW.toFloat() / bufW, viewH.toFloat() / bufH)
        val x0 = ((gx - viewW / 2f) / scale + bufW / 2f) / bufW
        val y0 = ((gy - viewH / 2f) / scale + bufH / 2f) / bufH
        val x1 = x0 + gw / scale / bufW
        val y1 = y0 + gh / scale / bufH
        val cx0 = x0.coerceIn(0f, 1f)
        val cy0 = y0.coerceIn(0f, 1f)
        val cx1 = x1.coerceIn(0f, 1f)
        val cy1 = y1.coerceIn(0f, 1f)
        if (cx1 <= cx0 || cy1 <= cy0) return null
        return floatArrayOf(cx0, cy0, cx1 - cx0, cy1 - cy0)
    }
}
