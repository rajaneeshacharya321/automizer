import java.io.File

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.plugin.compose")
}

val keys = File(System.getProperty("user.home"), ".automizer")     // signing key, outside the project
val revision = providers.exec { commandLine("git", "rev-list", "--count", "HEAD") }
    .standardOutput.asText.get().trim().toInt()                    // version goes up with every commit
val versionOffset = providers.gradleProperty("versionOffset").orNull?.toIntOrNull() ?: 1
val appVersion = revision + versionOffset

android {
    namespace = "com.rajaneesh.automizer"
    compileSdk = 37

    flavorDimensions += "edition"
    productFlavors {
        create("controller") {
            dimension = "edition"
            applicationId = "com.rajaneesh.automizer"
            buildConfigField("String", "APP_EDITION", "\"controller\"")
        }
        create("node") {
            dimension = "edition"
            applicationId = "com.rajaneesh.automizer.node"
            manifestPlaceholders["nodeName"] = "Node"   // the Node app's name
            buildConfigField("String", "APP_EDITION", "\"node\"")
        }
    }

    defaultConfig {
        applicationId = "com.rajaneesh.automizer"
        minSdk = 26
        targetSdk = 36
        versionCode = appVersion
        versionName = "1.$appVersion"
    }

    signingConfigs {
        create("release") {
            val pass = File(keys, "release.pass").takeIf { it.isFile }?.readText()?.trim()
            storeFile = File(keys, "release.jks")
            storePassword = pass
            keyAlias = "automizer"
            keyPassword = pass
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.getByName("release")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"))
        }
        // Same app ID and release key as production, but explicitly debuggable so
        // Android exposes Automizer in Developer options > Select debug app.
        // Keep this separate: ordinary users must continue receiving the safer release.
        create("debuggableRelease") {
            initWith(getByName("release"))
            isDebuggable = true
            isMinifyEnabled = false
            isShrinkResources = false
            signingConfig = signingConfigs.getByName("release")
        }
    }

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }
}

dependencies {
    implementation("dev.rikka.shizuku:api:13.1.5")
    implementation("dev.rikka.shizuku:provider:13.1.5")
    implementation(platform("androidx.compose:compose-bom:2026.02.01"))
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.activity:activity-compose:1.8.2")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.9.4")
    testImplementation("junit:junit:4.13.2")
}
