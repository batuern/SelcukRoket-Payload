"""Ekran testleri bitince Python kapanırken ara sıra çöküyordu (Windows, "access violation").

Python kapanırken QApplication'ı pencerelerden önce silebiliyor. Uygulamaya ve pencerelere en son silinen
yerden (builtins) referans tutulur. Sadece testler için: gerçek programda bu çökme görülmedi.
"""
import builtins
import sys


def pytest_unconfigure(config):
    widgets = sys.modules.get("PySide6.QtWidgets")      # ekran testi çalışmadıysa Qt'ye hiç dokunma
    app = widgets and widgets.QApplication.instance()
    if app:
        builtins._qt_kept_until_exit = (app, app.topLevelWidgets())
