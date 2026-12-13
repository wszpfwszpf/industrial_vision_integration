import os
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtWidgets import QApplication
from devices.camera_base import CameraError, Mode, State
from devices.simulated_camera import demo_images, SimulatedCamera
from gui.camera_panel import CameraPanel


@pytest.fixture
def cam(tmp_path):
    folder = tmp_path / "工件 01"
    demo_images(folder)
    return SimulatedCamera("A", folder, 10, 800, lambda: cam_time[0])


cam_time = [0.0]


def test_edges(cam):
    cam.connect()
    cam.start(Mode.HARDWARE)
    with pytest.raises(CameraError):
        cam.trigger()
    cam.set_line(True)
    cam_time[0] += .02
    assert cam.poll().number == 1
    cam.set_line(True)
    cam_time[0] += 1
    assert cam.poll() is None
    cam.set_line(False)
    cam.set_line(True)
    cam_time[0] += .02
    assert cam.poll().number == 2


def test_bad_image(cam):
    cam.connect()
    cam.files[0].write_bytes(b"broken")
    cam.start(Mode.SOFTWARE)
    cam.trigger()
    cam_time[0] += .03
    with pytest.raises(CameraError, match="读图失败"):
        cam.poll()
    assert cam.state == State.ERROR


def test_panel(cam):
    app = QApplication.instance() or QApplication([])
    p = CameraPanel(cam, 5000, 0)
    p.show()
    p.link.click()
    for i, button in enumerate([None, p.soft, p.line]):
        p.mode.setCurrentIndex(i)
        p.run.click()
        if button:
            cam_time[0] += 2
            p.tick()
            assert cam.number == i
            button.click()
        p.tick()
        cam_time[0] += .02
        p.tick()
        assert cam.number == i + 1 and not p.preview.pixmap().isNull()
        p.run.click()
    p.run.click()
    p.timeout.click()
    p.line.click()
    cam_time[0] += .81
    p.tick()
    assert cam.state == State.ERROR and cam.number == 3
    p.link.click()
    assert cam.state == State.READY
    p.run.click()
    p.loss.click()
    assert cam.state == State.OFF and not p.run.isEnabled()
    p.close()


def test_continuous_and_parameters(cam):
    cam.connect()
    cam.configure(5000, 0)
    cam.start(Mode.FREE)
    assert cam.poll() is None
    cam_time[0] += .02
    first = cam.poll()
    assert first.image.getpixel((0, 0))[0] == 18
    assert cam.poll() is None
    cam_time[0] += .1
    cam.poll()
    cam_time[0] += .02
    assert cam.poll().number == 2
    cam.stop()
    cam_time[0] += 1
    assert cam.poll() is None
