package org.acessibus.audio

import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.ToneGenerator
import android.media.audiofx.AcousticEchoCanceler
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.util.Base64
import expo.modules.kotlin.modules.Module
import expo.modules.kotlin.modules.ModuleDefinition
import java.util.concurrent.Executors

class PcmModule : Module() {
  private val playback = Executors.newSingleThreadExecutor()
  private val handler = Handler(Looper.getMainLooper())
  private var recorder: AudioRecord? = null
  private var capture: Thread? = null
  @Volatile private var recording = false
  @Volatile private var generation = 0
  @Volatile private var focused = false
  private var track: AudioTrack? = null
  private var tone: ToneGenerator? = null

  private val attributes = AudioAttributes.Builder()
    .setUsage(AudioAttributes.USAGE_MEDIA)
    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
    .build()
  private val manager get() = appContext.reactContext?.getSystemService(AudioManager::class.java)
  private val focusListener = AudioManager.OnAudioFocusChangeListener { change ->
    focused = change == AudioManager.AUDIOFOCUS_GAIN || change == AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK
    if (!focused) clearPlayback()
  }
  private val focus by lazy {
    AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
      .setAudioAttributes(attributes)
      .setOnAudioFocusChangeListener(focusListener, handler)
      .build()
  }
  private val releaseFocus = Runnable {
    if (Build.VERSION.SDK_INT >= 26) manager?.abandonAudioFocusRequest(focus)
    else manager?.abandonAudioFocus(focusListener)
    focused = false
  }

  override fun definition() = ModuleDefinition {
    Name("AcessiBusPcm")
    Events("pcm", "captureError")
    AsyncFunction("startCapture") { startCapture() }
    AsyncFunction("stopCapture") { stopCapture() }
    Function("play") { chunk: String -> play(chunk) }
    Function("clearPlayback") { clearPlayback() }
    Function("beep") { started: Boolean ->
      runCatching {
        val generator = tone ?: ToneGenerator(AudioManager.STREAM_MUSIC, 48).also { tone = it }
        generator.startTone(if (started) ToneGenerator.TONE_PROP_ACK else ToneGenerator.TONE_PROP_BEEP, 100)
      }
      Unit
    }
    OnDestroy {
      stopCapture()
      clearPlayback()
      playback.shutdown()
      tone?.release()
    }
  }

  @Synchronized
  private fun startCapture() {
    if (recording) return
    val bytes = AudioRecord.getMinBufferSize(16000, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
    check(bytes > 0) { "Captura PCM indisponível." }
    val input = AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, 16000,
      AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT, maxOf(bytes, 2560))
    val echo = runCatching {
      if (AcousticEchoCanceler.isAvailable()) AcousticEchoCanceler.create(input.audioSessionId)?.also {
        it.enabled = true
      } else null
    }.getOrNull()
    try {
      check(input.state == AudioRecord.STATE_INITIALIZED) { "Microfone indisponível." }
      input.startRecording()
      check(input.recordingState == AudioRecord.RECORDSTATE_RECORDING) { "Não foi possível gravar." }
    } catch (error: Exception) {
      echo?.release()
      input.release()
      throw error
    }
    recorder = input
    recording = true
    capture = Thread {
      val buffer = ByteArray(1280)
      try {
        while (recording) {
          val count = input.read(buffer, 0, buffer.size)
          if (count < 0) {
            if (recording) sendEvent("captureError", mapOf("message" to "O microfone foi interrompido."))
            break
          }
          if (count > 0 && recording) sendEvent("pcm", mapOf("data" to Base64.encodeToString(buffer, 0, count, Base64.NO_WRAP)))
        }
      } finally {
        echo?.release()
        input.release()
      }
    }.also { it.start() }
  }

  @Synchronized
  private fun stopCapture() {
    recording = false
    runCatching { recorder?.stop() }
    capture?.join()
    capture = null
    recorder = null
  }

  private fun play(chunk: String) {
    val expected = generation
    playback.execute {
      if (expected != generation) return@execute
      runCatching {
        handler.removeCallbacks(releaseFocus)
        if (!focused) {
          val result = if (Build.VERSION.SDK_INT >= 26) manager?.requestAudioFocus(focus)
            else manager?.requestAudioFocus(focusListener, AudioManager.STREAM_MUSIC,
              AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
          focused = result == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
        }
        if (!focused || expected != generation) return@runCatching
        val output = track ?: AudioTrack.Builder()
          .setAudioAttributes(attributes)
          .setAudioFormat(AudioFormat.Builder().setSampleRate(24000)
            .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).setEncoding(AudioFormat.ENCODING_PCM_16BIT).build())
          .setBufferSizeInBytes(maxOf(5760, AudioTrack.getMinBufferSize(24000,
            AudioFormat.CHANNEL_OUT_MONO, AudioFormat.ENCODING_PCM_16BIT)))
          .setTransferMode(AudioTrack.MODE_STREAM).build().also { track = it; it.play() }
        val data = Base64.decode(chunk, Base64.DEFAULT)
        output.write(data, 0, data.size, AudioTrack.WRITE_BLOCKING)
      }
      handler.postDelayed(releaseFocus, 450)
    }
  }

  @Synchronized
  private fun clearPlayback() {
    generation++
    playback.execute {
      track?.let {
        runCatching { it.pause(); it.flush() }
        it.release()
      }
      track = null
      handler.removeCallbacks(releaseFocus)
      handler.post(releaseFocus)
    }
  }
}
