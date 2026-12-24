from __future__ import annotations

import atexit
import os
import shutil
import sys
import asyncio
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import botcore.ohne_pyc  # noqa: E402,F401  muss vor dem ersten "import bot" stehen

# Tests dürfen nie die echte kartenbot.db anfassen, auch wenn einer vergisst, sich eine eigene
# anzulegen. Muss vor dem ersten Import von services.db stehen.
if not os.environ.get("KARTENBOT_DB_PATH"):
    _TEST_DB_DIR = tempfile.mkdtemp(prefix="kartenbot-tests-")
    os.environ["KARTENBOT_DB_PATH"] = str(Path(_TEST_DB_DIR) / "test.db")
    atexit.register(shutil.rmtree, _TEST_DB_DIR, ignore_errors=True)

_ORIGINAL_GET_RUNNING_LOOP = asyncio.get_running_loop
_FALLBACK_LOOP = asyncio.new_event_loop()


def _get_running_loop_for_discord_view_tests():
    try:
        return _ORIGINAL_GET_RUNNING_LOOP()
    except RuntimeError:
        return _FALLBACK_LOOP


asyncio.get_running_loop = _get_running_loop_for_discord_view_tests
