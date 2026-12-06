#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
Generate an accurate catalog of every setting the case database understands.

The case database is an XML document validated against
``resources/configurations/baram.cfg.xsd``. That schema — plus the default
document it validates — is the authoritative list of what can be read or
written, including which values are legal for each item. Rather than hand-write
(and inevitably drift from) that list, this script derives it:

  * every text-bearing element in the default document becomes a catalog entry,
    so a path the catalog offers is a path that exists;
  * the schema supplies the type, the enumeration of allowed values, numeric
    bounds and declared defaults, so "what can I set this to?" is answerable
    without guessing.

Resolution is *path aware*. Element names are not unique in the schema — there
is a ``solverType`` under ``/general`` and another under the rigid-body
section, with different enumerations — so definitions are matched by their full
path, never by bare name. Types referenced by name (``inputNumberType``,
``nonNegative``...) are resolved through their definitions.

Output: ``tools/settings_catalog.json``. Regenerate with

    python tools/generate_settings_catalog.py

and re-run whenever baram.cfg.xsd changes. ``baramFlow/test/test_settings_catalog.py``
fails if the committed catalog no longer matches the schema.
"""

import json
import re
import sys
from pathlib import Path

from lxml import etree

ROOT = Path(__file__).resolve().parent.parent
XSD = ROOT / 'resources' / 'configurations' / 'baram.cfg.xsd'
DEFAULT_XML = ROOT / 'resources' / 'configurations' / 'baram.cfg.xml'
OUT = Path(__file__).resolve().parent / 'settings_catalog.json'

XS = '{http://www.w3.org/2001/XMLSchema}'

# Facets worth carrying into the catalog, in the order they are reported.
FACETS = (('minInclusive', 'min'), ('minExclusive', 'minExclusive'),
          ('maxInclusive', 'max'), ('maxExclusive', 'maxExclusive'),
          ('pattern', 'pattern'), ('enumeration', 'enum'))


class Resolver:
    def __init__(self):
        self.tree = etree.parse(str(XSD))
        self.named = {}       # name -> description (for resolve())
        self.namedNodes = {}  # name -> definition node (for walking)
        self._index_named_types()

    # -- named type definitions -------------------------------------------
    def _index_named_types(self):
        for node in self.tree.iter(f'{XS}simpleType', f'{XS}complexType'):
            name = node.get('name')
            if name:
                self.named[name] = self._describe(node)
                self.namedNodes[name] = node

    def _describe(self, node):
        """Describe the value space of a type or element node."""
        info = {}

        # A complexType wrapping a simple value: follow the extension's base.
        if etree.QName(node).localname == 'complexType':
            extension = node.find(f'{XS}simpleContent/{XS}extension')
            if extension is None:
                return {}
            info['base'] = extension.get('base', '').replace(XS, '')
            for facet, key in FACETS[:-1]:
                f = extension.find(f'{XS}{facet}')
                if f is not None:
                    info[key] = f.get('value')
            return info

        restriction = node.find(f'{XS}restriction')
        if restriction is None:
            if node.get('type'):
                info['base'] = node.get('type').replace(XS, '')
            return info

        base = restriction.get('base', '').replace(XS, '')
        info['base'] = base

        enum = [e.get('value') for e in restriction.findall(f'{XS}enumeration')]
        if enum:
            info['enum'] = enum

        for facet, key in FACETS[:-1]:
            f = restriction.find(f'{XS}{facet}')
            if f is not None:
                info[key] = f.get('value')

        return info

    def resolve(self, info):
        """Follow named bases until a concrete built-in type is reached."""
        seen = set()
        merged = dict(info)
        while True:
            base = merged.get('base')
            if not base or base.startswith('xs:') or base in seen:
                break
            if base in ('string', 'double', 'float', 'boolean', 'integer',
                        'positiveInteger', 'nonNegativeInteger', 'anyURI', 'dateTime'):
                break
            seen.add(base)
            parent = self.named.get(base, {})
            if not parent:
                break
            # Facets from the more specific type win.
            for key, value in parent.items():
                merged.setdefault(key, value)
            merged['base'] = parent.get('base')

        resolved = {}
        base = merged.get('base', 'string')
        resolved['type'] = _friendly_type(base)
        for key in ('enum', 'min', 'minExclusive', 'max', 'maxExclusive', 'pattern'):
            if key in merged:
                value = merged[key]
                if key in ('min', 'max', 'minExclusive', 'maxExclusive'):
                    value = float(value)
                resolved[key] = value
        return resolved

    # -- schema element paths ---------------------------------------------
    def _type_node(self, element):
        """The inline definition of an element, or the named type it points at."""
        inline_simple = element.find(f'{XS}simpleType')
        if inline_simple is not None:
            return inline_simple
        inline_complex = element.find(f'{XS}complexType')
        if inline_complex is not None:
            return inline_complex

        declared = element.get('type')
        if declared:
            return self.namedNodes.get(declared.replace(XS, ''))

        return None

    def _type_of(self, element):
        """Describe an element's value space, resolving named types."""
        node = self._type_node(element)
        if node is None:
            return {'type': 'string'}

        if etree.QName(node).localname == 'complexType':
            # A container; only interesting if it wraps a simple value.
            extension = node.find(f'{XS}simpleContent/{XS}extension')
            if extension is None:
                return None
            info = {'base': extension.get('base', '').replace(XS, '')}
            return self.resolve(info)

        return self.resolve(self._describe(node))

    def element_paths(self):
        """Map normalised element path -> facets, following named types.

        The root element points at named complexTypes (``generalType``), not at
        inline definitions, so walking means resolving those names too. A
        ``(type, path)`` guard stops a recursive type from looping forever.
        """
        paths = {}

        def walk_children(node, path, seen):
            for child in node:
                if isinstance(child.tag, str) and etree.QName(child).localname in (
                        'element', 'sequence', 'choice', 'all', 'group'):
                    walk_element(child, path, seen)

        def walk_element(element, path, seen):
            if not isinstance(element.tag, str):
                return

            localname = etree.QName(element).localname
            if localname != 'element':
                # sequence/choice/all/group wrapper: descend, does not add a path step
                walk_children(element, path, seen)
                return

            name = element.get('name')
            if not name:
                return

            child_path = f'{path}/{name}'
            key = _normalise(child_path)
            node = self._type_node(element)

            info = self._type_of(element)
            if info is not None:
                entry = dict(info)
                if element.get('default') is not None:
                    entry['default'] = element.get('default')
                paths.setdefault(key, entry)

            if node is not None and etree.QName(node).localname == 'complexType':
                guard = (id(node), key)
                if guard in seen or len(key.split('/')) > 12:
                    return
                seen = seen | {guard}
                walk_children(node, child_path, seen)

        root = self.tree.getroot()
        walk_children(root, '', frozenset())
        return paths


