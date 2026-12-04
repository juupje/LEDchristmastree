import threading
import numpy as np
import importlib
from abc import abstractmethod
from typing import List
import os

info = {
    "fade": {
        "name": "Fade",
        "description": "Slowly fade all leds into different colors around the color wheel."
    },
    "sweep_horiz": {
        "name": "Sweep Horizontal",
        "description": "Changes colors on a plane oriented parallel, and moving perpendicular to the Z-axis."
    },
    "sweep_vert": {
        "name": "Sweep Vertical",
        "description": "Changes colors on a plane oriented and moving perpendicular to the Z-axis."
    },
    "rotate": {
        "name": "Rotate",
        "description": "Changes colors on a plane rotating around the vertical axis."
    },
    "spiral": {
        "name": "Spiral",
        "description": "Changes colors inside a ball moving along a spiral."
    },
    "sphere": {
        "name": "Sphere",
        "description": "Changes colors on a sphere centered in the middle of the tree."
    },
    "snow": {
        "name": "Snow",
        "description": "Animates falling snowflakes over the surface of the tree."
    },
    "snake": {
        "name": "Snake",
        "description": "Multiple spiralling balls moving over the tree."
    },
    "disco": {
        "name": "Disco",
        "description": "Randomly change color!"
    },
    "music": {
        "name": "Music",
        "description": "Play some music (through spotify) and see the lights move!"
    },
    "disks": {
        "name": "Disks",
        "description": "Divide the tree into disks or stripes."
    },
    "geodesic": {
        "name": "Geodesic Crawl",
        "description": "Let a color wave crawl over the surface of the tree."
    },
    "camera": {
        "name": "Camera",
        "description": "Play animation based on video input."
    },
    "audio": {
        "name": "Audio",
        "description": "Play animation based on audio input."
    }
}
names = list(info.keys())

locations = None
animation_file = os.path.join(os.path.dirname(__file__), "locations.npy")
def get_locations():
    global locations
    if(locations is None):
        locations = np.load(animation_file)
    return locations

class AnimData:
    _instance = None
    def __new__(cls, *args, **kwargs):
        if not cls._instance:
            cls._instance = super(AnimData, cls).__new__(cls)
        return cls._instance

    def __init__(self, anim_file=animation_file, audio_enabled=False, video_enabled=False, **kwargs):
        global names, info, animation_file
        animation_file = anim_file
        self.names = names.copy()
        if not audio_enabled and "music" in self.names:
            self.names.remove("music")
        if not video_enabled and "camera" in self.names:
            pass#self.names.remove("camera")
        self.info = {k: v for k,v in info.items() if k in self.names}

    def get(self,name: str) -> type['Animation'] | None:
        if(name=="sweep_vert"):
            from . import sweep
            return sweep.Sweep_Vertical
        elif(name=="sweep_horiz"):
            from . import sweep
            return sweep.Sweep_Horizontal
        elif(name=="rotate"):
            from . import rotate
            return rotate.Rotate
        elif(name=="spiral"):
            from . import spiral
            return spiral.Spiral
        elif(name=="sphere"):
            from . import sphere
            return sphere.Sphere
        elif(name=="snow"):
            from . import snow
            return snow.Snow
        elif(name=="snake"):
            from . import snake
            return snake.Snake
        elif(name=="disco"):
            from . import disco
            return disco.Disco
        elif(name=="fade"):
            from . import fade
            return fade.Fade
        elif(name=="disks"):
            from . import disks
            return disks.Disks
        elif(name=="music"):
            from . import music
            return music.Music
        elif(name=="geodesic"):
            from . import geodesic
            importlib.reload(geodesic)
            return geodesic.Geodesic
        elif(name=="audio"):
            from . import audio
            importlib.reload(audio)
            return audio.Audio
        elif(name=="camera"):
            from . import video
            importlib.reload(video)
            return video.Video
        else:
            return None

class Animation(threading.Thread):
    instructions: dict = {}
    settings: List[str] = []
    
    def __init__(self):
        super(Animation, self).__init__()
        self.daemon = True
        self._is_setup = False
        self._stop_event = threading.Event()
    
    @abstractmethod
    def setup(self, **kwargs) -> dict: ...

    #should not be overriden
    def play(self,strip):
        print("Starting animation!")
        self.strip = strip
        self.start()
    
    def stop(self):
        print("Stopping animation...")
        self._stop_event.set()

    def run(self):
        pass