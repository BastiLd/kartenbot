"""Unter Windows keine übersetzten Kopien (``__pycache__/*.pyc``) anlegen.

ESET hält die Kopie von ``bot.py`` fälschlich für Schadsoftware (Python/DiscordBot.D).
Liegt das Projekt in OneDrive, meldet es sich sogar immer wieder, weil OneDrive die
Datei ständig neu hochladen will.

Nur importieren, und zwar VOR ``import bot``: Python schreibt die Kopie, bevor die erste
Zeile von ``bot.py`` läuft. Auf dem Server (Linux) bleibt alles wie gewohnt.
"""
import os
import sys

if os.name == "nt":
    sys.dont_write_bytecode = True
