"""日志总线：把 print / traceback 引到界面上，终端只作为可选的调试手段。"""
from __future__ import annotations

from PyQt6.QtCore import QObject, pyqtSignal


class LogBus(QObject):
    """全局单例：谁想往界面吐一行日志就 emit 这里。"""

    sig_line = pyqtSignal(str)



BUS = LogBus()
