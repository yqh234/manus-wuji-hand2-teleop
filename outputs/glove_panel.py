"""One-button MANUS right-glove follow panel for WUJI Hand 2."""
import sys
from pathlib import Path
from threading import Thread
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QApplication, QCheckBox, QLabel, QPushButton, QVBoxLayout, QWidget

from glove_controller import Controller


class Panel(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("MANUS × WUJI Hand 2 · 五指跟随")
        self.setMinimumWidth(520)
        self.setStyleSheet("""
            QWidget { background:#f5f8f9; color:#17262d; font:16px 'Noto Sans CJK SC'; }
            QLabel#title { font:bold 22px 'Noto Sans CJK SC'; }
            QLabel#state { color:#38515d; min-height:48px; }
            QCheckBox { padding:12px; background:#fff7df; border:1px solid #b98523; }
            QPushButton { padding:17px; font:bold 20px 'Noto Sans CJK SC'; color:white; background:#006957; border-radius:7px; }
            QPushButton[running="true"] { background:#b32925; }
            QPushButton:disabled { background:#d7e0e4; color:#53636b; }
        """)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 26, 28, 26)
        layout.setSpacing(16)
        title = QLabel("MANUS 手套  →  WUJI 右手五指 20 关节")
        title.setObjectName("title")
        layout.addWidget(title)
        layout.addWidget(QLabel("Position 模式 · 绝对角度 · 20 关节同步"))
        self.state = QLabel("待机")
        self.state.setObjectName("state")
        self.state.setWordWrap(True)
        layout.addWidget(self.state)
        self.safe = QCheckBox("确认灵巧手固定、空载、指缝净空，并可立即断电")
        layout.addWidget(self.safe)
        self.button = QPushButton("开始手套跟随")
        self.button.setEnabled(False)
        self.button.clicked.connect(self.toggle)
        layout.addWidget(self.button)
        self.reset_button = QPushButton("一键复位到 0°")
        self.reset_button.setEnabled(False)
        self.reset_button.clicked.connect(self.reset)
        layout.addWidget(self.reset_button)
        self.safe.toggled.connect(self.set_controls)
        self.thread = None
        self.controller = None
        self.mode = None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(100)

    def toggle(self):
        if self.thread is not None:
            self.controller.stop.set()
            self.state.setText("正在停止并失能")
            self.button.setEnabled(False)
            return
        self.controller = Controller(live=True, position_mode=True)
        self.mode = "follow"
        self.button.setEnabled(True)
        self.button.setText("停止手套跟随")
        self.button.setProperty("running", True)
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)
        self.state.setText("正在连接、校准并使能五指")
        self.thread = Thread(target=self.worker, daemon=True)
        self.thread.start()

    def reset(self):
        if self.thread is not None:
            return
        self.controller = Controller(live=True, position_mode=True)
        self.mode = "reset"
        self.button.setText("停止复位")
        self.button.setProperty("running", True)
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)
        self.button.setEnabled(True)
        self.reset_button.setEnabled(False)
        self.state.setText("正在复位全部 20 个关节到 0°")
        self.thread = Thread(target=self.worker, daemon=True)
        self.thread.start()

    def worker(self):
        try:
            self.controller.reset_to_zero() if self.mode == "reset" else self.controller.run()
        except Exception as exc:
            self.controller.error = str(exc)
            print(f"手套跟随停止: {exc}", flush=True)

    def refresh(self):
        if self.thread is None:
            return
        if self.thread.is_alive():
            return
        self.thread.join()
        error = getattr(self.controller, "error", "")
        self.thread = None
        self.safe.setChecked(False)
        self.button.setText("开始手套跟随")
        self.button.setProperty("running", False)
        self.button.style().unpolish(self.button)
        self.button.style().polish(self.button)
        self.button.setEnabled(False)
        self.reset_button.setEnabled(False)
        self.state.setText(error or "已停止并失能")

    def set_controls(self, checked):
        enabled = checked and self.thread is None
        self.button.setEnabled(enabled)
        self.reset_button.setEnabled(enabled)

    def closeEvent(self, event):
        if self.controller is not None:
            self.controller.stop.set()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(1.0)
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    panel = Panel()
    panel.show()
    sys.exit(app.exec())
