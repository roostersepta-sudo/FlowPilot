"""Guards the way configuration paths are resolved.

Callers write paths such as ``/general/solverType``. lxml reads a leading ``/``
as "from the document root, ignoring it" - it emits a ``FutureWarning`` saying
the behaviour will change, and when it does these lookups would stop finding
anything. The configuration accessors therefore rewrite the path to an explicit
relative one.

Without that rewrite every read of the configuration warns, and a future lxml
release would break the whole database. These tests fail if the rewrite is
removed or if a new absolute search is introduced.
"""

import warnings

import pytest

from mahiflow.coredb import coredb
from mahiflow.coredb.coredb import _relative


@pytest.fixture
def db():
    return coredb.createDB()


@pytest.mark.parametrize('path, expected', [
    ('/general/solverType', './general/solverType'),
    ('/regions/region', './regions/region'),
    ('general/solverType', 'general/solverType'),
    ('.//runConditions', './/runConditions'),
    ('//regions/region', '//regions/region'),  # already explicit, left alone
])
def test_paths_are_made_explicitly_relative(path, expected):
    assert _relative(path) == expected


def test_reading_the_configuration_does_not_warn(db):
    """A plain read used to emit FutureWarning on every call."""
    with warnings.catch_warnings():
        warnings.simplefilter('error', FutureWarning)
        assert db.getValue('/general/solverType') == 'pressureBased'
        assert db.getElements('/regions/region') == []


def test_elements_and_values_are_found(db):
    db.setValue('/runCalculation/runConditions/numberOfIterations', '250')

    assert db.getValue('/runCalculation/runConditions/numberOfIterations') == '250'
    assert db.getElement('./runCalculation/runConditions/numberOfIterations') is not None


def test_missing_items_still_raise_lookup_error(db):
    with pytest.raises(LookupError):
        db.getValue('/general/thisIsNotAValue')


def test_no_absolute_search_is_left_in_the_sources():
    """Catches a new ``find('/...')`` that would silently reintroduce the bug.

    Searches on ``self._schema`` are excluded: the XSD declares ``configuration``
    as a named global element, so that path is genuinely absolute and lxml does
    not warn about it.
    """
    import pathlib
    import re

    root = pathlib.Path(coredb.__file__).parent
    pattern = re.compile(r"\.(?:find|findall|iterfind)\(\s*f?'/")
    offenders = []
    for path in root.glob('*.py'):
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            if pattern.search(line) and '_schema' not in line:
                offenders.append(f'{path.name}:{number}: {line.strip()}')

    assert offenders == []


def test_the_suite_configured_warning_filter_is_not_blanket():
    """Guards the guard.

    pytest applies ``filterwarnings`` from pytest.ini *after* any ``-W`` flag on
    the command line, so ``pytest -W error::FutureWarning`` still ran with
    FutureWarning ignored and reported a clean run while the database was
    emitting warnings on every read. Keep the configured filter narrow.
    """
    import configparser
    import pathlib

    ini = pathlib.Path(coredb.__file__).parents[2] / 'pytest.ini'
    config = configparser.ConfigParser()
    config.read(ini)

    filters = config['pytest']['filterwarnings']
    blocking = ('ignore::FutureWarning', 'ignore::DeprecationWarning')

    assert not any(line.strip() == item
                   for line in filters.splitlines()
                   for item in blocking)


def test_schema_search_paths_are_deliberately_root_anchored(db):
    """The XSD lookups in getValue/validate are *not* the ElementPath bug.

    They go through ``xmlschema.XMLSchema``, whose schema root really is
    ``<configuration>``: a leading '/' anchors to it. Dropping the root element
    from the path -- the fix that was right for ``self._xmlTree`` -- would make
    these return None and silently disable unit checking and value validation.
    This pins the behaviour so a later cleanup does not "fix" it.
    """
    ns = {'': 'http://www.mahilabs.com/flow'}

    anchored = db._schema.find('/{http://www.mahilabs.com/flow}configuration/general/solverType',
                               namespaces=ns)
    relative = db._schema.find('/general/solverType', namespaces=ns)

    assert anchored is not None, 'the root-anchored lookup getValue relies on is broken'
    assert relative is None, 'xmlschema changed how a leading / is resolved'
