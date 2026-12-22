package com.natyaarts.mobile

import android.content.ComponentName
import android.content.pm.PackageManager
import com.facebook.react.bridge.Promise
import com.facebook.react.bridge.ReactApplicationContext
import com.facebook.react.bridge.ReactContextBaseJavaModule
import com.facebook.react.bridge.ReactMethod

/**
 * Switches the launcher icon by enabling one <activity-alias> (.Icon<Name>) and disabling the rest.
 * Every alias in ICONS must exist in AndroidManifest.xml.
 */
class AppIconModule(reactContext: ReactApplicationContext) : ReactContextBaseJavaModule(reactContext) {

    companion object {
        // Keep in sync with `namespace` in android/app/build.gradle (alias class names resolve against it,
        // not against applicationId).
        private const val NAMESPACE = "com.natyaarts.mobile"
        private const val DEFAULT_ICON = "Default"
        private val ICONS = listOf("Default", "Christmas")
    }

    override fun getName(): String = "AppIcon"

    private fun component(name: String): ComponentName =
        ComponentName(reactApplicationContext.packageName, "$NAMESPACE.Icon$name")

    private fun isEnabled(pm: PackageManager, name: String): Boolean {
        return when (pm.getComponentEnabledSetting(component(name))) {
            PackageManager.COMPONENT_ENABLED_STATE_ENABLED -> true
            // DEFAULT = the manifest value: only .IconDefault is enabled="true" there
            PackageManager.COMPONENT_ENABLED_STATE_DEFAULT -> name == DEFAULT_ICON
            else -> false
        }
    }

    @ReactMethod
    fun getIcon(promise: Promise) {
        try {
            val pm = reactApplicationContext.packageManager
            promise.resolve(ICONS.firstOrNull { isEnabled(pm, it) } ?: DEFAULT_ICON)
        } catch (e: Exception) {
            promise.resolve(DEFAULT_ICON)
        }
    }

    @ReactMethod
    fun setIcon(name: String, promise: Promise) {
        if (name !in ICONS) {
            promise.reject("APP_ICON_UNKNOWN", "Unknown app icon: $name")
            return
        }
        try {
            val pm = reactApplicationContext.packageManager
            // Enable the target first so there is never a moment with no launcher entry.
            pm.setComponentEnabledSetting(
                component(name),
                PackageManager.COMPONENT_ENABLED_STATE_ENABLED,
                PackageManager.DONT_KILL_APP
            )
            for (other in ICONS) {
                if (other == name) continue
                pm.setComponentEnabledSetting(
                    component(other),
                    PackageManager.COMPONENT_ENABLED_STATE_DISABLED,
                    PackageManager.DONT_KILL_APP
                )
            }
            promise.resolve(name)
        } catch (e: Exception) {
            promise.reject("APP_ICON_ERROR", e.message, e)
        }
    }
}
