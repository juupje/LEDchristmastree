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
def anim_spectral_height(coords, volume, spectrum, t):
    """
    Maps low frequencies to the bottom of the tree (low Y/Z)
    and high frequencies to the top.
    """
    colors = np.zeros((len(coords), 3))
    
    # Normalize Z coordinates to 0-1 range for mapping
    z_coords = coords[:, 2] 
    min_z, max_z = np.min(z_coords), np.max(z_coords)
    norm_z = (z_coords - min_z) / (max_z - min_z + 0.001)
    
    # Map Spectrum to Z-height
    # We have len(spectrum) bins. We want to find which bin matches the LED's height.
    fft_len = len(spectrum)
    
    for i, z in enumerate(norm_z):
        # Find corresponding frequency index for this height
        # We focus on the lower half of the spectrum (bass/mids) as it's more active
        freq_idx = int(z * (fft_len * 0.5)) 
        intensity = spectrum[freq_idx] / 3.0 # Scaling factor
        
        # Color Map: Bottom (Bass) = Red, Top (Treble) = Blue
        colors[i] = [intensity, 0, 1.0 - z] 
        
    return np.clip(colors, 0, 1)


def anim_core_pulse(coords, volume, spectrum, t):
    """
    The tree pulses from the center outwards based on Volume.
    """
    colors = np.zeros((len(coords), 3))
    
    # Calculate distance from center (0,0,0) assuming tree is centered
    # Adjust center point if your coords are different
    center = np.mean(coords, axis=0)
    distances = np.linalg.norm(coords - center, axis=1)
    max_dist = np.max(distances)
    
    # Create a "wave" based on time and volume
    wave_pos = (t * 2) % max_dist
    
    for i, d in enumerate(distances):
        # Check if the wave is passing this LED
        dist_diff = abs(d - wave_pos)
        
        if dist_diff < 0.5: # Width of the wave
             # Brightness based on volume
            brightness = volume * (1 - dist_diff)
            colors[i] = [0, brightness, 0] # Green pulse
            
    return np.clip(colors, 0, 1)


def anim_3d_sparkle(coords, volume, spectrum, t):
    """
    Random sparkles that get more intense with High Frequencies (Hi-hats/Snares).
    """
    colors = np.zeros((len(coords), 3))
    
    # Get high frequency average
    high_freq_avg = np.mean(spectrum[-100:])
    
    # Probability of lighting up depends on high freq intensity
    prob = high_freq_avg * 0.05
    
    random_mask = np.random.rand(len(coords)) < prob
    
    colors[random_mask] = [1, 1, 1] # White sparkles
    
    # Decay factor (simulated persistence) would happen in the main loop
    # For now, just return instantaneous sparkles
    return colors


class AudioEngine:
    """Handles audio capture and processing (FFT/Volume)."""
    def __init__(self):
        self.p = pyaudio.PyAudio()
        self.stream = self.p.open(format=FORMAT,
                                  channels=CHANNELS,
                                  rate=RATE,
                                  input=True,
                                  frames_per_buffer=CHUNK)
        
    def get_audio_features(self):
        """Reads stream and returns (volume, frequency_spectrum)."""
        try:
            data = self.stream.read(CHUNK, exception_on_overflow=False)
            # Convert raw bytes to integers
            audio_data = np.frombuffer(data, dtype=np.int16)
            # 1. Calculate Volume (RMS) and normalize roughly 0-1
            volume = np.sqrt(np.mean(audio_data**2)) / 10000.0
            print(volume)
            # 2. Calculate Spectrum (FFT)
            # We use rfft to get the positive frequency components
            fft_data = np.abs(np.fft.rfft(audio_data))
            
            # Normalize FFT data (log scale usually looks better for audio)
            fft_data = np.log10(fft_data + 1)
            
            return volume, fft_data
        except IOError:
            return 0, np.zeros(CHUNK//2 + 1)

    def close(self):
        self.stream.stop_stream()
        self.stream.close()
        self.p.terminate()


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
        self.num_leds = len(get_locations())    
        self.engine = AudioEngine()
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
        self._is_setup = True
        return {"success": True}

    def run(self):
        if not self._is_setup:
            print("Not setup!")
            return
        start_time = time.time()
        while not self._stop_event.is_set():
            vol, spectrum = self.engine.get_audio_features()
            rgb_values = self.renderer(self.coords, vol, spectrum, time.time() - start_time)*self.brightness
            for i in range(self.num_leds):
                r, g, b = rgb_values[i]
                self.strip.setPixelColor(i, Color(int(r), int(g), int(b)))
            self.strip.show()
            self._stop_event.wait(1./60)  # 60 FPS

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