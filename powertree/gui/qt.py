"""Single import point for Qt (PySide6 preferred, PyQt6 accepted)."""
try:
    from PySide6 import QtCore, QtGui, QtSvg, QtWidgets
    from PySide6.QtCore import Signal
    BINDING = "PySide6"
except ImportError:  # pragma: no cover
    from PyQt6 import QtCore, QtGui, QtSvg, QtWidgets
    from PyQt6.QtCore import pyqtSignal as Signal
    BINDING = "PyQt6"

__all__ = ["QtCore", "QtGui", "QtSvg", "QtWidgets", "Signal", "BINDING"]
