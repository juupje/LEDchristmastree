from pathlib import Path
import subprocess
import sys
import signal
import threading
import time

import numpy as np
from flask import Response, jsonify, render_template, request


ROOT = Path(__file__).resolve().parents[2]
CAPTURE_SCRIPT = ROOT / "loc_calibration_step.py"
REGRESSION_SCRIPT = ROOT / "loc_regression.py"
LOCATION_DIR = ROOT / "locations"
RESULT_FILE = ROOT / "locations.npy"
ANIMATION_LOCATIONS = Path(__file__).resolve().parent / "animations" / "locations.npy"
ANGLES = tuple(range(0, 360, 45))


def register_calibration_routes(app, led_util):
    state_lock = threading.Lock()
    state = {
        "status": "idle",
        "operation": None,
        "angle": None,
        "message": "Ready to calibrate",
        "error": None,
        "output": "",
    }

    def completed_angles():
        return [angle for angle in ANGLES if (LOCATION_DIR / f"locations_{angle}.npy").is_file()]

    def read_coordinates():
        source = RESULT_FILE if RESULT_FILE.is_file() else ANIMATION_LOCATIONS
        if not source.is_file():
            return None
        coordinates = np.asarray(np.load(source), dtype=float)
        if coordinates.ndim != 2 or coordinates.shape[1] != 3:
            raise ValueError("The coordinate file must have three columns (x, y, z).")
        return coordinates

    def save_coordinates(coordinates):
        RESULT_FILE.parent.mkdir(parents=True, exist_ok=True)
        ANIMATION_LOCATIONS.parent.mkdir(parents=True, exist_ok=True)
        np.save(RESULT_FILE, coordinates)
        np.save(ANIMATION_LOCATIONS, coordinates)
        try:
            from cl_controller.animations import animations
            animations.locations = coordinates
            animations.animation_file = str(ANIMATION_LOCATIONS)
        except Exception:
            app.logger.exception("Could not refresh the animation location cache")

    def run_command(operation, command, angle=None):
        with state_lock:
            state.update(status="running", operation=operation, angle=angle, message="Starting", error=None, output="")
        try:
            process = subprocess.Popen(
                command,
                cwd=ROOT,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            output_lines = []
            if process.stdout is not None:
                for line in process.stdout:
                    output_lines.append(line.rstrip())
                    with state_lock:
                        state["message"] = line.strip() or state["message"]
                        state["output"] = "\n".join(output_lines[-30:])
            return_code = process.wait()
            if return_code != 0:
                if return_code < 0:
                    signal_name = signal.Signals(-return_code).name
                    details = "\n".join(output_lines[-8:]) or f"Process was killed by {signal_name} ({return_code})"
                    if return_code == -signal.SIGKILL:
                        details += ". SIGKILL may come from the OOM killer; check `journalctl -k` for an out-of-memory event."
                else:
                    details = "\n".join(output_lines[-8:]) or f"Process exited with code {return_code}"
                raise RuntimeError(details)
            if operation == "regression":
                coordinates = read_coordinates()
                if coordinates is None:
                    raise RuntimeError("Regression finished without producing locations.npy")
                save_coordinates(coordinates)
            with state_lock:
                state.update(status="complete", message="Capture complete" if operation == "capture" else "Regression complete", error=None)
        except Exception as error:
            app.logger.exception("Calibration %s failed", operation)
            with state_lock:
                state.update(status="error", message="Calibration failed", error=str(error))

    def launch(operation, command, angle=None):
        with state_lock:
            if state["status"] == "running":
                return False
            state.update(status="running", operation=operation, angle=angle, message="Starting", error=None, output="")
        worker = threading.Thread(target=run_command, args=(operation, command, angle), daemon=True)
        worker.start()
        return True

    @app.get("/calibration")
    def calibration_page():
        return render_template("calibration.html")

    @app.get("/calibration/api/status")
    def calibration_status():
        with state_lock:
            snapshot = dict(state)
        snapshot["completed"] = completed_angles()
        snapshot["angles"] = list(ANGLES)
        snapshot["regression_ready"] = len(snapshot["completed"]) == len(ANGLES)
        snapshot["coordinates_available"] = RESULT_FILE.is_file() or ANIMATION_LOCATIONS.is_file()
        return jsonify(snapshot)

    @app.post("/calibration/api/capture")
    def calibration_capture():
        data = request.get_json(silent=True) or {}
        try:
            angle = int(data.get("angle", -1))
            camera = int(data.get("camera", 0))
        except (TypeError, ValueError):
            return jsonify(success=False, message="Angle and camera must be integers"), 400
        if angle not in ANGLES or camera < 0:
            return jsonify(success=False, message="Choose one of the eight angles and a valid camera index"), 400
        command = [
            sys.executable, "-u", str(CAPTURE_SCRIPT), str(angle), "--cam", str(camera), "--no-show",
            "--api", "http://127.0.0.1:8080/api",
        ]
        if not launch("capture", command, angle):
            return jsonify(success=False, message="A calibration task is already running"), 409
        return jsonify(success=True, angle=angle)

    @app.post("/calibration/api/regression")
    def calibration_regression():
        if len(completed_angles()) != len(ANGLES):
            return jsonify(success=False, message="Capture all eight angles before running regression"), 409
        command = [
            sys.executable, "-u", str(REGRESSION_SCRIPT),
            "--locations", str(LOCATION_DIR), "--output", str(RESULT_FILE),
        ]
        if not launch("regression", command):
            return jsonify(success=False, message="A calibration task is already running"), 409
        return jsonify(success=True)

    @app.get("/calibration/api/coordinates")
    def calibration_coordinates():
        try:
            coordinates = read_coordinates()
        except (OSError, ValueError) as error:
            return jsonify(success=False, message=str(error)), 500
        if coordinates is None:
            return jsonify(success=False, message="Run regression to create coordinates"), 404
        valid = np.isfinite(coordinates).all(axis=1)
        return jsonify(
            success=True,
            coordinates=[row.tolist() for row in coordinates],
            missing=np.where(~valid)[0].tolist(),
        )

    @app.post("/calibration/api/coordinates/<int:led_id>")
    def calibration_update_coordinate(led_id):
        data = request.get_json(silent=True) or {}
        try:
            coordinates = read_coordinates()
            values = np.asarray([data[axis] for axis in ("x", "y", "z")], dtype=float)
        except (KeyError, TypeError, ValueError, OSError) as error:
            return jsonify(success=False, message=f"Invalid coordinate values: {error}"), 400
        if coordinates is None or led_id < 0 or led_id >= len(coordinates):
            return jsonify(success=False, message="LED or coordinate data was not found"), 404
        if not np.isfinite(values).all():
            return jsonify(success=False, message="Coordinates must be finite numbers"), 400
        coordinates[led_id] = values
        save_coordinates(coordinates)
        return jsonify(success=True)

    @app.post("/calibration/api/led/<int:led_id>")
    def calibration_toggle_led(led_id):
        data = request.get_json(silent=True) or {}
        led = led_util.get(led_id)
        if led is None:
            return jsonify(success=False, message="LED not found"), 404
        enabled = data.get("state")
        if not isinstance(enabled, bool):
            return jsonify(success=False, message="state must be true or false"), 400
        led_util.controller.turn_on()
        result = led_util.update(
            {"color": "255,48,32", "state": enabled, "brightness": 255}, led_id
        )
        return jsonify(success=bool(result.get("success")), state=enabled)

    @app.get("/calibration/camera")
    def calibration_camera():
        try:
            camera_id = int(request.args.get("camera", "0"))
        except ValueError:
            return jsonify(success=False, message="Camera index must be an integer"), 400
        if camera_id < 0:
            return jsonify(success=False, message="Camera index must be non-negative"), 400

        def frames():
            import cv2

            camera = cv2.VideoCapture(camera_id)
            try:
                camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
                camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
                camera.set(cv2.CAP_PROP_FPS, 10)
                camera.set(cv2.CAP_PROP_BUFFERSIZE, 1)
                last_frame_time = 0.0
                while camera.isOpened():
                    success, frame = camera.read()
                    if not success:
                        break
                    delay = 0.1 - (time.monotonic() - last_frame_time)
                    if delay > 0:
                        time.sleep(delay)
                    last_frame_time = time.monotonic()
                    height, width = frame.shape[:2]
                    scale = min(1.0, 640 / width, 480 / height)
                    if scale < 1.0:
                        frame = cv2.resize(frame, (int(width * scale), int(height * scale)))
                    height, width = frame.shape[:2]
                    cv2.line(frame, (width // 2, 0), (width // 2, height), (32, 54, 236), 2)
                    encoded, image = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 75])
                    if encoded:
                        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + image.tobytes() + b"\r\n"
            finally:
                camera.release()

        return Response(frames(), mimetype="multipart/x-mixed-replace; boundary=frame")