package local.mtgassistantgateway.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import android.provider.OpenableColumns
import android.util.Log
import java.io.File
import java.io.FileOutputStream
import java.io.IOException

object FilePick {
    private const val TAG = "MtgFilePick"
    const val MAX_SIDE = 4096
    const val QUALITY = 92
    private val JPEG_MIME = setOf("image/jpeg", "image/jpg", "image/pjpeg")
    private val JPEG_NAME = Regex("""\.(jpe?g|jfif)$""", RegexOption.IGNORE_CASE)
    private val PHOTO_NAME = Regex("""\.(heic|heif|hif|jpe?g|jfif)$""", RegexOption.IGNORE_CASE)
    private val HEIF_MIME = setOf("image/heic", "image/heif", "image/heic-sequence", "image/heif-sequence")
    private val HEIF_NAME = Regex("""\.(heic|heif|hif)$""", RegexOption.IGNORE_CASE)

    fun <T> picked(single: T?, clip: List<T>, multiple: Boolean): List<T> = when {
        clip.isNotEmpty() -> if (multiple) clip else clip.take(1)
        single != null -> listOf(single)
        else -> emptyList()
    }

    fun isHeif(mime: String?, name: String?): Boolean {
        val m = mime?.lowercase()?.substringBefore(';')?.trim()
        if (m != null && m in HEIF_MIME) return true
        if (m != null && m.isNotEmpty() && m != "application/octet-stream" && m != "image/*") return false
        return name != null && HEIF_NAME.containsMatchIn(name)
    }

    fun isJpeg(mime: String?, name: String?): Boolean {
        val m = mime?.lowercase()?.substringBefore(';')?.trim()
        if (m != null && m in JPEG_MIME) return true
        if (m != null && m.isNotEmpty() && m != "application/octet-stream" && m != "image/*") return false
        return name != null && JPEG_NAME.containsMatchIn(name)
    }

    fun tooLarge(width: Int, height: Int): Boolean = maxOf(width, height) > MAX_SIDE

    fun jpegName(name: String?): String {
        val base = (name ?: "").substringAfterLast('/').replace(PHOTO_NAME, "")
            .replace(Regex("[^A-Za-z0-9._ -]"), "_").trim().take(80)
        return (base.ifEmpty { "photo" }) + ".jpg"
    }

    fun sampleSize(width: Int, height: Int): Int {
        var n = 1
        while (maxOf(width, height) / n > MAX_SIDE) n *= 2
        return n
    }

    fun forPage(context: Context, uris: List<Uri>): Array<Uri> {
        val dir = File(context.cacheDir, "picked")
        dir.deleteRecursively()
        return uris.mapIndexed { i, uri ->
            val name = displayName(context, uri)
            val mime = context.contentResolver.getType(uri)
            val change = isHeif(mime, name) || (isJpeg(mime, name) && jpegTooLarge(context, uri))
            if (!change) return@mapIndexed uri
            try {
                val bitmap = ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
                    decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
                    decoder.setTargetSampleSize(sampleSize(info.size.width, info.size.height))
                }
                val out = File(File(dir, i.toString()).apply { mkdirs() }, jpegName(name))
                try {
                    FileOutputStream(out).use { bitmap.compress(Bitmap.CompressFormat.JPEG, QUALITY, it) }
                } finally {
                    bitmap.recycle()
                }
                Uri.fromFile(out)
            } catch (e: IOException) {
                Log.w(TAG, "photo not changed: ${e.javaClass.simpleName}")
                uri
            } catch (e: RuntimeException) {
                Log.w(TAG, "photo not changed: ${e.javaClass.simpleName}")
                uri
            }
        }.toTypedArray()
    }

    private fun jpegTooLarge(context: Context, uri: Uri): Boolean = try {
        val o = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        context.contentResolver.openInputStream(uri)?.use { BitmapFactory.decodeStream(it, null, o) }
        o.outWidth > 0 && o.outHeight > 0 && tooLarge(o.outWidth, o.outHeight)
    } catch (e: IOException) {
        false
    } catch (e: RuntimeException) {
        false
    }

    private fun displayName(context: Context, uri: Uri): String? = try {
        context.contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
            if (c.moveToFirst()) c.getString(0) else null
        } ?: uri.lastPathSegment
    } catch (e: RuntimeException) {
        uri.lastPathSegment
    }
}
