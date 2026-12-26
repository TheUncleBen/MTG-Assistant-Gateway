package local.mtgassistantgateway.app

import android.content.Context
import android.util.AttributeSet
import android.view.KeyEvent
import androidx.swiperefreshlayout.widget.SwipeRefreshLayout

class PullLayout(context: Context, attrs: AttributeSet?) : SwipeRefreshLayout(context, attrs) {
    override fun dispatchKeyEvent(event: KeyEvent?): Boolean {
        if (event?.keyCode == KeyEvent.KEYCODE_REFRESH) return focusedChild?.dispatchKeyEvent(event) ?: false
        return super.dispatchKeyEvent(event)
    }
}
