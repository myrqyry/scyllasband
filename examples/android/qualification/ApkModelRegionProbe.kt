package org.scyllasband.regionprobe

import android.app.Activity
import android.app.Instrumentation
import android.os.Bundle
import org.scyllasband.android.*
import java.io.File

class Probe : Instrumentation() {
    override fun onCreate(arguments: Bundle?) {
        super.onCreate(arguments)
        start()
    }
    override fun onStart() {
        val result = Bundle()
        try {
            val ctx = targetContext
            val text = "Hello. The clock is ticking. Are you ready? We have to go before the rain begins."
            fun speak(runtime: ScyllasBand, info: ScyllasBandBundleInfo): FloatArray {
                val voice = info.voices.first { it.id == "scylla" }
                val pcm = ArrayList<Float>()
                check(runtime.synthesizeStreaming(
                    text, ScyllasBandSegmentSettings(voice.id, voice.defaultLanguage), seed = 5, steps = 4,
                    onChunkStarted = { _, _, _ -> true },
                    onAudioChunk = { samples, _, _ -> samples.forEach { pcm.add(it) }; true },
                ))
                check(pcm.isNotEmpty() && pcm.all { it.isFinite() } && pcm.any { kotlin.math.abs(it) > 0.001f })
                return pcm.toFloatArray()
            }
            val direct: FloatArray
            var metadataBytes: Long
            ScyllasBand.create(ctx).use { runtime ->
                val info = runtime.initializeFromApk(threadCount = 2)
                check(runtime.usesApkModelRegions) { "direct mode fell back" }
                val metadata = File(ctx.noBackupFilesDir, "scyllasband/bundle.metadata")
                check(metadata.isDirectory && metadata.walkTopDown().none { it.isFile && it.extension == "tflite" })
                check(!File(ctx.noBackupFilesDir, "scyllasband/bundle").exists()) { "full bundle unexpectedly extracted" }
                metadataBytes = metadata.walkTopDown().filter { it.isFile }.sumOf { it.length() }
                direct = speak(runtime, info)
                val voice = info.voices.first { it.id == "scylla" }
                val stopped = runtime.synthesizeStreaming(text, ScyllasBandSegmentSettings(voice.id, voice.defaultLanguage),
                    seed = 5, steps = 4, onChunkStarted = { _, _, _ -> true },
                    onAudioChunk = { _, _, _ -> false })
                check(!stopped)
                check(direct.contentEquals(speak(runtime, info))) { "recovery PCM mismatch" }
            }
            ScyllasBand.create(ctx).use { runtime ->
                val info = runtime.initialize(threadCount = 2)
                check(!runtime.usesApkModelRegions)
                val extracted = speak(runtime, info)
                check(direct.size == extracted.size && direct.indices.all { direct[it].toRawBits() == extracted[it].toRawBits() }) {
                    "APK PCM differs from extracted model"
                }
            }
            val graphBytes = File(ctx.noBackupFilesDir, "scyllasband/bundle").walkTopDown().filter { it.isFile && it.extension == "tflite" }.sumOf { it.length() }
            result.putString("stream", "APK region device test passed; samples=${direct.size}, metadata_bytes=$metadataBytes, avoided_graph_bytes=$graphBytes; exact PCM and cancellation recovery\n")
            finish(Activity.RESULT_OK, result)
        } catch (error: Throwable) {
            result.putString("stream", android.util.Log.getStackTraceString(error))
            finish(Activity.RESULT_CANCELED, result)
        }
    }
}
