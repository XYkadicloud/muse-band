plugins {
    id("com.android.application")
    id("com.chaquo.python")
    id("org.jetbrains.kotlin.plugin.compose")
}

// 两端同签名：Vela RPK 与 Android APK 共用同一张证书。
// 密钥材料只通过环境变量/CI secrets 注入，绝不写进仓库。
val museKeystorePath: String? = System.getenv("MUSE_KEYSTORE_PATH")?.takeIf { it.isNotBlank() }
val museKeystorePassword: String? = System.getenv("MUSE_KEYSTORE_PASSWORD")
val museKeyAlias: String = System.getenv("MUSE_KEY_ALIAS")?.takeIf { it.isNotBlank() } ?: "museband"
val museKeyPassword: String? = System.getenv("MUSE_KEY_PASSWORD") ?: museKeystorePassword
val requireMuseSigning: Boolean = System.getenv("REQUIRE_MUSE_SIGNING") == "1"

android {
    namespace = "com.museband.app"
    // Miuix 0.9.5-rc08 的 AAR 元数据要求 compileSdk >= 37 且 minorApiLevel >= 2
    compileSdk {
        version = release(37) {
            minorApiLevel = 2
        }
    }
    buildToolsVersion = "37.0.0"

    defaultConfig {
        applicationId = "com.museband.app"
        minSdk = 27
        targetSdk = 37
        versionCode = 1
        versionName = "1.0.0"

        ndk {
            // Chaquopy 要求显式声明 ABI；arm64-v8a 供真机，x86_64 供模拟器
            abiFilters += listOf("arm64-v8a", "x86_64")
        }
    }

    signingConfigs {
        if (museKeystorePath != null) {
            create("muse") {
                val kf = file(museKeystorePath)
                if (!kf.exists()) {
                    throw org.gradle.api.GradleException("MUSE_KEYSTORE_PATH 指向的文件不存在")
                }
                storeFile = kf
                storeType = "PKCS12"
                storePassword = museKeystorePassword
                keyAlias = museKeyAlias
                keyPassword = museKeyPassword
            }
        }
    }

    buildTypes {
        debug {
            if (museKeystorePath != null) {
                signingConfig = signingConfigs.getByName("muse")
            } else if (requireMuseSigning) {
                throw org.gradle.api.GradleException("REQUIRE_MUSE_SIGNING=1 但未提供 MUSE_KEYSTORE_PATH")
            }
        }
        release {
            isMinifyEnabled = false
            if (museKeystorePath != null) {
                signingConfig = signingConfigs.getByName("muse")
            } else if (requireMuseSigning) {
                throw org.gradle.api.GradleException("REQUIRE_MUSE_SIGNING=1 但未提供 MUSE_KEYSTORE_PATH")
            }
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
    }

    packaging {
        resources {
            excludes += setOf(
                "META-INF/AL2.0",
                "META-INF/LGPL2.1",
                "META-INF/DEPENDENCIES",
                "META-INF/LICENSE*",
                "META-INF/NOTICE*",
            )
        }
    }

    testOptions {
        unitTests {
            isIncludeAndroidResources = true
            all {
                it.jvmArgs(
                    "--add-opens=java.base/java.lang=ALL-UNNAMED",
                    "--add-opens=java.base/java.util=ALL-UNNAMED",
                )
                it.systemProperty(
                    "muse.screenshot.dir",
                    project.layout.buildDirectory.dir("outputs/screenshots").get().asFile.absolutePath,
                )
            }
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

chaquopy {
    defaultConfig {
        // CI 用 actions/setup-python 安装同小版本 3.12，供 pip 构建使用
        version = "3.12"
        pip {
            // cryptography 的 Android wheel 在 Chaquopy 仓库最高到 42.0.8（cp312 android_24 arm64-v8a/x86_64）
            // 不要放开版本，否则 pip 会选中 PyPI 最新版且无 Android wheel，触发源码编译失败
            install("cryptography==42.0.8")
            install("websockets")
            // 上游 musegadget SDK 需要可读的系统 CA 包（Android 上由 certifi 提供 PEM）
            install("certifi")
        }
    }
    sourceSets {
        getByName("main") {
            // 后端子代理负责在该目录落盘 muse_sync/（Kotlin 侧不修改其内容）
            setSrcDirs(listOf("src/main/python"))
        }
    }
}

dependencies {
    implementation("top.yukonga.miuix.kmp:miuix-ui-android:0.9.5-rc08")
    implementation("top.yukonga.miuix.kmp:miuix-preference-android:0.9.5-rc08")
    implementation("androidx.activity:activity-compose:1.13.1")
    implementation("androidx.core:core-ktx:1.19.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.18.1")
    testImplementation("org.jetbrains.compose.ui:ui-test-junit4-android:1.13.0")
    testImplementation("androidx.test:core:1.7.0")
    debugImplementation("androidx.compose.ui:ui-test-manifest:1.13.0")
}
