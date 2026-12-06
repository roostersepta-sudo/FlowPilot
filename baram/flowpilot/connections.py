#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Connection registry: the default local server plus any custom ones.

FlowPilot ships a **default connection** that points at a server on this
machine, and users can add **custom connections** for other machines, other
ports, or a colleague's shared instance.

The registry is a small YAML file (``~/.FlowPilot/connections.yaml``) so it can
be edited by hand as well as by the API. Environment variables override it, in
this order of precedence:

    FLOWPILOT_API_URL / FLOWPILOT_API_KEY   override the default connection
    FLOWPILOT_CONNECTIONS                   path to a different registry file

Nothing secret is written to logs, and API keys are never echoed back in full
by :meth:`Connection.describe`.
"""

import os
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional

try:
    import yaml
except ImportError:  # pragma: no cover - PyYAML is a BARAM dependency
    yaml = None

DEFAULT_NAME = 'default'
DEFAULT_URL = 'http://127.0.0.1:8734'

REGISTRY_ENV = 'FLOWPILOT_CONNECTIONS'
URL_ENV = 'FLOWPILOT_API_URL'
KEY_ENV = 'FLOWPILOT_API_KEY'


def registryPath() -> Path:
    override = os.environ.get(REGISTRY_ENV)
    if override:
        return Path(override).expanduser()

    return Path.home() / '.FlowPilot' / 'connections.yaml'


@dataclass
class Connection:
    name: str
    url: str
    apiKey: Optional[str] = None
    description: str = ''
    verifyTls: bool = True

    @property
    def isDefault(self) -> bool:
        return self.name == DEFAULT_NAME

    def describe(self) -> Dict[str, object]:
        """Safe to show a user or return over HTTP — never the key itself."""
        return {
            'name': self.name,
            'url': self.url,
            'description': self.description,
            'isDefault': self.isDefault,
            'hasApiKey': bool(self.apiKey),
            'verifyTls': self.verifyTls,
        }


class ConnectionRegistry:
    def __init__(self, path: Optional[Path] = None):
        self._path = Path(path) if path else registryPath()
        self._connections: Dict[str, Connection] = {}

    # -- loading ----------------------------------------------------------
    def load(self) -> 'ConnectionRegistry':
        self._connections = {}

        if self._path.is_file() and yaml is not None:
            data = yaml.safe_load(self._path.read_text(encoding='utf-8')) or {}
            for entry in data.get('connections', []):
                if not entry.get('name') or not entry.get('url'):
                    continue
                connection = Connection(
                    name=entry['name'],
                    url=entry['url'].rstrip('/'),
                    apiKey=entry.get('apiKey'),
                    description=entry.get('description', ''),
                    verifyTls=bool(entry.get('verifyTls', True)),
                )
                self._connections[connection.name] = connection

        # The default connection always exists, so "just try default" works
        # without any configuration file at all.
        if DEFAULT_NAME not in self._connections:
            self._connections[DEFAULT_NAME] = Connection(
                name=DEFAULT_NAME, url=DEFAULT_URL,
                description='Local FlowPilot server on this machine')

        # Environment wins over the file for the default entry.
        if url := os.environ.get(URL_ENV):
            self._connections[DEFAULT_NAME].url = url.rstrip('/')
        if key := os.environ.get(KEY_ENV):
            self._connections[DEFAULT_NAME].apiKey = key

        return self

    @property
    def path(self) -> Path:
        return self._path

    # -- access -----------------------------------------------------------
    def all(self) -> List[Connection]:
        return sorted(self._connections.values(), key=lambda c: (not c.isDefault, c.name))

    def get(self, name: str = DEFAULT_NAME) -> Connection:
        if name not in self._connections:
            raise KeyError(f'no such connection: {name}')
        return self._connections[name]

    # -- editing ----------------------------------------------------------
    def upsert(self, connection: Connection) -> Connection:
        connection.url = connection.url.rstrip('/')
        self._connections[connection.name] = connection
        self.save()
        return connection

    def remove(self, name: str) -> None:
        if name == DEFAULT_NAME:
            raise ValueError('the default connection cannot be removed')
        self._connections.pop(name, None)
        self.save()

    def save(self) -> Path:
        self._path.parent.mkdir(parents=True, exist_ok=True)

        data = {'connections': [asdict(c) for c in self.all()]}
        if yaml is not None:
            self._path.write_text(yaml.safe_dump(data, sort_keys=False), encoding='utf-8')
        else:  # pragma: no cover
            import json
            self._path.write_text(json.dumps(data, indent=2), encoding='utf-8')

        # The file holds API keys.
        try:
            self._path.chmod(0o600)
        except OSError:
            pass

        return self._path
