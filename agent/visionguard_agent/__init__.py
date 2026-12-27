"""VisionGuard local AI monitoring agent."""
import os

# Must be set before OpenCV is imported: avoids ~15 s camera start-up in Media Foundation.
os.environ.setdefault("OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS", "0")

__version__ = "1.0.0"
