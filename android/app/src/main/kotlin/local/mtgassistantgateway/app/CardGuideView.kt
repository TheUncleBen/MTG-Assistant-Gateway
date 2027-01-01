package local.mtgassistantgateway.app

import android.content.Context
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.DashPathEffect
import android.graphics.Paint
import android.graphics.RectF
import android.util.AttributeSet
import android.view.View

class CardGuideView @JvmOverloads constructor(context: Context, attrs: AttributeSet? = null) : View(context, attrs) {
    private val paint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 4f
        color = Color.argb(230, 250, 137, 13)
        pathEffect = DashPathEffect(floatArrayOf(28f, 18f), 0f)
    }
    private val rect = RectF()

    var widthShare: Float = DEFAULT_WIDTH
        set(value) {
            if (value == field || !value.isFinite() || value <= 0f) return
            field = value
            invalidate()
        }

    fun guide(): RectF = RectF(rect)

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return
        var cw = w * widthShare
        var ch = cw * 88f / 63f
        if (ch > h * 0.8f) {
            ch = h * 0.8f
            cw = ch * 63f / 88f
        }
        rect.set((w - cw) / 2f, (h - ch) / 2f, (w + cw) / 2f, (h + ch) / 2f)
        canvas.drawRoundRect(rect, 24f, 24f, paint)
    }

    companion object {
        const val DEFAULT_WIDTH = 0.6f
    }
}
