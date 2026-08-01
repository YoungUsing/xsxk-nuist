import com.android.build.api.dsl.ApplicationExtension
import org.jetbrains.compose.desktop.application.dsl.TargetFormat

plugins {
    alias(libs.plugins.kotlinMultiplatform)
    alias(libs.plugins.kotlinSerialization)
    alias(libs.plugins.composeMultiplatform)
    alias(libs.plugins.composeCompiler)
    alias(libs.plugins.sqldelight)
}

val androidSdkAvailable = sequenceOf("ANDROID_HOME", "ANDROID_SDK_ROOT")
    .mapNotNull(System::getenv)
    .any { file(it).isDirectory }
val androidEnabled = providers.gradleProperty("enableAndroid")
    .orNull
    ?.toBooleanStrictOrNull()
    ?: androidSdkAvailable

if (androidEnabled) {
    apply(plugin = "com.android.application")
}

kotlin {
    if (androidEnabled) {
        androidTarget {
            compilations.all {
                kotlinOptions.jvmTarget = "17"
            }
        }
    }

    jvm("desktop")

    sourceSets {
        commonMain.dependencies {
            implementation(compose.runtime)
            implementation(compose.foundation)
            implementation(compose.material3)
            implementation(compose.materialIconsExtended)
            implementation(compose.ui)
            implementation(compose.components.resources)
            implementation(libs.kotlinx.coroutines.core)
            implementation(libs.kotlinx.serialization.json)
            implementation(libs.kotlinx.datetime)
            implementation(libs.ktor.client.core)
            implementation(libs.ktor.client.content.negotiation)
            implementation(libs.ktor.client.websockets)
            implementation(libs.ktor.serialization.json)
            implementation(libs.sqldelight.runtime)
        }
        commonTest.dependencies {
            implementation(libs.kotlin.test)
            implementation(libs.kotlinx.coroutines.test)
        }
        val desktopMain by getting {
            dependencies {
                implementation(compose.desktop.currentOs)
                implementation(libs.ktor.client.cio)
                implementation(libs.sqldelight.sqlite.driver)
                implementation(libs.jna.platform)
            }
        }
        if (androidEnabled) {
            named("androidMain") {
                dependencies {
                    implementation(libs.androidx.activity.compose)
                    implementation(libs.ktor.client.okhttp)
                    implementation(libs.sqldelight.android.driver)
                }
            }
        }
    }
}

sqldelight {
    databases {
        create("AppDatabase") {
            packageName.set("cn.edu.nuist.xsxk.data.local")
            schemaOutputDirectory.set(file("src/commonMain/sqldelight/databases"))
            verifyMigrations.set(true)
        }
    }
}

if (androidEnabled) {
    extensions.configure<ApplicationExtension> {
        namespace = "cn.edu.nuist.xsxk"
        compileSdk = 35
        buildToolsVersion = "35.0.0"

        defaultConfig {
            applicationId = "cn.edu.nuist.xsxk"
            minSdk = 26
            targetSdk = 35
            versionCode = 1
            versionName = "0.2.0-kmp"
        }

        compileOptions {
            sourceCompatibility = JavaVersion.VERSION_17
            targetCompatibility = JavaVersion.VERSION_17
        }

        packaging.resources.excludes += "/META-INF/{AL2.0,LGPL2.1}"
    }
}

compose.desktop {
    application {
        mainClass = "cn.edu.nuist.xsxk.MainKt"
        nativeDistributions {
            targetFormats(TargetFormat.Dmg, TargetFormat.Msi, TargetFormat.Deb)
            packageName = "xsxk-nuist"
            packageVersion = "1.0.0"
        }
    }
}