BUILTIN_ALIASES = {
    'xs:string': 'string', 'xs:double': 'number', 'xs:float': 'number',
    'xs:boolean': 'boolean', 'xs:integer': 'integer',
    'xs:positiveInteger': 'positiveInteger',
    'xs:nonNegativeInteger': 'nonNegativeInteger',
    'xs:anyURI': 'string', 'xs:dateTime': 'string',
    'double': 'number', 'float': 'number', 'string': 'string',
    'boolean': 'boolean', 'integer': 'integer',
    'positiveInteger': 'positiveInteger',
    'nonNegativeInteger': 'nonNegativeInteger',
}


def _friendly_type(base):
    return BUILTIN_ALIASES.get(base, 'number' if base in ('positive', 'nonNegative', 'ratio') else 'string')


def _normalise(path):
    """Collapse per-instance paths and drop the document element.

    ``/regions/region[name="region0"]/...`` becomes ``/regions/region/...``,
    and ``/configuration`` is dropped because coredb addresses settings
    without it (``/general/solverType``).
    """
    path = re.sub(r'\[name="[^"]*"\]', '', path)
    return re.sub(r'^/configuration(?=/)', '', path)


def build():
    resolver = Resolver()
    schema_paths = resolver.element_paths()

    entries = {}

    def visit(element, path):
        if not isinstance(element.tag, str):
            return

        name = etree.QName(element).localname
        child_path = f'{path}/{name}' if path else f'/{name}'

        if len(element) == 0:
            key = _normalise(child_path)
            if key in entries:
                return

            info = dict(schema_paths.get(key, {}))
            entry = {
                'path': key,
                'type': info.get('type', 'string'),
                'default': (element.text or '').strip(),
            }
            for key_ in ('enum', 'min', 'minExclusive', 'max', 'maxExclusive', 'pattern'):
                if key_ in info:
                    entry[key_] = info[key_]
            if not entry['default'] and 'default' in info:
                entry['default'] = info['default']
            if info.get('default') is not None:
                entry['schemaDefault'] = info['default']

            entries[key] = entry
            return

        for child in element:
            visit(child, child_path)

    visit(etree.parse(str(DEFAULT_XML)).getroot(), '')

    return {
        'generatedFrom': [str(XSD.relative_to(ROOT)), str(DEFAULT_XML.relative_to(ROOT))],
        'schemaVersion': etree.parse(str(XSD)).getroot().get('version'),
        'settings': dict(sorted(entries.items())),
    }


def main():
    catalog = build()
    OUT.write_text(json.dumps(catalog, indent=2) + '\n', encoding='utf-8')

    settings = catalog['settings']
    print(f"wrote {OUT.relative_to(ROOT)}")
    print(f"  settings:      {len(settings)}")
    print(f"  with enums:    {sum(1 for s in settings.values() if 'enum' in s)}")
    print(f"  with bounds:   {sum(1 for s in settings.values() if 'min' in s or 'max' in s)}")
    print(f"  schema version {catalog['schemaVersion']}")
    return 0


if __name__ == '__main__':
    sys.exit(main())
