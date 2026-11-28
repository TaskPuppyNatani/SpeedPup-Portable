# SPDX-License-Identifier: GPL-3.0-or-later
"""Child environment for operating-system utilities, separate from bundled workers."""

import os
import sys


def host_command_environment() -> dict[str, str]:
    environment = os.environ.copy()
    if sys.platform == "linux" and getattr(sys, "frozen", False):
        original = environment.get("LD_LIBRARY_PATH_ORIG")
        if original is None:
            environment.pop("LD_LIBRARY_PATH", None)
        else:
            environment["LD_LIBRARY_PATH"] = original
    return environment
