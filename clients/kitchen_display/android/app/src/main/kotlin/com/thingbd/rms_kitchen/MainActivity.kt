package com.thingbd.rms_kitchen

import android.media.AudioManager
import android.media.ToneGenerator
import android.os.Bundle
import android.view.WindowManager
import io.flutter.embedding.android.FlutterActivity
import io.flutter.embedding.engine.FlutterEngine
import io.flutter.plugin.common.MethodChannel

class MainActivity : FlutterActivity() {
    private var tones: ToneGenerator? = null

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // a kitchen screen must not go dark in the middle of service
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    override fun configureFlutterEngine(flutterEngine: FlutterEngine) {
        super.configureFlutterEngine(flutterEngine)
        // Flutter's own alert sound plays only on desktops; this plays a beep for new tickets on Android
        MethodChannel(flutterEngine.dartExecutor.binaryMessenger, "thingbd/sound").setMethodCallHandler { call, result ->
            if (call.method == "beep") {
                try {
                    val t = tones ?: ToneGenerator(AudioManager.STREAM_NOTIFICATION, 100).also { tones = it }
                    t.startTone(ToneGenerator.TONE_PROP_BEEP2, 400)
                    result.success(true)
                } catch (e: RuntimeException) {
                    result.success(false) // no audio available: the ticket still shows
                }
            } else {
                result.notImplemented()
            }
        }
    }

    override fun onDestroy() {
        tones?.release()
        tones = null
        super.onDestroy()
    }
}
