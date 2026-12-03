package org.scyllasband.android

import android.content.Context
import android.content.res.AssetFileDescriptor
import java.io.Closeable
import java.io.File
import java.io.IOException
import org.json.JSONObject

internal class ScyllasBandAssetInstaller(
    private val context: Context,
) {
    internal class ApkModels(
        val metadataDirectory: File,
        val regions: Map<String, AssetFileDescriptor>,
    ) : Closeable {
        override fun close() {
            regions.values.forEach { runCatching { it.close() } }
        }
    }

    fun install(assetRoot: String = DEFAULT_ASSET_ROOT): File =
        installBundle(assetRoot, assetRoot, readManifest(assetRoot), emptySet(), emptySet())

    private fun readManifest(assetRoot: String): String =
        context.assets.open("$assetRoot/manifest.json").bufferedReader(Charsets.UTF_8).use { it.readText() }

    private fun relativePath(path: String): String {
        require(path.split('/').all { it.isNotEmpty() && it != "." && it != ".." }) {
            "Invalid bundle asset path: $path"
        }
        return path
    }

    // Android can open an FD only for uncompressed APK entries. Do not partially
    // install a region bundle when any required graph is compressed or missing.
    fun prepareApkModels(assetRoot: String = DEFAULT_ASSET_ROOT): ApkModels? {
        val manifest = readManifest(assetRoot)
        val root = JSONObject(manifest)
        val components = root.getJSONObject("components")
        val paths = linkedSetOf<String>()
        for (key in components.keys()) {
            val artifact = components.getJSONObject(key).getJSONObject("artifacts").optJSONObject("litert")
                ?: return null
            paths.add(relativePath(artifact.getString("path")))
        }
        if (paths.isEmpty()) return null
        val regions = linkedMapOf<String, AssetFileDescriptor>()
        try {
            for (path in paths) {
                val descriptor = try {
                    context.assets.openFd("$assetRoot/$path")
                } catch (_: IOException) {
                    return null
                }
                regions[path] = descriptor
                if (descriptor.startOffset < 0 || descriptor.declaredLength <= 0) return null
            }
            val assets = root.getJSONObject("assets")
            val required = assets.keys().asSequence().map { relativePath(assets.getString(it)) }.toSet()
            val metadata = installBundle(assetRoot, "$assetRoot.metadata", manifest, paths, required)
            return ApkModels(metadata, regions.toMap()).also { regions.clear() }
        } finally {
            regions.values.forEach { runCatching { it.close() } }
        }
    }

    private fun installBundle(
        assetRoot: String,
        destinationRoot: String,
        bundledManifest: String,
        skipModels: Set<String>,
        requiredAssets: Set<String>,
    ): File {
        val destination = File(context.noBackupFilesDir, destinationRoot)
        val installedManifest = File(destination, "manifest.json")
        if (
            installedManifest.isFile &&
            installedManifest.readText(Charsets.UTF_8) == bundledManifest &&
            requiredAssets.all { File(destination, it).isFile } &&
            skipModels.none { File(destination, it).exists() }
        ) {
            return destination
        }

        val temporary = File(destination.parentFile, "${destination.name}.installing")
        temporary.deleteRecursively()
        temporary.mkdirs()
        copyAssetTree(assetRoot, temporary, skipModels.map { "$assetRoot/$it" }.toSet())
        check(File(temporary, "manifest.json").isFile) { "Installed Scylla's Band manifest is missing" }
        check(requiredAssets.all { File(temporary, it).isFile }) { "Installed frontend assets are missing" }
        destination.deleteRecursively()
        check(temporary.renameTo(destination)) {
            "Unable to move the installed Scylla's Band bundle to ${destination.absolutePath}"
        }
        return destination
    }

    private fun copyAssetTree(assetPath: String, destination: File, skip: Set<String>) {
        if (assetPath in skip) return
        val children = context.assets.list(assetPath).orEmpty()
        if (children.isEmpty()) {
            destination.parentFile?.mkdirs()
            context.assets.open(assetPath).use { input ->
                destination.outputStream().buffered().use { output -> input.copyTo(output) }
            }
            return
        }
        destination.mkdirs()
        children.forEach { child ->
            copyAssetTree("$assetPath/$child", File(destination, child), skip)
        }
    }

    private companion object {
        const val DEFAULT_ASSET_ROOT = "scyllasband/bundle"
    }
}
