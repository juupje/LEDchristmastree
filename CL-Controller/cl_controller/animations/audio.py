from collections import deque
from dataclasses import dataclass
from cl_controller.animations.animations import Animation, get_locations
import pyaudio
import numpy as np
from cl_controller.utils import Color
import time

# Configuration
CHUNK = 4096       
FORMAT = pyaudio.paInt16
CHANNELS = 2
RATE = 44100
FFT_SIZE = 4096
HOP_SIZE = 512
RENDER_INTERVAL = 1 / 30
BAND_COUNT = 18
MIN_FREQUENCY = 35
SPECTRUM_FLOOR_DB = -58
SPECTRUM_CEILING_DB = -22
DEVICE_INDEX = None  # Use default input device
MIN_BPM = 50
MAX_BPM = 200
ANALYSIS_RATE = RATE / HOP_SIZE

def visualize_terminal(fft_data):
    """ 
    A simple visualizer to simulate your LED strip.
    Splits the frequency into 'Low', 'Mid', 'High' bands.
    """
    # Magnitudes
    fft_mag = np.abs(fft_data)
    
    # Slice the array into bands (approximate indices for 44.1kHz)
    # Bass: 0-10, Mids: 10-100, Highs: 100-500
    bass = np.mean(fft_mag[0:10])
    mids = np.mean(fft_mag[10:100])
    highs = np.mean(fft_mag[100:500])
    
    # Scaling (You will likely need to tweak these dividers!)
    b_bar = '#' * int(bass / 100000)
    m_bar = '-' * int(mids / 100000)
    h_bar = '.' * int(highs / 100000)
    
    # Print with carriage return \r to stay on one line
    print(f"\r[BASS]: {b_bar[:20].ljust(20)} [MID]: {m_bar[:20].ljust(20)} [TREBLE]: {h_bar[:20].ljust(20)}", end="")
    #print(f"\r[BASS]: {bass} [MID]: {mids} [TREBLE]: {highs}", end="")
def anim_spectral_height(coords, volume, spectrum, t, beat_pulse=0.0):
    """
    Map low frequencies to the tree's base and high frequencies to its tip.
    """
    height = coords[:, 2]
    height_span = np.ptp(height)
    normalized_height = (height - np.min(height)) / height_span if height_span else np.zeros(len(coords))
    band_positions = np.linspace(0, 1, len(spectrum))
    intensity = np.clip(
        np.interp(normalized_height, band_positions, spectrum) + beat_pulse * 0.35,
        0,
        1,
    ) ** 0.8

    palette = np.array([
        [1.0, 0.10, 0.01],
        [1.0, 0.55, 0.02],
        [0.10, 0.90, 0.20],
        [0.05, 0.55, 1.0],
        [0.65, 0.10, 1.0],
    ])
    palette_positions = np.linspace(0, 1, len(palette))
    colors = np.column_stack([
        np.interp(normalized_height, palette_positions, palette[:, channel])
        for channel in range(3)
    ])
    return colors * intensity[:, np.newaxis]


def anim_core_pulse(coords, volume, spectrum, t, beat_pulse=0.0, beat_phase=None):
    """
    Send a warm pulse from the base to the tip, with its speed and brightness
    driven by the audio level.
    """
    height = coords[:, 2]
    height_span = np.ptp(height)
    normalized_height = (height - np.min(height)) / height_span if height_span else np.zeros(len(coords))
    wave_position = beat_phase if beat_phase is not None else (t * (0.25 + volume)) % 1
    distance = np.abs(normalized_height - wave_position)
    wave = np.exp(-0.5 * (distance / 0.11) ** 2)
    intensity = max(volume, beat_pulse * 0.7) * (0.03 + 0.97 * wave)
    colors = np.column_stack((intensity, intensity * 0.20, intensity * 0.025))
    return np.clip(colors, 0, 1)


