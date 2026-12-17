import java.security.MessageDigest

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
    id("org.jetbrains.kotlin.plugin.compose")
    id("com.chaquo.python")
}
// Phone builds carry one architecture; emulator builds opt in explicitly.
val targetAbis = providers.gradleProperty("onda.abis").getOrElse("arm64-v8a").split(",").map { it.trim() }.distinct()
require(
    targetAbis.isNotEmpty() && targetAbis.all {
        it in setOf("arm64-v8a", "x86_64")
    }
) { "onda.abis: use arm64-v8a e/ou x86_64" }
// Build native tools from the locked sources in nativebuild; no opaque Maven runtime.
val nativeSource = rootProject.file("native-tools")
val nativeHashes = rootProject.file("nativebuild/SHA256SUMS.txt")
val prepareNativeTools by tasks.registering(Sync::class) {
    inputs.file(nativeHashes)
    inputs.property("targetAbis", targetAbis)
    from(nativeSource) {
        targetAbis.forEach { abi ->
            include("$abi/libffmpeg.so", "$abi/libffprobe.so", "$abi/libqjs.so", "$abi/libchromaprint.so")
        }
    }
    into(layout.buildDirectory.dir("generated/nativeTools"))
    doFirst {
        val expected = nativeHashes.readLines().filter { it.isNotBlank() }.associate {
            val parts = it.trim().split(Regex("\\s+"), limit = 2)
            parts[1] to parts[0]
        }
        targetAbis.forEach { abi ->
            listOf("libffmpeg.so", "libffprobe.so", "libqjs.so", "libchromaprint.so").forEach { name ->
                val relative = "$abi/$name"
                val file = nativeSource.resolve(relative)
                check(file.isFile) { "Ferramenta ausente: $relative. Siga Android/nativebuild/README.md." }
                val actual = MessageDigest.getInstance("SHA-256").digest(file.readBytes())
                    .joinToString("") { "%02x".format(it.toInt() and 255) }
                check(actual == expected[relative]) {
                    "Hash nativo inválido: $relative. Confira os fontes, a construção e nativebuild/SHA256SUMS.txt."
                }
            }
        }
    }
}
val pythonSources = layout.buildDirectory.dir("generated/pythonSources")
val syncSharedEngine by tasks.registering(Sync::class) {
    from("../../Onda") {
        include("*.py")
        exclude(
            "test_*", "*_ui.py", "queue_cards.py", "queue_artwork.py", "app.py", "ui.py", "desktop_entry.py", "app_restart.py", "ffmpeg_runtime.py",
            "failure_ui.py", "keyboard_shortcuts.py", "jukebox_ui.py", "jukebox_audio.py", "windows_media.py", "slider_style.py", "playback_ui.py", "interface_spacing.py", "failure_report.py", "list_context.py", "i18n.py", "i18n_tk.py", "credentials.py", "preferences.py", "first_run.py", "single_instance.py", "window_*.py", "tab_order.py", "settings_scroll.py",
            "instagram_session.py", "appearance.py", "brand_mark.py", "interface_fonts.py", "library.py", "reset_settings.py",
            "flac_browser_ui.py", "catalog_picker.py", "media_picker.py", "version_picker.py", "parallel_queue.py", "lazy_ui.py"
        )
    }
    from("src/main/python") { include("*.py") }
    into(pythonSources)
}
android {
    namespace = "br.com.onda.mobile"
    compileSdk = 36
    buildToolsVersion = "36.0.0"
    defaultConfig {
        applicationId = "br.com.onda.mobile"
        resValue("string", "app_name", "ONDA")
        minSdk = 26
        targetSdk = 35
        buildConfigField("String", "ONDA_ABIS", "\"${targetAbis.joinToString(",")}\"")
        versionCode = 41
        versionName = "1.3.3"
        ndk { abiFilters += targetAbis }
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    buildTypes.getByName("debug").resValue("string", "app_name", "ONDA Testes")
    if (providers.gradleProperty("onda.testRelease").orNull == "true") {
        buildTypes.getByName("release").apply {
            applicationIdSuffix = ".testrelease"
            resValue("string", "app_name", "ONDA Testes")
        }
    }
    // UI verification installs beside the normal app and preserves its data.
    if (providers.gradleProperty("onda.isolatedUiTest").orNull == "true") {
        val suffix = providers.gradleProperty("onda.isolatedUiTestSuffix").getOrElse(".uitest")
        require(Regex("\\.[a-z][a-z0-9_]*(\\.[a-z][a-z0-9_]*)*").matches(suffix)) {
            "Sufixo de aplicação de testes inválido"
        }
        buildTypes.getByName("debug").applicationIdSuffix = suffix
    }
    buildFeatures {
        compose = true
        buildConfig = true
        resValues = true
    }
    sourceSets["main"].assets.srcDir("../../Onda/locales")
    sourceSets["main"].assets.srcDir("../../Onda/assets/background-licenses")
    sourceSets["main"].assets.srcDir("../../Onda/settings_schema")
    sourceSets["main"].assets.srcDir("../../Onda/assets/tool-icons")
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    sourceSets["main"].jniLibs.srcDir(layout.buildDirectory.dir("generated/nativeTools").get().asFile)
    packaging {
        jniLibs.useLegacyPackaging = true
        resources.excludes +=
            listOf("META-INF/DEPENDENCIES", "META-INF/LICENSE*", "META-INF/NOTICE*")
    }
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17) } }

chaquopy {
    defaultConfig {
        version = "3.13"
        providers.gradleProperty("onda.buildPython").orNull?.let { buildPython(it) }
        pip {
            install("yt-dlp==2026.10.26")
            install("yt-dlp-ejs==0.8.0")
            install("requests==2.34.2")
            install("mutagen==1.48.1")
            install("PyYAML==6.0.3")
            install("gallery-dl==1.32.20")
            install("Pillow==11.0.0")
            install("packaging==26.0")
        }
    }
    // One generated import root avoids packaging the shared engine twice.
    sourceSets["main"].setSrcDirs(listOf(pythonSources.get().asFile))
}
tasks.named("preBuild") { dependsOn(prepareNativeTools, syncSharedEngine) }
tasks.matching { it.name.contains("Python") }.configureEach { dependsOn(syncSharedEngine) }
dependencies {
    implementation("com.microsoft.onnxruntime:onnxruntime-android:1.23.2")
    implementation("com.journeyapps:zxing-android-embedded:4.3.0")
    implementation("androidx.work:work-runtime-ktx:2.10.1")
    implementation(platform("androidx.compose:compose-bom:2025.05.01"))
    implementation("androidx.browser:browser:1.8.0")
    implementation("androidx.activity:activity-compose:1.10.1")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.lifecycle:lifecycle-viewmodel-compose:2.9.0")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.0")
    implementation("androidx.documentfile:documentfile:1.0.1")
    implementation("androidx.media3:media3-exoplayer:1.7.1")
    implementation("androidx.media3:media3-datasource-okhttp:1.7.1")
    implementation("androidx.media3:media3-exoplayer-hls:1.7.1")
    implementation("androidx.media3:media3-exoplayer-dash:1.7.1")
    implementation("androidx.media3:media3-session:1.7.1")
    implementation("io.coil-kt:coil-compose:2.7.0")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    testImplementation("junit:junit:4.13.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation(platform("androidx.compose:compose-bom:2025.05.01"))
    androidTestImplementation("androidx.compose.ui:ui-test-junit4")
    debugImplementation("androidx.compose.ui:ui-test-manifest")
}
