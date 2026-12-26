package local.mtgassistantgateway.app

import android.content.ContentValues
import android.content.Context
import android.os.Environment
import android.provider.MediaStore
import java.io.IOException
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.TimeZone

object ScanPhoto {
    const val FOLDER = "MTG Gateway"
    private const val COM = 0xFE
    private const val MAX_NOTE = 4000

    fun fileName(millis: Long): String {
        val f = SimpleDateFormat("yyyyMMdd-HHmmss-SSS", Locale.US)
        f.timeZone = TimeZone.getTimeZone("UTC")
        return "mtg-scan-" + f.format(Date(millis)) + ".jpg"
    }

    fun note(facts: List<Pair<String, String>>): String =
        facts.joinToString("\n") { (k, v) -> "$k: ${v.replace(Regex("[^\\x20-\\x7E]"), "?")}" }.take(MAX_NOTE)

    fun withNote(jpeg: ByteArray, note: String): ByteArray {
        if (jpeg.size < 4 || u(jpeg, 0) != 0xFF || u(jpeg, 1) != 0xD8) return jpeg
        var at = 2
        while (at + 4 <= jpeg.size && u(jpeg, at) == 0xFF && u(jpeg, at + 1) in 0xE0..0xEF) {
            val len = (u(jpeg, at + 2) shl 8) or u(jpeg, at + 3)
            if (len < 2 || at + 2 + len > jpeg.size) return jpeg
            at += 2 + len
        }
        val text = note.toByteArray(Charsets.US_ASCII)
        val len = text.size + 2
        val seg = byteArrayOf(0xFF.toByte(), COM.toByte(), (len shr 8).toByte(), (len and 0xFF).toByte()) + text
        return jpeg.copyOfRange(0, at) + seg + jpeg.copyOfRange(at, jpeg.size)
    }

    @Throws(IOException::class)
    fun save(context: Context, jpeg: ByteArray, name: String) {
        val resolver = context.contentResolver
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, name)
            put(MediaStore.Images.Media.MIME_TYPE, "image/jpeg")
            put(MediaStore.Images.Media.RELATIVE_PATH, Environment.DIRECTORY_PICTURES + "/" + FOLDER)
            put(MediaStore.Images.Media.IS_PENDING, 1)
        }
        val item = resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values)
            ?: throw IOException("no MediaStore entry")
        try {
            val out = resolver.openOutputStream(item) ?: throw IOException("no output stream")
            out.use { it.write(jpeg) }
            values.clear()
            values.put(MediaStore.Images.Media.IS_PENDING, 0)
            resolver.update(item, values, null, null)
        } catch (e: IOException) {
            resolver.delete(item, null, null)
            throw e
        } catch (e: RuntimeException) {
            resolver.delete(item, null, null)
            throw IOException(e)
        }
    }

    private fun u(b: ByteArray, i: Int): Int = b[i].toInt() and 0xFF
}
