from typing import Tuple, List
from .PixelStrip import PixelStrip
from cl_controller.utils import color_to_rgb
from multiprocessing import Process, Queue, Manager
from queue import Empty, Full
import numpy as np
import logging
from threading import Lock

class TreeVis:
    def __init__(self, pixels: PixelStrip, locations: List[Tuple[int, int, int]]):
        self.pixels = pixels
        self.locations = locations
        self.lock = Lock()
        
        manager = Manager()
        # Inter-process queue that holds at most one latest state
        self._queue = manager.Queue(maxsize=1)


        # Start visualiser in a separate process (matplotlib will run in that process's main thread)
        self._proc = Process(target=visualizer_process, args=(self._queue, self.locations), daemon=True)
        self._proc.start()

        # Intercept PixelStrip.show to push new states into the visualizer
        self.pixels.add_show_callback(self.update_visualization)

    def update_visualization(self, leds: List[int]):
        # Non-blocking: try to put the latest state, if full drop the old and replace
        leds = [int(x) for x in leds]
        with self.lock:
            try:
                self._queue.put_nowait(leds)
            except Full:
                try:
                    _ = self._queue.get_nowait()  # Discard the old state
                except Empty:
                    pass
                try:
                    self._queue.put_nowait(leds)
                except Exception as e:
                    print("TreeVis: queue put_nowait failed:", repr(e), type(e))

def visualizer_process(q: Queue, locations: np.ndarray):
    try:
        logging.basicConfig(level=logging.ERROR)
        import matplotlib.pyplot as plt
        from matplotlib import animation
    except Exception:
        print("TreeVis: matplotlib not available in visualizer process, exiting")
        return

    fig = plt.figure(figsize=(6, 8))
    ax = fig.add_subplot(111, projection="3d")

    xs = locations[:, 0]
    ys = locations[:, 1]
    zs = locations[:, 2]

    init_colors = [[0, 0, 0] for _ in locations]
    scat = ax.scatter(xs, ys, zs, c=init_colors, s=80, depthshade=True)  # type: ignore

    ax.set_xlabel("X")
    ax.set_ylabel("Y")
    ax.set_zlabel("Z (height)")
    margin = 1
    ax.set_xlim(min(xs, default=0) - margin, max(xs, default=0) + margin)
    ax.set_ylim(min(ys, default=0) - margin, max(ys, default=0) + margin)
    ax.set_zlim(min(zs, default=0) - margin, max(zs, default=0) + margin)
    ax.view_init(elev=2, azim=-60)

    last_displayed = {"val": None}

    def update(frame):
        latest = None
        # Drain the queue to get the most recent state
        while True:
            try:
                latest = q.get_nowait()
            except Empty:
                break
        
        if latest is None:
            return scat,
        if latest != last_displayed["val"]:
            try:
                colors = [[c / 255 for c in color_to_rgb(led)] for led in latest]
            except Exception:
                colors = [[0, 0, 0] for _ in locations]

            scat.set_facecolor(colors)  # type: ignore
            scat.set_edgecolor(colors)  # type: ignore

            last_displayed["val"] = latest

        return scat,
    ani = animation.FuncAnimation(fig, update, interval=1./30*1000, blit=False)
    plt.show()