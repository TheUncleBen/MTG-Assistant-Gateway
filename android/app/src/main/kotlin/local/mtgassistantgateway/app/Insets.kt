package local.mtgassistantgateway.app

import android.graphics.Canvas
import android.graphics.Color
import android.graphics.ColorFilter
import android.graphics.Paint
import android.graphics.PixelFormat
import android.graphics.drawable.ColorDrawable
import android.graphics.drawable.Drawable
import android.os.Build
import android.view.View
import android.view.WindowInsets

object Insets {
    fun padSystemBars(root: View, top: Boolean = true) {
        if (Build.VERSION.SDK_INT < 30) return
        val originalTop = root.paddingTop
        val strips = if (Build.VERSION.SDK_INT >= 35 && top) {
            val c = root.context
            BarStrips(root.background ?: ColorDrawable(c.getColor(R.color.bg)), c.getColor(R.color.navbar), c.getColor(R.color.toolbar))
                .also { root.background = it }
        } else null
        root.setOnApplyWindowInsetsListener { v, insets ->
            val bars = insets.getInsets(WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout())
            val ime = insets.getInsets(WindowInsets.Type.ime())
            strips?.set(bars.top, bars.bottom)
            v.setPadding(bars.left, if (top) bars.top else originalTop, bars.right, maxOf(bars.bottom, ime.bottom))
            WindowInsets.CONSUMED
        }
        root.requestApplyInsets()
    }

    private class BarStrips(private val base: Drawable, private val topColor: Int, private val bottomColor: Int) : Drawable() {
        private var top = 0
        private var bottom = 0
        private val paint = Paint()
        private var level = 255

        fun set(top: Int, bottom: Int) {
            if (this.top == top && this.bottom == bottom) return
            this.top = top
            this.bottom = bottom
            invalidateSelf()
        }

        override fun draw(canvas: Canvas) {
            val b = bounds
            base.bounds = b
            base.draw(canvas)
            if (top > 0) {
                colour(topColor)
                canvas.drawRect(b.left.toFloat(), b.top.toFloat(), b.right.toFloat(), (b.top + top).toFloat(), paint)
            }
            if (bottom > 0) {
                colour(bottomColor)
                canvas.drawRect(b.left.toFloat(), (b.bottom - bottom).toFloat(), b.right.toFloat(), b.bottom.toFloat(), paint)
            }
        }

        private fun colour(color: Int) {
            paint.color = color
            paint.alpha = Color.alpha(color) * level / 255
        }

        override fun setAlpha(alpha: Int) {
            level = alpha.coerceIn(0, 255)
            base.alpha = alpha
            invalidateSelf()
        }

        override fun getAlpha(): Int = level

        override fun setColorFilter(colorFilter: ColorFilter?) {
            base.colorFilter = colorFilter
            paint.colorFilter = colorFilter
            invalidateSelf()
        }

        @Deprecated("Deprecated in Java")
        override fun getOpacity(): Int = PixelFormat.TRANSLUCENT
    }
}
