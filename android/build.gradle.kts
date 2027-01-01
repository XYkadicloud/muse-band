// 根构建脚本：版本组合与 Miuix 0.9.5-rc08 自身构建链保持一致（AGP 9.5.3 + Kotlin 2.5.0 + Gradle 9.9.4）
plugins {
    id("com.android.application") version "9.5.3" apply false
    id("com.chaquo.python") version "17.2.0" apply false
    id("org.jetbrains.kotlin.plugin.compose") version "2.5.0" apply false
}
