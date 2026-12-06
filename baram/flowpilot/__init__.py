#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
FlowPilot automation layer.

Exposes BARAM's case database and case generator over HTTP and MCP so an
assistant — or another program — can inspect a CFD case, edit it safely, and be
guided through setting it up.

The design rule is that there is exactly *one* implementation of each action:

    flowpilot/casekit.py   <- the only code that touches the case database
    flowpilot/api.py       <- HTTP wrapper around casekit
    flowpilot/mcp_server.py<- MCP wrapper around casekit

Both front ends are thin, so a fix or a guard rail lands in both at once, and
there is no way for the API and MCP to disagree about what a case contains.
"""

__version__ = '0.1.0'
