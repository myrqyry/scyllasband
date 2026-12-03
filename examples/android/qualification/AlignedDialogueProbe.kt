package org.scyllasband.dialogueprobe

import android.app.Activity
import android.app.Instrumentation
import android.os.Bundle
import org.json.JSONObject
import org.scyllasband.android.*

class Probe : Instrumentation() {
    override fun onCreate(arguments: Bundle?) {
        super.onCreate(arguments)
        start()
    }
    override fun onStart() {
        val result = Bundle()
        try {
            ScyllasBand.create(targetContext).use { runtime ->
                val info = runtime.initializeFromApk(threadCount = 2)
                check(runtime.usesApkModelRegions)
                val voice = info.voices.first { it.id == "scylla" }
                val settings = ScyllasBandSegmentSettings(voice.id, voice.defaultLanguage)
                val old = ArrayList<Float>()
                check(runtime.synthesizeStreaming("Hello world.", settings, seed = 5, steps = 2,
                    onChunkStarted = { _, _, _ -> true },
                    onAudioChunk = { samples, _, _ -> samples.forEach { old.add(it) }; true }))
                val caller = Thread.currentThread()
                val options = ScyllasBandSpeechOptions(alignment = true,
                    visemeProfiles = setOf(ScyllasBandVisemeProfile.OVR, ScyllasBandVisemeProfile.ARKIT, ScyllasBandVisemeProfile.LIVE2D))
                val aligned = ArrayList<Float>()
                check(runtime.synthesizeDetailedStreaming(
                    "Hello world.", settings, options, seed = 5, steps = 2,
                    onAudioChunk = { chunk ->
                        check(Thread.currentThread() === caller)
                        check(chunk.metadata.getJSONObject("alignment").has("ovr"))
                        chunk.samples.forEach { aligned.add(it) }
                        true
                    }))
                check(old == aligned) { "Legacy/aligned PCM mismatch" }
                val rows = listOf(
                    ScyllasBandSpeechRecord("Hello world.", "scylla", voice.defaultLanguage),
                    ScyllasBandSpeechRecord("Bonjour, merci.", "ink", "fr"),
                    ScyllasBandSpeechRecord("Are you ready?", "scylla", voice.defaultLanguage))
                val timed = options.copy(punctuationPauseMs = 260.0, interChainPauseMs = 100.1)
                fun dialogue(): Pair<FloatArray, List<String>> {
                    var offset = 0L
                    var pauses = 0L
                    val pcm = ArrayList<Float>()
                    val alignment = ArrayList<String>()
                    check(runtime.synthesizeRecordsStreaming(rows, timed, seed = 5, steps = 2,
                        onAudioChunk = { chunk ->
                            val m = chunk.metadata
                            check(m.getLong("sample_start") == offset)
                            val pause = m.getLong("pause_samples")
                            pauses += pause
                            check(chunk.samples.take(pause.toInt()).all { it == 0f })
                            offset += chunk.samples.size
                            check(m.getLong("sample_end") == offset)
                            val al = m.getJSONObject("alignment")
                            for (key in listOf("ovr", "arkit", "live2d")) {
                                val events = al.getJSONObject(key).getJSONArray("events")
                                check(events.getJSONArray(events.length()-1).getLong(0) == offset)
                            }
                            alignment.add(al.toString())
                            chunk.samples.forEach { pcm.add(it) }
                            true
                        }))
                    check(pauses == 4804L)
                    check(pcm.isNotEmpty() && pcm.all { it.isFinite() })
                    return pcm.toFloatArray() to alignment
                }
                val (pcm, metadata) = dialogue()
                val group = ArrayList<Float>()
                check(runtime.synthesizeGroupStreaming(
                    "[scylla:${voice.defaultLanguage}] Hello world. [ink:fr] Bonjour, merci. [scylla:${voice.defaultLanguage}] Are you ready?",
                    timed, seed = 5, steps = 2, onAudioChunk = { chunk ->
                        chunk.samples.forEach { group.add(it) }; true
                    }))
                check(pcm.contentEquals(group.toFloatArray())) { "Group/record PCM differs" }
                check(!runtime.synthesizeRecordsStreaming(rows, timed, seed = 5, steps = 2,
                    onAudioChunk = { false }))
                val (again, againMeta) = dialogue()
                check(pcm.contentEquals(again) && metadata == againMeta) { "Cancellation recovery differs" }
                // JNI uses modified UTF-8 by default; preserve supplementary
                // source characters through the native standard UTF-8 JSON contract.
                val unicode = "Hello 😀 world."
                var sawSource = false
                check(runtime.synthesizeDetailedStreaming(unicode, settings, options, seed = 5, steps = 2,
                    onAudioChunk = { chunk ->
                        val source = chunk.metadata.getJSONObject("chunk").getString("source_text")
                        check(source == unicode) { "Supplementary source text lost: $source" }
                        sawSource = true
                        true
                    }))
                check(sawSource)
                check(runCatching { options.copy(punctuationPauseMs = Double.NaN) }.isFailure)
                result.putString("stream", "Aligned dialogue device test passed; legacy_samples=${old.size}, dialogue_samples=${pcm.size}, pause_samples=4804, exact PCM, profile endpoints, tagged/record parity and cancellation recovery\n")
            }
            finish(Activity.RESULT_OK, result)
        } catch (error: Throwable) {
            result.putString("stream", android.util.Log.getStackTraceString(error))
            finish(Activity.RESULT_CANCELED, result)
        }
    }
}
