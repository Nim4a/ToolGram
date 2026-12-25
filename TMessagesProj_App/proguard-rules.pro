# ToolGram + Music+ R8/ProGuard rules
# Music+ hooks and reflects into Telegram, Media3, AndroidX, exteraHook and Chaquopy by string name.
-dontobfuscate

-keep class org.telegram.ui.** { *; }
-keep class org.telegram.messenger.** { *; }
-keep class org.telegram.messenger.R { *; }
-keep class org.telegram.messenger.R$* { *; }
-keep class org.telegram.tgnet.** { *; }

-keep class org.toolgram.** { *; }
-keep class com.exteragram.** { *; }
-keep class com.chaquo.** { *; }
-keep class de.robv.android.xposed.** { *; }
-keep class org.lsposed.hiddenapibypass.** { *; }
-keep class com.bytedance.android.shadowhook.** { *; }
-keep class androidx.media3.** { *; }

-dontwarn de.robv.android.xposed.**
-dontwarn com.chaquo.**
-dontwarn org.lsposed.hiddenapibypass.**
-dontwarn com.bytedance.android.shadowhook.**
