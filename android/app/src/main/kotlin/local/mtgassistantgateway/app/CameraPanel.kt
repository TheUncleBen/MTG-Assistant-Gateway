package local.mtgassistantgateway.app

import android.os.Build
import android.os.Handler
import android.view.ContextThemeWrapper
import android.util.Log
import android.util.Size
import android.view.LayoutInflater
import android.view.Gravity
import android.view.Surface
import android.view.View
import android.view.ViewGroup
import android.widget.Button
import android.widget.FrameLayout
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import android.widget.ToggleButton
import androidx.activity.ComponentActivity
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.CameraState
import androidx.camera.core.FocusMeteringAction
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.AspectRatioStrategy
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.ZoomState
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.lifecycle.Observer
import androidx.window.layout.FoldingFeature
import org.json.JSONException
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.util.concurrent.ExecutionException

class CameraPanel(
    private val activity: ComponentActivity,
    parent: ViewGroup,
    private val host: Host,
    private val nonce: String,
) {

    interface Host {
        fun photo(jpeg: ByteArray, guide: FloatArray?)
        fun continuous(on: Boolean)
        fun photoDirect(seq: Int)
        fun undo()
        fun close()
    }

    val view: View = LayoutInflater.from(ContextThemeWrapper(activity, R.style.Theme_MtgAssistantGateway_Camera))
        .inflate(R.layout.camera_panel, parent, false)
    private val viewfinder: FrameLayout = view.findViewById(R.id.viewfinder)
    private val previewView: PreviewView = view.findViewById(R.id.preview)
    private val guideView: CardGuideView = view.findViewById(R.id.guide)
    private val controls: View = view.findViewById(R.id.controls)
    private val status: TextView = view.findViewById(R.id.camera_status)
    private val result: TextView = view.findViewById(R.id.result_text)
    private val undo: Button = view.findViewById(R.id.undo)
    private val savePhoto: Button = view.findViewById(R.id.save_photo)
    private val torchToggle: ToggleButton = view.findViewById(R.id.torch_toggle)
    private val torchStrength: SeekBar = view.findViewById(R.id.torch_strength)
    private val torchLabel: TextView = view.findViewById(R.id.torch_label)
    private val zoomBar: SeekBar = view.findViewById(R.id.zoom)
    private val zoomRow: View = view.findViewById(R.id.zoom_row)
    private val exposureBar: SeekBar = view.findViewById(R.id.exposure)
    private val exposureRow: View = view.findViewById(R.id.exposure_row)
    private val autoToggle: ToggleButton = view.findViewById(R.id.auto_toggle)
    private val shoot: View = view.findViewById(R.id.shoot)

    private var provider: ProcessCameraProvider? = null
    private var camera: Camera? = null
    private var preview: Preview? = null
    private var imageCapture: ImageCapture? = null
    private var binding = false
    private var resumed = false
    private var closed = false

    private var flashAvailable = false
    private var torchMax = 1
    private var torchLevel = 1
    private var zoomMin = 1f
    private var zoomMax = 1f
    private var zoom = 1f
    private var aeLow = 0
    private var aeHigh = 0
    private var exposure = 0
    private var capturing = false
    private var shotToken = 0
    private var focusNote = ""
    private var lastShot: ByteArray? = null
    private var lastGuide: FloatArray? = null
    private var lastFocus = ""

    private var awaitingPage = false
    private var expectedSeq = -1
    private var canUndo = false
    private var fold: FoldingFeature? = null
    private var lastSplit: FoldSplit.Split? = null
    private var postureApplied = false
    private var zoomObserver: Observer<ZoomState>? = null
    private var zoomObserved: androidx.lifecycle.LiveData<ZoomState>? = null
    private val ui = Handler(activity.mainLooper)
    private val watchdog = Runnable { pageTimedOut() }
    private val captureWatchdog = Runnable { if (capturing) captureFailed(-5) }
    private val nextAuto = Runnable { if (autoToggle.isChecked && !awaitingPage && !capturing) capture() }

    init {
        view.isClickable = true
        previewView.scaleType = PreviewView.ScaleType.FILL_CENTER
        view.findViewById<Button>(R.id.done).setOnClickListener { host.close() }
        undo.setOnClickListener { if (canUndo) { canUndo = false; undo.isEnabled = false; host.undo() } }
        savePhoto.setOnClickListener { saveLastPhoto() }
        torchToggle.setOnCheckedChangeListener { _, _ -> applyTorch() }
        torchStrength.max = STRENGTH_STEPS - 1
        torchStrength.contentDescription = activity.getString(R.string.torch_strength)
        torchStrength.setOnSeekBarChangeListener(onChange { pos ->
            torchLevel = TorchMath.levelFor(pos, STRENGTH_STEPS, torchMax)
            showTorchLevel()
            if (!torchToggle.isChecked) torchToggle.isChecked = true else applyTorch()
        })
        zoomBar.max = ZOOM_STEPS - 1
        zoomBar.setOnSeekBarChangeListener(onChange { pos ->
            zoom = TorchMath.zoomFor(pos, ZOOM_STEPS, zoomMin, zoomMax)
            camera?.cameraControl?.setZoomRatio(zoom)
        })
        exposureBar.setOnSeekBarChangeListener(onChange { pos ->
            exposure = TorchMath.exposureFor(pos, aeLow, aeHigh)
            camera?.cameraControl?.setExposureCompensationIndex(exposure)
        })
        autoToggle.setOnCheckedChangeListener { _, on ->
            host.continuous(on)
            if (on) {
                showResult(activity.getString(R.string.auto_on), false)
                if (!awaitingPage && !capturing) capture()
            } else {
                ui.removeCallbacks(nextAuto)
                showResult(activity.getString(R.string.auto_off), canUndo)
            }
        }
        shoot.setOnClickListener { capture() }
        view.addOnLayoutChangeListener { _, l, t, r, b, ol, ot, or, ob ->
            if (r - l != or - ol || b - t != ob - ot) applyPosture()
        }
        previewView.addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ -> fitGuide() }
    }


    fun resume() {
        if (closed) return
        resumed = true
        openCamera()
    }

    fun startAuto() {
        if (!closed && !autoToggle.isChecked) autoToggle.isChecked = true
    }

    fun pause() {
        resumed = false
        ui.removeCallbacks(nextAuto)
        closeCamera()
    }

    fun destroy(onClosed: () -> Unit) {
        closed = true
        val state = camera?.cameraInfo?.cameraState
        pause()
        ui.removeCallbacks(watchdog)
        ui.removeCallbacks(captureWatchdog)
        if (autoToggle.isChecked) autoToggle.isChecked = false
        if (state == null || state.value?.type == CameraState.Type.CLOSED) {
            onClosed()
            return
        }
        var done = false
        lateinit var observer: Observer<CameraState>
        val finish = Runnable {
            if (done) return@Runnable
            done = true
            state.removeObserver(observer)
            onClosed()
        }
        observer = Observer { cs -> if (cs.type == CameraState.Type.CLOSED) finish.run() }
        state.observeForever(observer)
        ui.postDelayed(finish, CLOSE_TIMEOUT_MS)
    }


    private fun openCamera() {
        if (camera != null || binding || closed) return
        binding = true
        val future = ProcessCameraProvider.getInstance(activity)
        future.addListener({
            binding = false
            val p = try {
                future.get()
            } catch (e: ExecutionException) {
                cameraFailed(-1, e)
                return@addListener
            } catch (e: InterruptedException) {
                return@addListener
            }
            provider = p
            if (resumed && !closed) bind(p)
        }, activity.mainExecutor)
    }

    private fun bind(p: ProcessCameraProvider) {
        val backCamera = try {
            p.hasCamera(CameraSelector.DEFAULT_BACK_CAMERA)
        } catch (e: Exception) {
            false
        }
        if (!backCamera) {
            status.text = activity.getString(R.string.camera_none)
            shoot.isEnabled = false
            return
        }
        val ratio = AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY
        val pv = Preview.Builder()
            .setResolutionSelector(
                ResolutionSelector.Builder().setAspectRatioStrategy(ratio)
                    .setResolutionStrategy(ResolutionStrategy(Size(1920, 1440), ResolutionStrategy.FALLBACK_RULE_CLOSEST_LOWER_THEN_HIGHER))
                    .build(),
            )
            .build()
        val ic = ImageCapture.Builder()
            .setCaptureMode(ImageCapture.CAPTURE_MODE_MAXIMIZE_QUALITY)
            .setJpegQuality(92)
            .setResolutionSelector(
                ResolutionSelector.Builder().setAspectRatioStrategy(ratio)
                    .setResolutionStrategy(ResolutionStrategy(Size(MAX_JPEG_SIDE, MAX_JPEG_SIDE * 3 / 4), ResolutionStrategy.FALLBACK_RULE_CLOSEST_LOWER_THEN_HIGHER))
                    .build(),
            )
            .setTargetRotation(displayRotation())
            .build()
        val cam = try {
            p.unbindAll()
            p.bindToLifecycle(activity, CameraSelector.DEFAULT_BACK_CAMERA, pv, ic)
        } catch (e: IllegalArgumentException) {
            cameraFailed(-2, e)
            return
        } catch (e: IllegalStateException) {
            cameraFailed(-3, e)
            return
        }
        pv.setSurfaceProvider(previewView.surfaceProvider)
        camera = cam
        preview = pv
        fitGuide()
        imageCapture = ic
        capturing = false
        readCapabilities(cam)
        applyTorch()
        cam.cameraControl.setZoomRatio(zoom)
        if (aeHigh > aeLow) cam.cameraControl.setExposureCompensationIndex(exposure)
        shoot.isEnabled = !awaitingPage
        if (autoToggle.isChecked && !awaitingPage) capture()
    }

    private fun showTorchLevel() {
        val text = activity.getString(R.string.torch_level, torchLevel, torchMax)
        torchLabel.text = text
        if (Build.VERSION.SDK_INT >= 30) torchStrength.stateDescription = text
    }

    private fun readCapabilities(cam: Camera) {
        val info = cam.cameraInfo
        flashAvailable = info.hasFlashUnit()
        torchMax = if (flashAvailable && info.isTorchStrengthSupported) maxOf(1, info.maxTorchStrengthLevel) else 1
        torchLevel = (info.torchStrengthLevel.value ?: torchMax).coerceIn(1, torchMax)
        val zs = info.zoomState.value
        if (zs != null) {
            zoomMin = zs.minZoomRatio
            zoomMax = zs.maxZoomRatio
        } else {
            dropZoomObserver()
            val live = info.zoomState
            val obs = Observer<ZoomState> { value ->
                dropZoomObserver()
                if (camera !== cam || closed) return@Observer
                zoomMin = value.minZoomRatio
                zoomMax = value.maxZoomRatio
                showZoom()
            }
            zoomObserver = obs
            zoomObserved = live
            live.observeForever(obs)
        }
        val es = info.exposureState
        if (es.isExposureCompensationSupported) {
            aeLow = es.exposureCompensationRange.lower
            aeHigh = es.exposureCompensationRange.upper
        } else {
            aeLow = 0
            aeHigh = 0
        }

        torchToggle.visibility = if (flashAvailable) View.VISIBLE else View.GONE
        val strength = flashAvailable && torchMax > 1
        torchStrength.visibility = if (strength) View.VISIBLE else View.GONE
        torchLabel.visibility = if (strength) View.VISIBLE else View.GONE
        if (strength) {
            torchStrength.progress = Math.round((torchLevel - 1).toFloat() * (STRENGTH_STEPS - 1) / (torchMax - 1))
            showTorchLevel()
        }
        showZoom()
        exposureRow.visibility = if (aeHigh > aeLow) View.VISIBLE else View.GONE
        exposureBar.max = maxOf(0, aeHigh - aeLow)
        exposure = exposure.coerceIn(aeLow, aeHigh)
        exposureBar.progress = TorchMath.exposurePosition(exposure, aeLow, aeHigh)

        status.text = when {
            !flashAvailable -> activity.getString(R.string.status_no_flash)
            strength -> activity.getString(R.string.status_strength)
            android.os.Build.VERSION.SDK_INT < 35 -> activity.getString(R.string.status_no_strength_old)
            else -> activity.getString(R.string.status_no_strength_device)
        }
    }

    private fun showZoom() {
        zoomRow.visibility = if (zoomMax > zoomMin) View.VISIBLE else View.GONE
        zoom = zoom.coerceIn(zoomMin, zoomMax)
        if (zoomMax > zoomMin) zoomBar.progress = Math.round((zoom - zoomMin) / (zoomMax - zoomMin) * (ZOOM_STEPS - 1))
    }

    private fun dropZoomObserver() {
        val obs = zoomObserver ?: return
        zoomObserved?.removeObserver(obs)
        zoomObserver = null
        zoomObserved = null
    }

    private fun closeCamera() {
        capturing = false
        shoot.isEnabled = false
        ui.removeCallbacks(captureWatchdog)
        dropZoomObserver()
        val p = provider
        camera = null
        preview = null
        imageCapture = null
        p?.unbindAll()
    }


    private fun applyTorch() {
        val cam = camera ?: return
        if (!flashAvailable) return
        val on = torchToggle.isChecked
        if (on && torchMax > 1) cam.cameraControl.setTorchStrengthLevel(torchLevel.coerceIn(1, torchMax))
        cam.cameraControl.enableTorch(on)
    }

    private fun capture() {
        val ic = imageCapture ?: return
        if (capturing || awaitingPage) return
        capturing = true
        shoot.isEnabled = false
        status.text = activity.getString(R.string.status_focusing)
        ui.removeCallbacks(captureWatchdog)
        ui.postDelayed(captureWatchdog, CAPTURE_TIMEOUT_MS)
        val token = ++shotToken
        val gate = OnceGate { if (token == shotToken && capturing && imageCapture === ic) takePicture(ic) }
        val cam = camera
        val box = guideView.guide()
        if (cam == null || box.isEmpty) {
            focusNote = "not asked (no dashed box yet)"
            gate.fire()
            return
        }
        focusNote = ""
        val point = previewView.meteringPointFactory.createPoint(box.centerX(), box.centerY())
        val action = FocusMeteringAction.Builder(point, FocusMeteringAction.FLAG_AF or FocusMeteringAction.FLAG_AE).build()
        val focus = cam.cameraControl.startFocusAndMetering(action)
        focus.addListener({
            if (token == shotToken && focusNote.isEmpty()) {
                focusNote = try {
                    if (focus.get().isFocusSuccessful) "reported sharp" else "reported not sharp"
                } catch (e: ExecutionException) {
                    "not run (${e.cause?.javaClass?.simpleName ?: "error"})"
                } catch (e: InterruptedException) {
                    "not known"
                }
            }
            gate.fire()
        }, activity.mainExecutor)
        ui.postDelayed({
            if (token == shotToken && focusNote.isEmpty()) focusNote = "no answer within ${FOCUS_TIMEOUT_MS} ms"
            gate.fire()
        }, FOCUS_TIMEOUT_MS)
    }

    private fun takePicture(ic: ImageCapture) {
        status.text = activity.getString(R.string.status_capturing)
        ic.targetRotation = displayRotation()
        val out = ByteArrayOutputStream(512 * 1024)
        val wanted = ic
        ic.takePicture(ImageCapture.OutputFileOptions.Builder(out).build(), activity.mainExecutor, object : ImageCapture.OnImageSavedCallback {
            override fun onImageSaved(outputFileResults: ImageCapture.OutputFileResults) {
                if (imageCapture !== wanted) return
                onJpeg(out.toByteArray())
            }

            override fun onError(exception: ImageCaptureException) {
                if (imageCapture !== wanted) return
                captureFailed(exception.imageCaptureError)
            }
        })
    }

    private fun captureFailed(code: Int) {
        ui.removeCallbacks(captureWatchdog)
        capturing = false
        shoot.isEnabled = camera != null && !awaitingPage
        cameraFailed(code, null)
        if (autoToggle.isChecked) autoToggle.isChecked = false
    }

    private fun cameraFailed(code: Int, cause: Throwable?) {
        Log.w(TAG, "camera failed ($code): ${cause?.message ?: ""}".trimEnd())
        status.text = activity.getString(R.string.camera_error)
    }

    private fun onJpeg(bytes: ByteArray) {
        if (!capturing) return
        ui.removeCallbacks(captureWatchdog)
        capturing = false
        if (closed || camera == null || awaitingPage) return
        awaitingPage = true
        expectedSeq = -1
        shoot.isEnabled = false
        status.text = activity.getString(R.string.status_reading)
        ui.removeCallbacks(watchdog)
        ui.postDelayed(watchdog, PAGE_TIMEOUT_MS)
        val guide = guideFractions()
        lastShot = bytes
        lastGuide = guide
        lastFocus = focusNote
        showSave(false)
        host.photo(bytes, guide)
    }

    private fun fitGuide() {
        val pr = preview?.resolutionInfo ?: return
        val pu = TorchMath.uprightSize(pr.resolution.width, pr.resolution.height, pr.rotationDegrees)
        TorchMath.guideWidthShare(previewView.width, previewView.height, pu[0], pu[1])?.let { guideView.widthShare = it }
    }

    private fun guideFractions(): FloatArray? {
        val pr = preview?.resolutionInfo ?: return null
        val cr = imageCapture?.resolutionInfo ?: return null
        val pu = TorchMath.uprightSize(pr.resolution.width, pr.resolution.height, cr.rotationDegrees)
        val cu = TorchMath.uprightSize(cr.resolution.width, cr.resolution.height, cr.rotationDegrees)
        val pa = pu[0].toFloat() / pu[1]
        val ca = cu[0].toFloat() / cu[1]
        if (Math.abs(pa - ca) > 0.02f) return null
        val g = guideView.guide()
        return TorchMath.guideFractions(previewView.width, previewView.height, pu[0], pu[1], g.left, g.top, g.width(), g.height())
    }


    fun photoAccepted(seq: Int) {
        if (awaitingPage) expectedSeq = seq
    }

    fun handoffFailed() {
        if (!awaitingPage) return
        pageDone(activity.getString(R.string.scan_handoff_failed), stopAuto = true)
    }

    private fun pageTimedOut() {
        pageDone(activity.getString(R.string.scan_page_slow), stopAuto = true, missed = true)
    }

    private fun pageDone(line: String?, stopAuto: Boolean = false, missed: Boolean = false) {
        ui.removeCallbacks(watchdog)
        if (missed) missedLine = line.orEmpty()
        awaitingPage = false
        expectedSeq = -1
        shoot.isEnabled = camera != null
        if (line != null) status.text = line
        if (stopAuto && autoToggle.isChecked) autoToggle.isChecked = false
        showSave(missed && lastShot != null && !autoToggle.isChecked)
        if (autoToggle.isChecked && !closed) ui.postDelayed(nextAuto, AUTO_GAP_MS)
    }

    private fun onOcr(state: String, progress: Double) {
        when (state) {
            "loading" -> status.text = activity.getString(
                R.string.status_ocr_loading, Math.round(progress.coerceIn(0.0, 1.0) * 100).toInt()
            )
            "ready" -> status.text = activity.getString(if (awaitingPage) R.string.status_reading else R.string.status_ocr_ready)
            "failed", "missing" -> status.text = activity.getString(R.string.status_ocr_unavailable)
            else -> return
        }
        if (awaitingPage && (state == "loading" || state == "ready")) {
            ui.removeCallbacks(watchdog)
            ui.postDelayed(watchdog, PAGE_TIMEOUT_MS)
        }
    }

    private var missedLine = ""

    private fun showSave(on: Boolean) {
        savePhoto.visibility = if (on) View.VISIBLE else View.GONE
        savePhoto.isEnabled = on
    }

    private fun saveLastPhoto() {
        val jpeg = lastShot ?: return
        val g = lastGuide
        val note = ScanPhoto.note(
            listOf(
                "app" to "MTG Assistant Gateway ${BuildConfig.VERSION_NAME}",
                "phone" to "${Build.MANUFACTURER} ${Build.MODEL}, Android ${Build.VERSION.RELEASE} (API ${Build.VERSION.SDK_INT})",
                "dashed box (x, y, w, h of the photo)" to (g?.joinToString(", ") { "%.4f".format(java.util.Locale.US, it) } ?: "not known"),
                "focus" to lastFocus.ifEmpty { "not known" },
                "zoom" to "%.2f".format(java.util.Locale.US, zoom),
                "torch" to if (torchToggle.isChecked) "on" else "off",
                "auto" to if (autoToggle.isChecked) "on" else "off",
                "outcome" to missedLine,
            ),
        )
        val name = ScanPhoto.fileName(System.currentTimeMillis())
        val app = activity.applicationContext
        savePhoto.isEnabled = false
        Thread {
            val said = try {
                ScanPhoto.save(app, ScanPhoto.withNote(jpeg, note), name)
                app.getString(R.string.scan_photo_saved, ScanPhoto.FOLDER)
            } catch (e: IOException) {
                Log.w(TAG, "scan photo not saved: ${e.message}")
                app.getString(R.string.scan_photo_not_saved)
            }
            ui.post { Toast.makeText(app, said, Toast.LENGTH_LONG).show() }
        }.start()
    }

    private fun showResult(text: String, undoable: Boolean) {
        result.text = text
        result.visibility = View.VISIBLE
        canUndo = undoable
        undo.isEnabled = undoable
        undo.visibility = if (undoable) View.VISIBLE else View.GONE
    }

    fun onScanEvent(json: String) {
        val ev = try {
            JSONObject(json)
        } catch (e: JSONException) {
            return
        }
        if (ev.optString("nonce") != nonce) return
        val type = ev.optString("type")
        val completion = type == "done" || type == "no-card"
        if (completion) {
            if (!awaitingPage) return
            if (expectedSeq >= 0 && ev.optInt("seq", -1) != expectedSeq) return
        }
        val name = ev.optString("name", "")
        val total = if (ev.has("total") && !ev.isNull("total")) ev.optInt("total") else -1
        val cards = if (total >= 0) activity.resources.getQuantityString(R.plurals.cards, total, total) else ""
        val undoable = ev.optInt("undoable", 0) > 0
        when (type) {
            "auto-added" -> showResult(activity.getString(R.string.added_card, name, cards), undoable)
            "undo" -> showResult(activity.getString(R.string.removed_card, name, cards), undoable)
            "unsure" -> showResult(activity.getString(R.string.unsure_card, name), undoable)
            "unidentified" -> showResult(activity.getString(R.string.unidentified_card, name), undoable)
            "no-card" -> pageDone(activity.getString(R.string.no_card_outline), missed = true)
            "ocr" -> onOcr(ev.optString("state", ""), ev.optDouble("progress", 0.0))
            "photo-direct" -> {
                val seq = ev.optInt("seq", -1)
                if (awaitingPage && seq > 0 && (expectedSeq < 0 || seq == expectedSeq)) host.photoDirect(seq)
            }
            "done" -> {
                val o = ShotLine.of(
                    ev.optString("error", ""), ev.optString("status", ""), ev.optBoolean("pending", false),
                    ev.optBoolean("matched", false), name, ev.optString("set", ""), ev.optString("number", ""),
                    ev.optString("read", ""), ev.optBoolean("blurry", false), autoToggle.isChecked,
                )
                when (o) {
                    ShotLine.Outcome.PhotoLost -> pageDone(activity.getString(R.string.scan_photo_lost), stopAuto = true, missed = true)
                    is ShotLine.Outcome.Failed -> pageDone(activity.getString(R.string.scan_failed, o.error), stopAuto = true, missed = true)
                    is ShotLine.Outcome.Found -> pageDone(
                        activity.getString(if (o.autoPaused) R.string.shot_found_paused else R.string.shot_found, o.name, o.where),
                        stopAuto = o.autoPaused,
                    )
                    is ShotLine.Outcome.NoMatch -> pageDone(
                        when {
                            o.blurry -> activity.getString(R.string.shot_blurred)
                            o.autoPaused -> activity.getString(R.string.shot_no_match_paused, o.read)
                            else -> activity.getString(R.string.shot_no_match, o.read)
                        },
                        stopAuto = o.autoPaused,
                        missed = true,
                    )
                    is ShotLine.Outcome.Unreadable -> pageDone(activity.getString(R.string.shot_unreadable, o.pageStatus), missed = true)
                    is ShotLine.Outcome.PageSaid -> pageDone(o.status)
                    ShotLine.Outcome.Next -> pageDone(activity.getString(R.string.status_next))
                }
            }
        }
    }


    fun onFold(feature: FoldingFeature?) {
        fold = feature
        applyPosture()
    }

    private fun applyPosture() {
        val f = fold
        val split = if (f == null || f.state != FoldingFeature.State.HALF_OPENED) null else {
            val loc = IntArray(2)
            view.getLocationInWindow(loc)
            val b = f.bounds
            FoldSplit.compute(
                view.width, view.height,
                b.left - loc[0], b.top - loc[1], b.right - loc[0], b.bottom - loc[1],
                horizontal = f.orientation == FoldingFeature.Orientation.HORIZONTAL,
            )
        }
        if (postureApplied && split == lastSplit) return
        postureApplied = true
        lastSplit = split
        val vf = viewfinder.layoutParams as FrameLayout.LayoutParams
        val ct = controls.layoutParams as FrameLayout.LayoutParams
        if (split == null) {
            set(vf, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT, Gravity.TOP or Gravity.LEFT, 0, 0)
            set(ct, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.WRAP_CONTENT, Gravity.BOTTOM, 0, 0)
            controls.setBackgroundResource(R.drawable.panel_bg)
        } else if (split.horizontal) {
            set(vf, ViewGroup.LayoutParams.MATCH_PARENT, split.first, Gravity.TOP or Gravity.LEFT, 0, 0)
            set(ct, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT, Gravity.TOP, 0, split.second)
            controls.setBackgroundColor(activity.getColor(R.color.cam_bg))
        } else {
            set(vf, split.first, ViewGroup.LayoutParams.MATCH_PARENT, Gravity.TOP or Gravity.LEFT, 0, 0)
            set(ct, ViewGroup.LayoutParams.MATCH_PARENT, ViewGroup.LayoutParams.MATCH_PARENT, Gravity.TOP or Gravity.LEFT, split.second, 0)
            controls.setBackgroundColor(activity.getColor(R.color.cam_bg))
        }
        viewfinder.layoutParams = vf
        controls.layoutParams = ct
    }

    private fun set(lp: FrameLayout.LayoutParams, w: Int, h: Int, gravity: Int, left: Int, top: Int) {
        lp.width = w
        lp.height = h
        lp.gravity = gravity
        lp.leftMargin = left
        lp.topMargin = top
    }


    private fun displayRotation(): Int =
        if (android.os.Build.VERSION.SDK_INT >= 30) activity.display?.rotation ?: Surface.ROTATION_0
        else @Suppress("DEPRECATION") activity.windowManager.defaultDisplay.rotation

    private fun onChange(block: (Int) -> Unit) = object : SeekBar.OnSeekBarChangeListener {
        override fun onProgressChanged(seekBar: SeekBar, progress: Int, fromUser: Boolean) {
            if (fromUser) block(progress)
        }

        override fun onStartTrackingTouch(seekBar: SeekBar) {}
        override fun onStopTrackingTouch(seekBar: SeekBar) {}
    }

    companion object {
        private const val TAG = "MtgAssistant"
        private const val STRENGTH_STEPS = 20
        private const val ZOOM_STEPS = 40
        private const val MAX_JPEG_SIDE = 2048
        private const val AUTO_GAP_MS = 600L
        private const val PAGE_TIMEOUT_MS = 45_000L
        private const val CAPTURE_TIMEOUT_MS = 6_000L
        private const val FOCUS_TIMEOUT_MS = 1_500L
        private const val CLOSE_TIMEOUT_MS = 2_000L
    }
}
