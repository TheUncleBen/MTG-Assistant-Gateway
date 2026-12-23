import java.time.LocalDate
import java.util.Properties

plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

val versionFile = rootProject.file("../VERSION")
val versionNameFromFile = versionFile.readText().trim().lineSequence().first().trim()
val dated = Regex("""^(\d{4})\.(\d{2})\.(\d{2})(?:\.([1-9]\d?))?$""").find(versionNameFromFile)
    ?: error("VERSION must hold a date like 2026.12.24 or 2026.12.24.1, got '$versionNameFromFile'")
val (year, month, day) = dated.groupValues.subList(1, 4).map(String::toInt)
val sameDay = dated.groupValues[4].ifEmpty { "0" }.toInt()
LocalDate.of(year, month, day)
require(year in 2000..4099) { "VERSION's year must be 2000 to 4099 for versionCode" }
val versionCodeFromFile = ((year * 10_000 + month * 100 + day) - 20_000_000) * 100 + sameDay

val appLinksHost: String = (findProperty("appLinksHost") as String?)?.trim().orEmpty()

val updateRepo: String = ((findProperty("updateRepo") as String?) ?: "TheUncleBen/MTG-Assistant-Gateway").trim()
require(updateRepo.isEmpty() || Regex("^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$").matches(updateRepo)) {
    "updateRepo must be owner/name, got '$updateRepo'"
}

android {
    namespace = "local.mtgassistantgateway.app"
    compileSdk = 36

    defaultConfig {
        applicationId = file("application-id.txt").readText().trim()
        minSdk = 29
        targetSdk = 36
        versionCode = versionCodeFromFile
        versionName = versionNameFromFile
        buildConfigField("String", "UPDATE_REPO", "\"$updateRepo\"")
    }

    flavorDimensions += "links"
    productFlavors {
        create("plain") { dimension = "links" }
        create("applinks") {
            dimension = "links"
            manifestPlaceholders["appLinksHost"] = appLinksHost
        }
    }
    androidComponents {
        beforeVariants { variant ->
            if (variant.flavorName == "applinks" && appLinksHost.isEmpty()) {
                variant.enable = false
            }
        }
    }

    val env = System.getenv()
    val keystoreProps = rootProject.file("keystore.properties")
    signingConfigs {
        if (!env["RELEASE_KEYSTORE"].isNullOrBlank()) {
            create("release") {
                storeFile = File(env.getValue("RELEASE_KEYSTORE")).absoluteFile
                storePassword = env["RELEASE_STORE_PASS"]
                keyAlias = env["RELEASE_KEY_ALIAS"]
                keyPassword = env["RELEASE_KEY_PASS"] ?: env["RELEASE_STORE_PASS"]
            }
        } else if (keystoreProps.exists()) {
            create("release") {
                val props = Properties().apply { keystoreProps.inputStream().use { load(it) } }
                storeFile = rootProject.file(props.getProperty("storeFile"))
                storePassword = props.getProperty("storePassword")
                keyAlias = props.getProperty("keyAlias")
                keyPassword = props.getProperty("keyPassword")
            }
        }
    }

    buildTypes {
        release {
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
            signingConfigs.findByName("release")?.let { signingConfig = it }
        }
    }

    buildFeatures { buildConfig = true }

    sourceSets["main"].java.srcDirs("src/main/kotlin")
    sourceSets["test"].java.srcDirs("src/test/kotlin")

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    kotlinOptions { jvmTarget = "17" }

    lint {
        abortOnError = true
        textReport = true
    }
}

dependencies {
    implementation("androidx.activity:activity-ktx:1.13.0")
    implementation("androidx.browser:browser:1.10.0")
    implementation("androidx.camera:camera-core:1.6.2")
    implementation("androidx.camera:camera-camera2:1.6.2")
    implementation("androidx.camera:camera-lifecycle:1.6.2")
    implementation("androidx.camera:camera-view:1.6.2")
    implementation("androidx.swiperefreshlayout:swiperefreshlayout:1.1.0")
    implementation("androidx.window:window:1.5.1")
    implementation("androidx.window:window-java:1.5.1")
    testImplementation("junit:junit:4.13.2")
    testImplementation("org.json:json:20240303")
}
