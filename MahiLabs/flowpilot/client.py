#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Client for a FlowPilot server, with default and custom connections.

    from flowpilot.client import connect

    with connect() as server:             # the default connection
        print(server.health())

    with connect('workshop') as server:   # a custom connection by name
        server.open_case('/home/me/cases/wing')

Connections come from :class:`flowpilot.connections.ConnectionRegistry`
(``~/.FlowPilot/connections.yaml``), which always contains a ``default`` entry
pointing at this machine, plus whatever the user adds.

CLI:

    python -m flowpilot.client --list
    python -m flowpilot.client health
    python -m flowpilot.client open /path/to/case
    python -m flowpilot.client describe /general/solverType
    python -m flowpilot.client set /general/solverType densityBased
    python -m flowpilot.client guide
"""

import argparse
import json
import sys
from typing import Any, Dict, Optional

import httpx

from flowpilot.connections import Connection, ConnectionRegistry

DEFAULT_TIMEOUT = 30.0


class ServerError(Exception):
    """An error returned by the server, with its detail message preserved."""

    def __init__(self, status: int, detail: str):
        super().__init__(f'HTTP {status}: {detail}')
        self.status = status
        self.detail = detail


class FlowPilotClient:
    def __init__(self, connection: Connection, timeout: float = DEFAULT_TIMEOUT):
        self.connection = connection
        self._timeout = timeout

    # -- plumbing ---------------------------------------------------------
    def _headers(self) -> Dict[str, str]:
        headers = {}
        if self.connection.apiKey:
            headers['X-API-Key'] = self.connection.apiKey
        return headers

    def request(self, method: str, path: str, **kwargs) -> Any:
        url = f'{self.connection.url}{path}'
        try:
            response = httpx.request(method, url, headers=self._headers(),
                                     timeout=self._timeout,
                                     verify=self.connection.verifyTls, **kwargs)
        except httpx.ConnectError as e:
            raise ServerError(0, f'cannot reach {self.connection.url} — '
                                 f'is the server running? ({e})') from e
        except httpx.HTTPError as e:
            raise ServerError(0, str(e)) from e

        if response.status_code >= 400:
            try:
                detail = response.json().get('detail') or response.text
            except ValueError:
                detail = response.text
            raise ServerError(response.status_code, detail)

        if not response.content:
            return None
        return response.json()

    # -- endpoints --------------------------------------------------------
    def health(self):
        return self.request('GET', '/health')

    def capabilities(self):
        return self.request('GET', '/capabilities')

    def connections(self):
        return self.request('GET', '/connections')

    def open_case(self, path: str, readOnly: bool = False):
        return self.request('POST', '/case/open',
                            json={'path': path, 'readOnly': readOnly})

    def close_case(self):
        return self.request('POST', '/case/close')

    def save_case(self):
        return self.request('POST', '/case/save')

    def case_info(self):
        return self.request('GET', '/case')

    def settings(self, paths):
        if isinstance(paths, str):
            paths = [paths]
        return self.request('GET', '/case/settings',
                            params=[('paths', p) for p in paths])

    def tree(self, path: str = ''):
        return self.request('GET', '/case/tree', params={'path': path})

    def regions(self):
        return self.request('GET', '/case/regions')

    def search(self, query: str, limit: int = 20):
        return self.request('GET', '/catalog', params={'q': query, 'limit': limit})

    def describe(self, path: str):
        return self.request('GET', '/catalog/' + path.lstrip('/'))

    def edit(self, settings: Dict[str, Any], save: bool = True):
        return self.request('PATCH', '/case/settings',
                            json={'settings': settings, 'save': save})

    def diagnose(self):
        return self.request('GET', '/case/diagnose')

    # -- machine learning ------------------------------------------------- #
    def ml_models(self):
        return self.request('GET', '/ml/models')

    def ml_recommend(self, includeExternal: bool = True):
        """Rank models against the open case."""
        return self.request('GET', '/ml/recommend',
                            params={'includeExternal': includeExternal})

    def ml_recommend_for(self, setup: Dict[str, Any], includeExternal: bool = True):
        """Rank models for a case described explicitly."""
        return self.request('POST', '/ml/recommend',
                            params={'includeExternal': includeExternal},
                            json=setup)

    def ml_predict(self, model: str, inputs: Optional[Dict[str, float]] = None):
        return self.request('POST', f'/ml/models/{model}/predict',
                            json={'inputs': inputs or {}})

    def ml_suggest(self, model: str):
        """Parameters seeded from the open case, with where each value came from."""
        return self.request('GET', f'/ml/models/{model}/suggest')

    def ml_inventory(self):
        return self.request('GET', '/ml/inventory')

    def guide(self):
        return self.request('GET', '/case/guide')

    # -- context manager --------------------------------------------------
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def connect(name: str = 'default', timeout: float = DEFAULT_TIMEOUT) -> FlowPilotClient:
    """Client for a named connection; the default needs no configuration."""
    registry = ConnectionRegistry().load()
    try:
        connection = registry.get(name)
    except KeyError:
        available = ', '.join(c.name for c in registry.all())
        raise ServerError(0, f'no connection named {name!r}; available: {available}')
    return FlowPilotClient(connection, timeout=timeout)


def _print(value):
    print(json.dumps(value, indent=2) if not isinstance(value, str) else value)


def main(argv=None):
    parser = argparse.ArgumentParser(description='FlowPilot client')
    parser.add_argument('-c', '--connection', default='default',
                        help='connection name (default: "default")')
    parser.add_argument('--list', action='store_true', help='list configured connections')
    parser.add_argument('command', nargs='?', default='health')
    parser.add_argument('args', nargs='*')
    args = parser.parse_args(argv)

    if args.list:
        registry = ConnectionRegistry().load()
        _print({'registryFile': str(registry._path),
                'connections': [c.describe() for c in registry.all()]})
        return 0

    try:
        client = connect(args.connection)
        command = args.command

        if command == 'health':
            _print(client.health())
        elif command == 'capabilities':
            _print(client.capabilities())
        elif command == 'open':
            _print(client.open_case(args.args[0]))
        elif command == 'close':
            _print(client.close_case())
        elif command == 'case':
            _print(client.case_info())
        elif command == 'get':
            _print(client.settings(args.args))
        elif command == 'tree':
            _print(client.tree(args.args[0] if args.args else ''))
        elif command == 'regions':
            _print(client.regions())
        elif command == 'search':
            _print(client.search(args.args[0]))
        elif command == 'describe':
            _print(client.describe(args.args[0]))
        elif command == 'set':
            # Repeated: set path value path value ...
            pairs = args.args
            if len(pairs) % 2 != 0:
                raise SystemExit('set needs path/value pairs')
            changes = {pairs[i]: pairs[i + 1] for i in range(0, len(pairs), 2)}
            _print(client.edit(changes))
        elif command == 'diagnose':
            _print(client.diagnose())
        elif command == 'guide':
            _print(client.guide())
        else:
            raise SystemExit(f'unknown command: {command}')
    except ServerError as e:
        print(f'error: {e.detail}', file=sys.stderr)
        return 1

    return 0


if __name__ == '__main__':
    sys.exit(main())
