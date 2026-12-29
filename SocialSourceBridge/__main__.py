"""Run the optional social source bridge on the local machine only."""

from __future__ import annotations

import os

from werkzeug.serving import run_simple

from SocialSourceBridge.app import app


if __name__ == "__main__":
    port = int(os.getenv("BETTAFISH_SOCIAL_BRIDGE_PORT", "8766"))
    run_simple(
        hostname="127.0.0.1",
        port=port,
        application=app,
        use_reloader=False,
        use_debugger=False,
        threaded=True,
    )
