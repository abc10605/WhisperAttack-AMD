"""
Headless check of the whisper.cpp engine: loads the configured model, transcribes a WAV file
and prints the backend that is really used. Usage: python tools\\selftest.py [file.wav]
"""
import os
import sys
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from configuration import WhisperAttackConfiguration  # noqa: E402
from whisper_server import WhisperServer  # noqa: E402


class ConsoleWriter:
    def write(self, text, _tag=None):
        print(text)


appdata = os.path.join(os.environ["LOCALAPPDATA"], "WhisperAttack")
config = WhisperAttackConfiguration(ROOT, appdata)
server = WhisperServer(config, ConsoleWriter(), lambda: None, threading.Event())
server.load_whisper_model(config)
if len(sys.argv) > 1:
    for _ in range(3):
        print("RESULT:", server.transcribe_audio(sys.argv[1]))
server.engine.stop()
