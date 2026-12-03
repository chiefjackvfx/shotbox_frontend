"""Read ARRIRAW MXF frames and metadata using a single headless Nuke session."""

from __future__ import annotations

import atexit
from collections import deque
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread

REPLY = "DEPTHPRO2_NUKE_REPLY "
SCRIPT = Path(__file__).resolve()


def _nuke_executable():
    configured = os.environ.get("DEPTHPRO2_NUKE") or shutil.which("Nuke") or shutil.which("nuke")
    if configured:
        return configured
    candidates = (p for p in Path("/opt").glob("Nuke*/Nuke*")
                  if re.fullmatch(r"Nuke\d+\.\d+", p.name) and os.access(p, os.X_OK))
    return max(candidates, key=lambda p: tuple(map(int, p.name[4:].split("."))), default=None)


class ArrirawDecoder:
    """Serialize requests from the inspector, preview and render worker."""

    def __init__(self):
        self.lock = Lock()
        self.process = None
        self.scratch = None
        self.closed = False

    def _start(self):
        executable = _nuke_executable()
        if not executable:
            raise RuntimeError("ARRIRAW requires Nuke. Set DEPTHPRO2_NUKE to its executable.")
        self.scratch = TemporaryDirectory(prefix="depthpro2-arriraw-")
        self.frame_path = Path(self.scratch.name) / "frame.exr"
        self.replies = Queue()
        self.messages = deque(maxlen=12)
        env = os.environ.copy()
        env.pop("OCIO", None)  # Depth Pro 2 applies the project transform after decoding.
        try:
            self.process = subprocess.Popen(
                [str(executable), "-t", str(SCRIPT), str(self.frame_path)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                text=True, encoding="utf-8", errors="replace",
                env=env,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            self._stop()
            raise
        Thread(target=self._read_replies, args=(self.process.stdout, self.replies, self.messages),
               daemon=True).start()

    @staticmethod
    def _read_replies(stdout, replies, messages):
        with stdout:
            for line in stdout:
                if REPLY in line:
                    replies.put(line.partition(REPLY)[2])
                elif line.strip():
                    messages.append(line.strip())
        replies.put(None)

    def _stop(self):
        if self.process is not None:
            try:
                self.process.stdin.close()
            except OSError:
                pass
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait()
            self.process = None
        if self.scratch is not None:
            self.scratch.cleanup()
            self.scratch = None

    def close(self):
        with self.lock:
            self.closed = True
            self._stop()

    def _request(self, path, frame=None):
        if self.closed:
            raise RuntimeError("The Nuke ARRIRAW decoder is shutting down.")
        if self.process is not None and self.process.poll() is not None:
            self._stop()
        if self.process is None:
            self._start()
        try:
            request = {"path": str(Path(path).resolve()), "frame": frame}
            self.process.stdin.write(json.dumps(request) + "\n")
            self.process.stdin.flush()
            reply = self.replies.get(timeout=45)
            if reply is None:
                raise RuntimeError("Nuke exited while reading ARRIRAW.")
            result = json.loads(reply)
        except (OSError, Empty, ValueError, RuntimeError) as exc:
            details = "\n".join(self.messages.copy())
            self._stop()
            raise RuntimeError(f"Nuke ARRIRAW decoder did not respond. {details}") from exc
        if "error" in result:
            raise RuntimeError(result["error"])
        return result

    def probe(self, path):
        with self.lock:
            return self._request(path)

    def read_frame(self, path, frame):
        from seqio import read_exr_rgb

        with self.lock:
            try:
                if self.process is not None:
                    self.frame_path.unlink(missing_ok=True)
                self._request(path, frame)
                rgb, _ = read_exr_rgb(self.frame_path)
                return rgb
            finally:
                if self.scratch is not None:
                    self.frame_path.unlink(missing_ok=True)


decoder = ArrirawDecoder()


def _metadata(reader):
    import nuke

    nuke.frame(reader.firstFrame())
    fields = (
        "camera/camera_model",
        "optic/lens_device/model",
        "optic/lens_state/effective_focal_length",
        "optic/lens_state/focal_length",
        "sensor/sensor_dimensions",
        "sensor/pixel_pitch",
        "processing/scene_color_encoding/transfer_curve",
        "processing/scene_color_encoding/color_primary_set",
        "recording/clip/codec",
        "recording/project_rate/timebase",
    )
    metadata = reader.metadata()
    result = {}
    for key in fields:
        value = str(metadata.get("arri/" + key) or "").strip()
        result[key] = "" if value == "---" else value
    result.update(width=reader.width(), height=reader.height(),
                  first=reader.firstFrame(), last=reader.lastFrame())
    return result


def _serve(output_path):
    import nuke

    current_path = None
    reader = writer = metadata = None
    for line in sys.stdin:
        try:
            request = json.loads(line)
            path, frame = request["path"], request["frame"]
            if path != current_path:
                current_path = None
                if writer is not None:
                    nuke.delete(writer)
                    writer = None
                if reader is not None:
                    nuke.delete(reader)
                reader = nuke.nodes.Read(file=path)
                metadata = _metadata(reader)
                current_path = path
            if frame is None:
                result = metadata
            else:
                if not metadata["recording/clip/codec"].lower().startswith("arriraw"):
                    raise RuntimeError(f"Nuke did not identify ARRIRAW footage in {path}.")
                if not metadata["first"] <= frame <= metadata["last"]:
                    raise RuntimeError(f"ARRIRAW frame {frame} is outside the source range.")
                if writer is None:
                    reader["raw"].setValue(True)
                    # Nuke's Read knobs can retain the default 1–1 range in terminal mode.
                    for knob, limit in (("origfirst", "first"), ("origlast", "last"),
                                        ("first", "first"), ("last", "last")):
                        reader[knob].setValue(metadata[limit])
                    writer = nuke.nodes.Write(file=output_path, file_type="exr",
                                              channels="rgb", inputs=[reader])
                    writer["raw"].setValue(True)
                    writer["compression"].setValue("none")
                nuke.execute(writer, frame, frame)
                result = {"frame": frame}
        except Exception as exc:
            result = {"error": f"Nuke ARRIRAW reader: {exc}"}
        print("\n" + REPLY + json.dumps(result), flush=True)


if __name__ == "__main__":
    _serve(sys.argv[-1])
else:
    atexit.register(decoder.close)
