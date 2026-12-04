import multiprocessing
import threading
import time
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.animation as animation
from queue import Empty  # Standard queue exception

# --- CONFIGURATION ---
NUM_POINTS = 100

def data_generator_thread(data_queue):
    """
    Running in a DAEMON THREAD within the MAIN PROCESS.
    Generates data and pushes it to the multiprocessing queue.
    """
    print("-> Data Generator Thread started")
    
    # Initialize base positions
    positions = np.random.rand(NUM_POINTS, 3)
    frame_count = 0

    while True:
        # 1. Simulate changing data
        frame_count += 0.1
        
        # Colors change over time (R, G, B)
        colors = np.abs(np.sin(positions + frame_count * 0.5))
        
        # Optionally move points slightly
        # positions += (np.random.rand(NUM_POINTS, 3) - 0.5) * 0.01

        # 2. Pack data to send
        # We send a tuple: (positions, colors)
        try:
            # If the queue is getting full, we can skip frames to prevent lag
            # (Optional check, but good for real-time streams)
            if data_queue.qsize() > 5:
                # Remove old data to keep stream fresh
                try:
                    data_queue.get_nowait()
                except Empty:
                    pass
            
            data_queue.put((positions, colors))
            
        except Exception as e:
            print(f"Error putting data: {e}")
        
        # Simulate data rate (e.g., 30 Hz)
        time.sleep(1/30)

def matplotlib_process(data_queue):
    """
    Running in a SEPARATE PROCESS.
    Owns the GUI loop and consumes data from the queue.
    """
    print("-> Matplotlib Process started")
    
    # 1. Setup Plot (MUST be done inside this process)
    fig = plt.figure()
    ax = fig.add_subplot(111, projection='3d')
    
    # Set fixed limits so axes don't jump around
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.set_zlim(0, 1)
    
    # Initialize scatter with dummy data
    dummy_pos = np.zeros((NUM_POINTS, 3))
    dummy_col = np.zeros((NUM_POINTS, 3))
    scat = ax.scatter(dummy_pos[:,0], dummy_pos[:,1], dummy_pos[:,2], c=dummy_col)

    # 2. Animation Update Function
    def update(frame):
        try:
            # Try to get the latest data from the queue
            # get_nowait() prevents the GUI from freezing if no data is ready
            data = data_queue.get_nowait()
            
            new_positions, new_colors = data
            
            # Update Colors
            scat.set_color(new_colors)
            
            # Update Positions
            # Matplotlib 3D scatter requires updating private attributes for position
            scat._offsets3d = (new_positions[:,0], new_positions[:,1], new_positions[:,2])
            
        except Empty:
            # No new data received this frame; do nothing
            pass
            
        return scat,

    # 3. Start Animation
    # interval=10 checks the queue every 10ms for new data
    ani = animation.FuncAnimation(fig, update, interval=10, blit=False)
    
    plt.title("Real-Time Data from Process 1")
    plt.show()

if __name__ == '__main__':
    # Guard needed for Windows multiprocessing
    
    # 1. Create the IPC Queue
    q = multiprocessing.Queue()

    # 2. Create the Matplotlib Process
    # We pass the queue so it can read from it
    vis_process = multiprocessing.Process(target=matplotlib_process, args=(q,))
    vis_process.start()

    # 3. Create the Data Generator Thread
    # We pass the same queue so it can write to it
    data_thread = threading.Thread(target=data_generator_thread, args=(q,))
    data_thread.daemon = True # Daemon ensures it dies when main script exits
    data_thread.start()

    # 4. Main Process Wait
    # We join the visualization process. This blocks the main script 
    # until the user closes the Matplotlib window.
    vis_process.join()
    
    print("Window closed. Exiting.")