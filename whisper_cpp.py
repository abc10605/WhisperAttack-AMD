"""
whisper.cpp engine for WhisperAttack.

Runs whisper.cpp's `whisper-server.exe` (built with the Vulkan backend) as a
child process and sends the recorded WAV file to it over HTTP on localhost.
Vulkan works on AMD, Intel and NVIDIA GPUs with the normal graphics driver, so
no CUDA / ROCm / PyTorch is needed.
"""
import ctypes
import json
import logging
import os
import socket
import subprocess
import time
import urllib.error
import urllib.request
import uuid
from ctypes import wintypes
from typing import Callable

MODEL_URL = "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-{name}.bin"

# Names used by faster-whisper / OpenAI that are called something else in ggml
MODEL_ALIASES = {
    "turbo": "large-v3-turbo",
    "large": "large-v3",
}

CREATE_NO_WINDOW = 0x08000000
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x2000
JOB_OBJECT_EXTENDED_LIMIT_INFORMATION = 9

_job_handle = None


class EngineError(Exception):
    """Raised when the whisper.cpp server cannot be started or used."""


def _kill_on_close_job():
    """
    A Windows job object that kills whisper-server.exe when WhisperAttack
    exits for any reason (even a crash), so it never keeps the VRAM.
    """
    global _job_handle
    if _job_handle is not None:
        return _job_handle

    class BasicLimit(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class ExtendedLimit(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", BasicLimit),
            ("IoInfo", IoCounters),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    kernel32.CreateJobObjectW.argtypes = [wintypes.LPVOID, wintypes.LPCWSTR]
    kernel32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD]
    job = kernel32.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    info = ExtendedLimit()
    info.BasicLimitInformation.LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    if not kernel32.SetInformationJobObject(
            job, JOB_OBJECT_EXTENDED_LIMIT_INFORMATION, ctypes.byref(info), ctypes.sizeof(info)):
        raise ctypes.WinError(ctypes.get_last_error())
    _job_handle = job
    return job


def _assign_to_job(process: subprocess.Popen) -> None:
    try:
        job = _kill_on_close_job()
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
        if not kernel32.AssignProcessToJobObject(job, int(process._handle)):  # pylint: disable=protected-access
            raise ctypes.WinError(ctypes.get_last_error())
    except Exception as error:  # the engine still works, it is only the safety net that is missing
        logging.warning("Could not tie whisper-server to WhisperAttack's lifetime: %s", error)


def model_file_name(whisper_model: str) -> str:
    """
    'small.en' -> 'ggml-small.en.bin'. A value ending with .bin is a file name or path.
    """
    if whisper_model.lower().endswith(".bin"):
        return whisper_model
    name = MODEL_ALIASES.get(whisper_model, whisper_model)
    return f"ggml-{name}.bin"


def ensure_model(whisper_model: str, models_dir: str, progress: Callable[[str], None]) -> str:
    """
    Returns the path of the ggml model, downloading it from Hugging Face the first time.
    """
    file_name = model_file_name(whisper_model)
    if os.path.isabs(file_name):
        if not os.path.isfile(file_name):
            raise EngineError(f"Model file not found: {file_name}")
        return file_name

    os.makedirs(models_dir, exist_ok=True)
    path = os.path.join(models_dir, os.path.basename(file_name))
    if os.path.isfile(path):
        return path
    if whisper_model.lower().endswith(".bin"):
        raise EngineError(f"Model file not found: {path}")

    url = MODEL_URL.format(name=file_name[len("ggml-"):-len(".bin")])
    progress(f"Downloading model {file_name} (first run only) ...")
    logging.info("Downloading %s to %s", url, path)
    partial = path + ".part"
    try:
        with urllib.request.urlopen(url, timeout=60) as response, open(partial, "wb") as out:
            total = int(response.headers.get("Content-Length", 0))
            done = 0
            next_report = 0.1
            while chunk := response.read(1 << 20):
                out.write(chunk)
                done += len(chunk)
                if total and done / total >= next_report:
                    progress(f"Downloading model: {int(done / total * 100)}%")
                    next_report += 0.1
        os.replace(partial, path)
    except Exception as error:
        if os.path.exists(partial):
            os.remove(partial)
        raise EngineError(f"Could not download model {file_name}: {error}") from error
    return path


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class WhisperCppEngine:
    """
    Starts whisper-server.exe, keeps the model loaded and transcribes WAV files.
    """
    def __init__(self, server_exe: str, model_path: str, use_gpu: bool, gpu_device: int,
                 beam_size: int, threads: int, log_file: str):
        self.server_exe = server_exe
        self.model_path = model_path
        self.use_gpu = use_gpu
        self.gpu_device = gpu_device
        self.beam_size = beam_size
        self.threads = threads
        self.log_file = log_file
        self.port = 0
        self.process: subprocess.Popen | None = None
        self.backend = "unknown"

    def start(self, timeout: float = 180.0) -> str:
        """
        Starts the server and waits until the model is loaded.
        Returns a short description of the device that is used.
        """
        if not os.path.isfile(self.server_exe):
            raise EngineError(f"whisper-server not found: {self.server_exe} (run tools\\setup.ps1)")

        self.port = _free_port()
        args = [
            self.server_exe,
            "-m", self.model_path,
            "--host", "127.0.0.1",
            "--port", str(self.port),
            "-l", "en",
            "-bs", str(self.beam_size),
            "-sns",
        ]
        if self.threads > 0:
            args += ["-t", str(self.threads)]
        if self.use_gpu:
            args += ["-dev", str(self.gpu_device)]
        else:
            args += ["-ng"]

        logging.info("Starting whisper-server: %s", " ".join(args))
        log = open(self.log_file, "wb")
        self.process = subprocess.Popen(
            args,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            cwd=os.path.dirname(self.server_exe),
            creationflags=CREATE_NO_WINDOW,
        )
        log.close()
        _assign_to_job(self.process)

        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.process.poll() is not None:
                raise EngineError(
                    f"whisper-server exited with code {self.process.returncode}:\n{self._log_tail()}")
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{self.port}/", timeout=2):
                    break
            except (urllib.error.URLError, OSError):
                time.sleep(0.25)
        else:
            self.stop()
            raise EngineError(f"whisper-server did not become ready in {timeout:.0f} s:\n{self._log_tail()}")

        self.backend = self._detect_backend()
        return self.backend

    def _log_tail(self, lines: int = 15) -> str:
        try:
            with open(self.log_file, "r", encoding="utf-8", errors="replace") as f:
                return "".join(f.readlines()[-lines:])
        except OSError:
            return ""

    def _detect_backend(self) -> str:
        """
        whisper.cpp falls back to the CPU on its own when no GPU can be used,
        so read the log to say what is really running.
        """
        try:
            with open(self.log_file, "r", encoding="utf-8", errors="replace") as f:
                text = f.read()
        except OSError:
            return "unknown"
        if "using Vulkan" not in text:
            return "CPU"
        prefix = f"ggml_vulkan: {self.gpu_device} = "
        for line in text.splitlines():
            if line.startswith(prefix):
                return f"Vulkan ({line[len(prefix):].split(' | ')[0].strip()})"
        return "Vulkan"

    def transcribe(self, wav_path: str, prompt: str) -> str:
        """
        Sends the WAV file to the server and returns the raw text.
        """
        if self.process is None or self.process.poll() is not None:
            raise EngineError("whisper-server is not running")

        boundary = uuid.uuid4().hex
        fields = {
            "temperature": "0.0",
            "temperature_inc": "0.2",
            "response_format": "json",
            "prompt": prompt,
        }
        body = bytearray()
        for key, value in fields.items():
            body += f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode("utf-8")
        with open(wav_path, "rb") as f:
            audio = f.read()
        body += (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="audio.wav"\r\n'
                 f'Content-Type: audio/wav\r\n\r\n').encode("utf-8")
        body += audio + f"\r\n--{boundary}--\r\n".encode("utf-8")

        request = urllib.request.Request(
            f"http://127.0.0.1:{self.port}/inference",
            data=bytes(body),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise EngineError(f"whisper-server request failed: {error}") from error
        if "error" in result:
            raise EngineError(f"whisper-server: {result['error']}")
        return result.get("text", "")

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.process = None
