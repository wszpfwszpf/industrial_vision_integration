from pathlib import Path

# PyCharm 直接运行本文件。自定义图片目录可填 r"D:\视觉 数据\工件"。
IMAGE_DIR = None
CAMERA_ID = "CAM-01"
FPS = 10
TIMEOUT_MS = 800
EXPOSURE_US = 10000
GAIN_DB = 0.0

import logging
from PySide6.QtWidgets import QApplication, QMessageBox
from devices.simulated_camera import SimulatedCamera, demo_images
from gui.camera_panel import CameraPanel


def main():
    app = QApplication([])
    root = Path(__file__).resolve().parent
    try:
        output = root / "outputs"
        output.mkdir(exist_ok=True)
        logging.basicConfig(filename=output / "stage1.log", encoding="utf-8",
                            level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
        if IMAGE_DIR is None:
            folder = output / "demo"
            demo_images(folder)
        else:
            folder = root / IMAGE_DIR
        camera = SimulatedCamera(CAMERA_ID, folder, FPS, TIMEOUT_MS)
        panel = CameraPanel(camera, EXPOSURE_US, GAIN_DB)
    except (OSError, ValueError) as exc:
        QMessageBox.critical(None, "初始化失败", str(exc))
        return
    panel.show()
    app.exec()


if __name__ == "__main__":
    main()