def anim_3d_sparkle(coords, volume, spectrum, t, sparkle_levels=None, beat_pulse=0.0):
    """
    Show persistent, warm sparkles triggered by high frequencies.
    """
    colors = np.zeros((len(coords), 3))
    high_band_count = max(1, len(spectrum) // 3)
    high_level = float(np.max(spectrum[-high_band_count:]))
    bass_level = float(np.max(spectrum[:high_band_count]))
    colors[:] = np.array([0.04, 0.08, 0.18]) * bass_level

    if sparkle_levels is None:
        probability = min(0.10 * high_level**1.5 + beat_pulse * 0.12, 0.35)
        sparkle_levels = (np.random.random(len(coords)) < probability) * high_level
    colors += sparkle_levels[:, np.newaxis] * np.array([1.0, 0.72, 0.30])
    colors += beat_pulse * np.array([0.12, 0.09, 0.05])
    return np.clip(colors, 0, 1)


def smooth_audio_levels(current, previous, elapsed):
    attack_seconds = 0.08
    release_seconds = 0.45
    attack = 1 - np.exp(-elapsed / attack_seconds)
    release = 1 - np.exp(-elapsed / release_seconds)
    alpha = np.where(current > previous, attack, release)
    return previous + alpha * (current - previous)


@dataclass(frozen=True)
class BeatFeatures:
    onset: bool
    bpm: float | None
    phase: float | None
    confidence: float
    pulse: float


class BeatTracker:
    """Detect spectral onsets and estimate a rolling beat period and phase."""

    def __init__(self):
        self._flux_history = deque(maxlen=int(ANALYSIS_RATE * 2))
        self._onset_times = deque(maxlen=16)
        self._last_onset_time = float("-inf")
        self._last_tempo_update = float("-inf")
        self._period = None
        self._phase_anchor = None
        self._confidence = 0.0
        self._onset_flash = 0.0

    def update(self, flux, timestamp):
        if self._flux_history:
            history = np.asarray(self._flux_history)
            baseline = float(np.median(history))
            deviation = float(np.median(np.abs(history - baseline)))
        else:
            baseline = 0.0
            deviation = 0.0
        threshold = baseline + max(0.012, 2.5 * deviation)
        excess = max(0.0, flux - threshold)
        onset = excess > 0 and timestamp - self._last_onset_time >= 0.20
        strength = float(np.clip(excess * 14, 0, 1)) if onset else 0.0

        self._flux_history.append(flux)
        if onset:
            if timestamp - self._last_onset_time > 3:
                self._onset_times.clear()
                self._period = None
                self._phase_anchor = None
                self._confidence = 0.0
                self._last_tempo_update = float("-inf")
            self._last_onset_time = timestamp
            self._onset_times.append(timestamp)
            if self._period is None:
                self._phase_anchor = timestamp
            else:
                nearest_beat = round((timestamp - self._phase_anchor) / self._period)
                expected_time = self._phase_anchor + nearest_beat * self._period
                phase_error = timestamp - expected_time
                if abs(phase_error) < self._period * 0.25:
                    self._phase_anchor += phase_error * 0.15

        if timestamp - self._last_tempo_update >= 0.5:
            self._estimate_tempo()
            self._last_tempo_update = timestamp

        elapsed = HOP_SIZE / RATE
        self._onset_flash = max(strength, self._onset_flash * np.exp(-elapsed / 0.18))
        confidence = self._confidence * np.exp(
            -max(0.0, timestamp - self._last_onset_time) / 2.5
        )
        phase = None
        predicted_pulse = 0.0
        bpm = None
        if (
            self._period is not None
            and self._phase_anchor is not None
            and confidence >= 0.35
        ):
            phase = ((timestamp - self._phase_anchor) / self._period) % 1
            bpm = 60 / self._period
            phase_distance = min(phase, 1 - phase) * self._period
            predicted_pulse = confidence * np.exp(-0.5 * (phase_distance / 0.055) ** 2)

        return BeatFeatures(
            onset=onset,
            bpm=bpm,
            phase=phase,
            confidence=float(confidence),
            pulse=float(max(self._onset_flash, predicted_pulse)),
        )

    def _estimate_tempo(self):
        if (
            len(self._onset_times) < 6
            or self._onset_times[-1] - self._onset_times[0] < 3
        ):
            return

        onset_times = np.asarray(self._onset_times)
        relative_times = onset_times - onset_times[0]
        minimum_period = 60 / MAX_BPM
        maximum_period = 60 / MIN_BPM
        candidates = np.arange(minimum_period, maximum_period + 0.0025, 0.0025)
        periods = candidates[:, np.newaxis]
        phase_error = np.abs(
            (relative_times[np.newaxis, :] + periods / 2) % periods - periods / 2
        )
        tolerance = np.maximum(0.035, candidates * 0.07)[:, np.newaxis]
        scores = np.mean(np.clip(1 - phase_error / tolerance, 0, 1), axis=1)
        best_score = float(np.max(scores))
        if best_score < 0.70:
            self._confidence *= 0.8
            return
        competitive = candidates[scores >= best_score * 0.80]
        if self._period is None:
            # Prefer the slower interpretation when half/double tempos both fit.
            selected_period = float(np.max(competitive))
        else:
            selected_period = float(
                competitive[np.argmin(np.abs(competitive - self._period))]
            )

        if self._period is None:
            self._period = selected_period
        else:
            self._period = self._period * 0.8 + selected_period * 0.2
        self._confidence = self._confidence * 0.75 + best_score * 0.25


class AudioEngine:
    """Handles audio capture and processing (FFT/Volume)."""

    def __init__(self):
        self.p = pyaudio.PyAudio()
        self.stream = self.p.open(format=FORMAT,
                                  channels=CHANNELS,
                                  rate=RATE,
                                  input=True,
                                  input_device_index=DEVICE_INDEX,
                                  frames_per_buffer=HOP_SIZE)
        self._closed = False
        self._audio_buffer = np.zeros(FFT_SIZE, dtype=np.float32)
        self._buffer_ready = False
        self._window = np.hanning(FFT_SIZE)
        self._frequencies = np.fft.rfftfreq(FFT_SIZE, d=1 / RATE)
        self._band_edges = np.geomspace(MIN_FREQUENCY, RATE / 2, BAND_COUNT + 1)
        self._band_masks = [
            (self._frequencies >= low) & (self._frequencies < high)
            for low, high in zip(self._band_edges[:-1], self._band_edges[1:])
        ]
        self._flux_weights = np.ones(BAND_COUNT)
        self._flux_weights[:6] = 2.5
        self._flux_weights /= np.sum(self._flux_weights)
        self._previous_spectrum = None

    def get_audio_features(self):
        """Return normalized volume, log bands, and weighted spectral flux."""
        read_size = FFT_SIZE if not self._buffer_ready else HOP_SIZE
        data = self.stream.read(read_size, exception_on_overflow=False)
        stereo = np.frombuffer(data, dtype=np.int16).reshape(-1, CHANNELS)
        audio_data = stereo.astype(np.float32).mean(axis=1) / 32768
        if not self._buffer_ready:
            self._audio_buffer[:] = audio_data[-FFT_SIZE:]
            self._buffer_ready = True
        else:
            self._audio_buffer[:-HOP_SIZE] = self._audio_buffer[HOP_SIZE:]
            self._audio_buffer[-HOP_SIZE:] = audio_data

        rms = float(np.sqrt(np.mean(self._audio_buffer**2)))
        volume_db = 20 * np.log10(rms + 1e-6)
        volume = float(np.clip((volume_db + 50) / 35, 0, 1))

        windowed = (self._audio_buffer - np.mean(self._audio_buffer)) * self._window
        magnitudes = np.abs(np.fft.rfft(windowed)) * (2 / np.sum(self._window))
        band_levels = np.array([
            np.max(magnitudes[mask]) if np.any(mask) else 0
            for mask in self._band_masks
        ])
        band_db = 20 * np.log10(band_levels + 1e-6)
        spectrum = np.clip(
            (band_db - SPECTRUM_FLOOR_DB) /
            (SPECTRUM_CEILING_DB - SPECTRUM_FLOOR_DB),
            0,
            1,
        ) ** 1.2
        if self._previous_spectrum is None:
            flux = 0.0
        else:
            flux = float(np.dot(np.maximum(spectrum - self._previous_spectrum, 0), self._flux_weights))
        self._previous_spectrum = spectrum
        return volume, spectrum, flux

    def close(self):
        if not self._closed:
            self.stream.stop_stream()
            self.stream.close()
            self.p.terminate()
            self._closed = True


class Audio(Animation):
    instructions = {
        "brightness": {
            "type": "int",
            "min": 1,
            "max": 255,
            "default": 255,
        },
        "mode": {
            "type": "list",
            "options": ["spectral height", "core pulse", "3d sparkle"],
            "default": "spectral height",
        }
    }
    settings = list(instructions.keys())

    def setup(self, **kwargs):
        self.coords = np.array(get_locations())
        self.num_leds = len(self.coords)
        self.mode = kwargs.get("mode", "spectral height")
        self.brightness = kwargs.get("brightness", 255)

        match(self.mode):
            case "spectral height":
                self.renderer = anim_spectral_height
            case "core pulse":
                self.renderer = anim_core_pulse
            case "3d sparkle":
                self.renderer = anim_3d_sparkle
            case _:
                print("Invalid mode!")
                return {"success": False, "message": "Invalid mode"}
        self.engine = AudioEngine()
        self._smoothed_spectrum = np.zeros(BAND_COUNT)
        self._smoothed_volume = 0.0
        self.beat_tracker = BeatTracker()
        self._sparkle_levels = np.zeros(self.num_leds)
        self._is_setup = True
        return {"success": True}

    def run(self):
        if not self._is_setup:
            print("Not setup!")
            return
        start_time = time.monotonic()
        previous_frame_time = start_time
        next_status_time = start_time
        next_render_time = start_time
        try:
            while not self._stop_event.is_set():
                volume, spectrum, flux = self.engine.get_audio_features()
                now = time.monotonic()
                elapsed = now - previous_frame_time
                previous_frame_time = now
                beat = self.beat_tracker.update(flux, now)
                self._smoothed_spectrum = smooth_audio_levels(
                    spectrum,
                    self._smoothed_spectrum,
                    elapsed,
                )
                self._smoothed_volume = float(smooth_audio_levels(
                    volume,
                    self._smoothed_volume,
                    elapsed,
                ))

                if now >= next_status_time:
                    print(f"\rVolume: {volume:.3f}", end="", flush=True)
                    next_status_time = now + 1

                if now < next_render_time:
                    continue
                next_render_time = now + RENDER_INTERVAL

                render_time = now - start_time
                if self.mode == "3d sparkle":
                    high_band_count = max(1, BAND_COUNT // 3)
                    high_level = float(np.max(self._smoothed_spectrum[-high_band_count:]))
                    probability = min(0.10 * high_level**1.5 + beat.pulse * 0.12, 0.35)
                    new_sparkles = (
                        np.random.random(self.num_leds) < probability
                    ) * max(high_level, beat.pulse * 0.5)
                    self._sparkle_levels = np.maximum(
                        self._sparkle_levels * np.exp(-elapsed / 0.45),
                        new_sparkles,
                    )
                    rgb_values = anim_3d_sparkle(
                        self.coords,
                        self._smoothed_volume,
                        self._smoothed_spectrum,
                        render_time,
                        self._sparkle_levels,
                        beat.pulse,
                    )
                elif self.mode == "core pulse":
                    rgb_values = anim_core_pulse(
                        self.coords,
                        self._smoothed_volume,
                        self._smoothed_spectrum,
                        render_time,
                        beat.pulse,
                        beat.phase,
                    )
                else:
                    rgb_values = anim_spectral_height(
                        self.coords,
                        self._smoothed_volume,
                        self._smoothed_spectrum,
                        render_time,
                        beat.pulse,
                    )
                rgb_values = rgb_values * self.brightness
                for i in range(self.num_leds):
                    r, g, b = rgb_values[i]
                    self.strip.setPixelColor(i, Color(int(r), int(g), int(b)))
                self.strip.show()
        finally:
            self.engine.close()

    def stop(self):
        super().stop()
        if self._is_setup and not self.is_alive():
            self.engine.close()

def main():
    p = pyaudio.PyAudio()
    
    # Open the DEFAULT input device (no index needed)
    try:
        stream = p.open(format=FORMAT,
                        channels=CHANNELS,
                        rate=RATE,
                        input=True,
                        frames_per_buffer=CHUNK)
    except OSError as e:
        print("Error: Could not open default input. ensure PulseAudio is running.")
        return

    print("Listening... (Go to PulseAudio Volume Control to route audio!)")

    try:
        while True:
            # Read binary data
            data = stream.read(CHUNK, exception_on_overflow=False)
            
            # Convert to integers
            data_int = np.frombuffer(data, dtype=np.int16)
            
            # FFT
            fft_data = np.fft.rfft(data_int)
            
            visualize_terminal(fft_data)
            
    except KeyboardInterrupt:
        print("\nStopping...")
        stream.stop_stream()
        stream.close()
        p.terminate()

if __name__ == "__main__":
    main()