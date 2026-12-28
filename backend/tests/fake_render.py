"""A stand-in for the Node render adapter that speaks the same protocol.

The request title picks the behavior, so tests need no extra configuration.
"""

import json
import os
import shutil
import signal
import sys
import time

request = json.loads(sys.stdin.read())
title = request["props"].get("title") or request["props"]["name"]


def emit(event):
    print(json.dumps(event), flush=True)


def on_term(*_args):
    emit({"type": "cancelled"})
    sys.exit(3)


if title == "stubborn":
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
else:
    signal.signal(signal.SIGTERM, on_term)

if os.environ.get("FAKE_REQUEST_LOG"):
    with open(os.environ["FAKE_REQUEST_LOG"], "w", encoding="utf-8") as log:
        json.dump(request, log)

emit({"type": "stage", "stage": "rendering"})
if title == "fail":
    emit({"type": "error", "message": "Boom"})
    sys.exit(1)
if title == "crash":
    sys.exit(7)
if title == "orphan":
    # A child that outlives the adapter and keeps its stdout open.
    import subprocess

    subprocess.Popen(["sleep", "300"])
    emit({"type": "error", "message": "Left a child behind"})
    sys.exit(1)
if title in ("slow", "stubborn"):
    emit(
        {
            "type": "progress",
            "progress": 0.1,
            "renderedFrames": 45,
            "encodedFrames": 0,
            "totalFrames": 450,
        }
    )
    time.sleep(30)
if title == "noisy":
    print("not json", flush=True)
    print(json.dumps({"type": "unknown"}), flush=True)
for progress in (0, 0.5, 1):
    emit(
        {
            "type": "progress",
            "progress": progress,
            "renderedFrames": int(450 * progress),
            "encodedFrames": int(450 * progress),
            "totalFrames": 450,
        }
    )
if request.get("mode") == "still":
    with open(request["output"], "xb") as still:
        still.write(b"\x89PNG\r\n\x1a\nfake frame")
elif title != "no-file":
    shutil.copyfile(os.environ["FAKE_REEL_SOURCE"], request["output"])
emit({"type": "completed", "output": request["output"]})
