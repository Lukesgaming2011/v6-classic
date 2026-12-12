import os
import sys
import json

# Add parent directory so helpers can be imported seamlessly
script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
if project_dir not in sys.path:
    sys.path.append(project_dir)

from helpers import webcam_helpers

name = "control_webcam"
description = "Captures an offline live image frame from your local camera to allow JARVIS to visually inspect physical objects, hardware, gestures, or surroundings in real time without internet/Wi-Fi."
arguments = """  action: 'capture' (default - snaps image & returns file path), 'status' (check webcam availability).
  camera_index: Optional integer index for local camera (default 0)."""

def execute(args: dict) -> str:
    action = args.get("action", "capture").strip().lower() if args else "capture"
    cam_idx = int(args.get("camera_index", 0)) if args and "camera_index" in args else 0

    if action == "status":
        status_info = webcam_helpers.get_webcam_status(cam_idx)
        return json.dumps(status_info, indent=2)

    # Default action: capture frame 100% offline
    success, result_path_or_err, width, height = webcam_helpers.capture_webcam_frame(cam_idx)

    if success:
        return (
            f"__LOAD_MEDIA_SUCCESS__:{result_path_or_err}\n"
            f"[SUCCESS] (100% Offline Local Vision) Captured webcam frame from camera {cam_idx} ({width}x{height}). "
            f"Image loaded directly into vision pipeline for visual inspection."
        )
    else:
        return f"[Webcam Failure]: {result_path_or_err}"
