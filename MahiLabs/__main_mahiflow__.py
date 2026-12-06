#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Entry point for the frozen MahiFlow build.

A GUI application started from Explorer or a desktop launcher has no console, so
an unhandled exception during startup dies silently and the user sees nothing at
all. That is the worst failure mode to debug remotely, so this wrapper writes the
traceback to a log in the user's application directory before re-raising.
"""

import sys
import traceback
from pathlib import Path


def _crash_log(exc_info):
    try:
        from libmahi.app_path import APP_PATH
        log_dir = Path.home() / '.MahiLabs'
        log_dir.mkdir(exist_ok=True)
        log = log_dir / 'mahiflow-crash.log'
    except Exception:
        return

    with open(log, 'a') as f:
        f.write('--- MahiFlow failed to start ---\n')
        traceback.print_exception(*exc_info, file=f)

    print(f'MahiFlow failed to start. Details written to {log}', file=sys.stderr)


if __name__ == '__main__':
    try:
        from mahiflow.main import main
        main()
    except Exception:
        _crash_log(sys.exc_info())
        raise
