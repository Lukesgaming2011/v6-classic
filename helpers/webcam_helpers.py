import os
import sys
import time
import datetime

script_dir = os.path.dirname(os.path.abspath(__file__))
project_dir = os.path.dirname(script_dir)
temp_webcam_path = os.path.join(script_dir, "temp_webcam_frame.png")

def capture_webcam_frame(camera_index: int = 0, save_path: str = None) -> tuple:
    """
    Captures a frame 100% offline from the local webcam using OpenCV.
    Returns (success: bool, image_path: str or error_msg: str, width: int, height: int)
    """
    try:
        import cv2
    except ImportError:
        return False, "Error: OpenCV (`cv2`) is not installed.", 0, 0

    if save_path is None:
        save_path = temp_webcam_path

    cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
    if not cap.isOpened():
        # Fallback to standard index opening
        cap = cv2.VideoCapture(camera_index)
        if not cap.isOpened():
            return False, f"Error: Could not open local webcam at index {camera_index}.", 0, 0

    # Warm up camera sensor for 5 frames to ensure proper exposure & focus
    for _ in range(5):
        cap.read()

    ret, frame = cap.read()
    cap.release()

    if not ret or frame is None:
        return False, "Error: Failed to read video frame from webcam.", 0, 0

    h, w, _ = frame.shape

    # Save frame to disk as clean PNG
    try:
        cv2.imwrite(save_path, frame)
        return True, save_path, w, h
    except Exception as e:
        return False, f"Error saving webcam frame: {e}", w, h

def get_webcam_status(camera_index: int = 0) -> dict:
    """Checks local webcam availability 100% offline."""
    try:
        import cv2
        cap = cv2.VideoCapture(camera_index, cv2.CAP_DSHOW if os.name == "nt" else cv2.CAP_ANY)
        is_available = cap.isOpened()
        if is_available:
            cap.release()
    except Exception:
        is_available = False
    return {
        "webcam_available": is_available,
        "camera_index": camera_index,
        "mode": "100% Offline Local OpenCV Vision",
        "last_frame_path": temp_webcam_path if os.path.exists(temp_webcam_path) else "None"
    }
