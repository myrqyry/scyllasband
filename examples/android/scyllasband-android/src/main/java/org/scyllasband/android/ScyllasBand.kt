package org.scyllasband.android

import android.content.Context
import android.util.Log
import org.json.JSONObject
import java.io.Closeable

/**
 * One persistent Scylla's Band runtime. [initialize] installs the bundled model into the app's
 * no-backup storage on first use, creates the native runtime and warms it up; [synthesizeStreaming]
 * then speaks text sentence by sentence; [cancel] stops a request from any thread.
 */
class ScyllasBand private constructor(
    private val appContext: Context,
) : Closeable {
    @Volatile
    private var nativeHandle = 0L
    private val handleLock = Any()

    var bundleInfo: ScyllasBandBundleInfo? = null
        private set

    /** True only after successful native initialization from uncompressed APK model regions. */
    var usesApkModelRegions: Boolean = false
        private set

    /**
     * Installs the bundle, creates the runtime and warms it up. Blocking: call it off the main thread.
     *
     * [threadCount] is the CPU thread count per graph; 0 lets the runtime choose. The default [accelerator]
     * is the CPU; GPU and AUTO use LiteRT's GPU accelerator; AUTO falls back to the CPU if the GPU runtime
     * fails to compile or run its warmup.
     */
    @Synchronized
    fun initialize(
        threadCount: Int = 0,
        accelerator: ScyllasBandAccelerator = ScyllasBandAccelerator.CPU,
    ): ScyllasBandBundleInfo = initializeInternal(threadCount, accelerator, false)

    /**
     * Prefer model regions in the installed APK (LiteRT only). Copies only frontend assets.
     * Compressed APK models or another backend use the original extracted installer.
     * Call off the main thread; an already initialized runtime is unchanged.
     */
    @Synchronized
    fun initializeFromApk(
        threadCount: Int = 0,
        accelerator: ScyllasBandAccelerator = ScyllasBandAccelerator.CPU,
    ): ScyllasBandBundleInfo = initializeInternal(threadCount, accelerator, true)

    private fun initializeInternal(
        threadCount: Int,
        accelerator: ScyllasBandAccelerator,
        preferApk: Boolean,
    ): ScyllasBandBundleInfo {
        bundleInfo?.let { return it }
        require(threadCount >= 0) { "threadCount must not be negative" }
        val installer = ScyllasBandAssetInstaller(appContext)
        val regions = if (preferApk && ScyllasBandNative.backend() == "litert") installer.prepareApkModels() else null
        regions.use { apk ->
            val bundle = apk?.metadataDirectory ?: installer.install()
            return try {
                open(bundle.absolutePath, threadCount, accelerator, apk)
            } catch (error: Exception) {
                // Preserve AUTO's CPU fallback; both attempts use the same still-open descriptors.
                if (accelerator != ScyllasBandAccelerator.AUTO) throw error
                Log.w(TAG, "GPU runtime failed, falling back to the CPU: ${error.message}")
                open(bundle.absolutePath, threadCount, ScyllasBandAccelerator.CPU, apk)
            }
        }
    }

    private fun open(
        bundlePath: String,
        threadCount: Int,
        accelerator: ScyllasBandAccelerator,
        apk: ScyllasBandAssetInstaller.ApkModels?,
    ): ScyllasBandBundleInfo {
        val handle = if (apk == null) {
            ScyllasBandNative.create(bundlePath, threadCount, accelerator.code)
        } else {
            val entries = apk.regions.entries.toList()
            ScyllasBandNative.createWithModelRegions(
                bundlePath, threadCount, accelerator.code,
                entries.map { it.key }.toTypedArray(),
                entries.map { it.value.parcelFileDescriptor.fd }.toIntArray(),
                entries.map { it.value.startOffset }.toLongArray(),
                entries.map { it.value.declaredLength }.toLongArray(),
            )
        }
        check(handle != 0L) { "Scylla's Band native runtime returned an invalid handle" }
        try {
            val info = parseBundleInfo(ScyllasBandNative.voicesJson(handle))
            ScyllasBandNative.warmup(handle, info.voices.first().id)
            nativeHandle = handle
            bundleInfo = info
            usesApkModelRegions = apk != null
            return info
        } catch (error: Throwable) {
            ScyllasBandNative.destroy(handle)
            throw error
        }
    }

    /**
     * Speaks [text] one sentence at a time. [onChunkStarted] reports the sentence about to be spoken and
     * [onAudioChunk] receives its mono float PCM at [ScyllasBandBundleInfo.sampleRate]; consecutive chunks
     * join directly. A callback returns false to stop. [steps] 0 uses the bundle default (4 Euler steps).
     * Returns false when the request was stopped by a callback or [cancel].
     */
    @Synchronized
    fun synthesizeStreaming(
        text: String,
        settings: ScyllasBandSegmentSettings,
        seed: Long? = null,
        steps: Int = 0,
        onChunkStarted: (chunkIndex: Int, chunkCount: Int, chunkText: String?) -> Boolean,
        onAudioChunk: (samples: FloatArray, chunkIndex: Int, chunkCount: Int) -> Boolean,
    ): Boolean {
        require(text.isNotBlank()) { "Segment text must not be blank" }
        require(steps >= 0) { "steps must not be negative" }
        val info = checkNotNull(bundleInfo) { "Call initialize() before synthesis" }
        val voice = info.voices.firstOrNull { it.id == settings.voiceId }
            ?: error("Unknown Scylla's Band voice: ${settings.voiceId}")
        require(settings.language in voice.languages) {
            "${settings.language} is not available for ${settings.voiceId}"
        }
        return ScyllasBandNative.synthesizeStreaming(
            nativeHandle,
            text,
            settings.voiceId,
            settings.language,
            settings.delivery.spec(),
            steps,
            settings.quality.ordinal,
            seed ?: 0L,
            seed != null,
            object : ScyllasBandNativeChunkListener {
                override fun onChunkStarted(
                    chunkIndex: Int,
                    chunkCount: Int,
                    metadataJson: String?,
                ): Boolean = onChunkStarted(
                    chunkIndex,
                    chunkCount,
                    metadataJson?.let(::chunkTextFromMetadata),
                )

                override fun onAudioChunk(
                    samples: FloatArray,
                    chunkIndex: Int,
                    chunkCount: Int,
                ): Boolean = onAudioChunk(samples, chunkIndex, chunkCount)
            },
        )
    }

    /** Opt-in timing and owned alignment metadata. Callbacks run on the calling thread.
     * Do not invoke synthesis or close from callbacks; return false or call cancel instead. */
    @Synchronized
    fun synthesizeDetailedStreaming(
        text: String, settings: ScyllasBandSegmentSettings,
        options: ScyllasBandSpeechOptions = ScyllasBandSpeechOptions(),
        seed: Long? = null, steps: Int = 0,
        onChunkStarted: (Int, Int, String?) -> Boolean = { _, _, _ -> true },
        onAudioChunk: (ScyllasBandDetailedAudioChunk) -> Boolean,
    ): Boolean {
        require(text.isNotBlank() && options.interChainPauseMs == 0.0)
        return detailed(0, text, settings.voiceId, settings.language, settings.delivery.spec(),
            null, options, seed, steps, settings.quality, onChunkStarted, onAudioChunk)
    }

    @Synchronized
    fun synthesizeRecordsStreaming(
        records: List<ScyllasBandSpeechRecord>,
        options: ScyllasBandSpeechOptions = ScyllasBandSpeechOptions(),
        seed: Long? = null, steps: Int = 0, quality: ScyllasBandQuality = ScyllasBandQuality.STANDARD,
        onChunkStarted: (Int, Int, String?) -> Boolean = { _, _, _ -> true },
        onAudioChunk: (ScyllasBandDetailedAudioChunk) -> Boolean,
    ): Boolean {
        require(records.isNotEmpty())
        return detailed(1, null, null, null, null, records.toList(), options, seed, steps,
            quality, onChunkStarted, onAudioChunk)
    }

    /** Tagged group text; defaults reset per line. Null defaults require explicit voice labels. */
    @Synchronized
    fun synthesizeGroupStreaming(
        text: String,
        options: ScyllasBandSpeechOptions = ScyllasBandSpeechOptions(),
        seed: Long? = null, steps: Int = 0, quality: ScyllasBandQuality = ScyllasBandQuality.STANDARD,
        defaults: ScyllasBandSegmentSettings? = null,
        onChunkStarted: (Int, Int, String?) -> Boolean = { _, _, _ -> true },
        onAudioChunk: (ScyllasBandDetailedAudioChunk) -> Boolean,
    ): Boolean {
        require(text.isNotBlank())
        return detailed(2, text, defaults?.voiceId, defaults?.language, defaults?.delivery?.spec(),
            null, options, seed, steps, quality, onChunkStarted, onAudioChunk)
    }

    private fun detailed(
        mode: Int, text: String?, voice: String?, language: String?, delivery: String?,
        records: List<ScyllasBandSpeechRecord>?, options: ScyllasBandSpeechOptions,
        seed: Long?, steps: Int, quality: ScyllasBandQuality,
        onChunkStarted: (Int, Int, String?) -> Boolean,
        onAudioChunk: (ScyllasBandDetailedAudioChunk) -> Boolean,
    ): Boolean {
        require(steps >= 0)
        val info = checkNotNull(bundleInfo) { "Call initialize() before synthesis" }
        return ScyllasBandNative.synthesizeDetailed(nativeHandle, mode, text, voice, language, delivery,
            records?.map { it.text }?.toTypedArray(), records?.map { it.voiceId }?.toTypedArray(),
            records?.map { it.language }?.toTypedArray(), records?.map { it.delivery.spec() }?.toTypedArray(),
            steps, quality.ordinal, seed ?: 0L, seed != null, options.speed, options.normalizeText,
            options.punctuationPauseMs, options.interChainPauseMs, options.alignment,
            options.visemeProfiles.fold(0) { mask, p -> mask or p.bit },
            object : ScyllasBandDetailedListener {
                override fun onChunkStarted(chunkIndex: Int, chunkCount: Int, metadataJson: String?) =
                    onChunkStarted(chunkIndex, chunkCount, metadataJson?.let(::chunkTextFromMetadata))
                override fun onAudioChunk(samples: FloatArray, chunkIndex: Int, chunkCount: Int, metadataJson: String) =
                    onAudioChunk(ScyllasBandDetailedAudioChunk(samples, chunkIndex, chunkCount, info.sampleRate, JSONObject(metadataJson)))
            })
    }

    /** Stops issued requests at graph boundaries or during supported LiteRT CPU invocations. Safe from any thread. */
    fun cancel() {
        // Under handleLock so close() cannot destroy the runtime while this call is using it.
        synchronized(handleLock) {
            val handle = nativeHandle
            if (handle != 0L) ScyllasBandNative.cancel(handle)
        }
    }

    @Synchronized
    override fun close() {
        val handle = synchronized(handleLock) { nativeHandle.also { nativeHandle = 0L } }
        if (handle != 0L) ScyllasBandNative.destroy(handle)
        bundleInfo = null
        usesApkModelRegions = false
    }

    private fun chunkTextFromMetadata(metadataJson: String): String? =
        runCatching {
            JSONObject(metadataJson).optString("text").trim().takeIf { it.isNotEmpty() }
        }.getOrNull()

    private fun parseBundleInfo(voicesJson: String): ScyllasBandBundleInfo {
        val root = JSONObject(voicesJson)
        val voicesArray = root.getJSONArray("voices")
        val voices = buildList {
            for (index in 0 until voicesArray.length()) {
                val value = voicesArray.getJSONObject(index)
                val languagesArray = value.getJSONArray("languages")
                val languages = buildList {
                    for (languageIndex in 0 until languagesArray.length()) {
                        add(languagesArray.getString(languageIndex))
                    }
                }
                val id = value.getString("id")
                add(
                    ScyllasBandVoice(
                        id = id,
                        displayName = id.replaceFirstChar { it.uppercase() },
                        languages = languages,
                        defaultLanguage = value.optString("default_language", languages.first()),
                    ),
                )
            }
        }
        check(voices.isNotEmpty()) { "The Scylla's Band bundle lists no voices" }
        return ScyllasBandBundleInfo(
            backend = root.optString("backend", ScyllasBandNative.backend()),
            accelerator = root.optString("accelerator", "cpu"),
            sampleRate = root.getInt("sample_rate"),
            releaseId = root.optString("release_id"),
            voices = voices,
        )
    }

    companion object {
        private const val TAG = "ScyllasBand"

        fun create(context: Context): ScyllasBand = ScyllasBand(context.applicationContext)
    }
}
