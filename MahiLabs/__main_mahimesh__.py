#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Entry point for the frozen MahiMesh build. See __main_mahiflow__.py for why the
exception handling exists.
"""

import sys
import traceback
from pathlib import Path


def _crash_log(exc_info):
    try:
        log_dir = Path.home() / '.MahiLabs'
        log_dir.mkdir(exist_ok=True)
        log = log_dir / 'mahimesh-crash.log'
    except Exception:
        return

    with open(log, 'a') as f:
        f.write('--- MahiMesh failed to start ---\n')
        traceback.print_exception(*exc_info, file=f)

    print(f'MahiMesh failed to start. Details written to {log}', file=sys.stderr)


if __name__ == '__main__':
    try:
        from mahimesh.main import main
        main()
    except Exception:
        _crash_log(sys.exc_info())
        raise
