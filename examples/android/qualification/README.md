# APK model-region device qualification

ApkModelRegionProbe.kt is the exact standalone instrumentation source
used on the physical Pixel 10 Pro. It expects a fresh, isolated package
`org.scyllasband.regionprobe` (not the demo or a user application).
It is intentionally not part of the demo application's normal source
set: it checks that no prior extracted bundle exists and then compares
against the original installer.

Build the current Android JNI with CMake and an installed Android NDK
for arm64-v8a/android-30; set SCYLLASBAND_BACKEND=litert,
SCYLLASBAND_BUILD_TESTS=OFF, SCYLLASBAND_BUILD_TOOLS=OFF, and
SCYLLASBAND_LITERT_LIBRARY to the matching ARM64 SDK library.
Compile the library's Kotlin sources plus ApkModelRegionProbe.kt with
a Kotlin JVM compiler (tested 2.3.20, JVM target 17, Android 36
android.jar and matching stdlib). Convert those classes and stdlib
to dex with d8 --min-api 30. Package the entire existing LiteRT bundle
as assets/scyllasband/bundle/ with aapt2 link -0 tflite and package
the dex, JNI, native engine, LiteRT and matching libc++_shared.so
under their standard APK paths. Align and sign with a disposable test
key. Use the manifest below:

```xml
<manifest xmlns:android="http://schemas.android.com/apk/res/android"
    package="org.scyllasband.regionprobe">
    <uses-sdk android:minSdkVersion="30" android:targetSdkVersion="36"/>
    <application android:label="Scylla APK Region Qualification"
        android:debuggable="true" android:extractNativeLibs="true"/>
    <instrumentation android:name="org.scyllasband.regionprobe.Probe"
        android:targetPackage="org.scyllasband.regionprobe"/>
</manifest>
```

Verify no prior package exists before installing. Then run:

```bash
adb install probe.apk
adb shell am instrument -w org.scyllasband.regionprobe/.Probe
adb uninstall org.scyllasband.regionprobe
```

The test returns exact PCM parity, sample count, frontend metadata bytes
and avoided extraction bytes, or a stack trace. Uninstall only the
temporary package created for this test; do not remove any existing app.
The desktop region test is integrated into the native CTest configuration.
