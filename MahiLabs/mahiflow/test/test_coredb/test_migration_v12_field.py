"""Covers the v11 -> v12 migration's ``material`` monitor field.

That branch looks up the multiphase and species models to decide whether a
``material`` monitor reports a phase or a species. It searched with
``root.find('/models/...')``, which lxml reads as an absolute path that ignores
the root element - it warns today and would stop matching when the behaviour
changes. No fixture reached the branch, so it was never executed by the suite.
"""

from lxml import etree

from mahiflow.coredb import migrate

NS = 'http://www.mahilabs.com/flow'


def build(multiphase: str, species: str) -> etree._Element:
    return etree.fromstring(f'''
        <configuration xmlns="{NS}" version="11">
            <models>
                <multiphaseModels><model>{multiphase}</model></multiphaseModels>
                <speciesModels>{species}</speciesModels>
            </models>
            <monitors>
                <volumes>
                    <volume>
                        <field>
                            <field>material</field>
                            <fieldID>water</fieldID>
                        </field>
                    </volume>
                </volumes>
            </monitors>
        </configuration>
    ''')


def migrated_field(root):
    """Returns the (category, code name) written where the old field was."""
    migrate._version_11(root, None)

    volume = root.find('./monitors/volumes/volume', namespaces={'': NS})
    return (
        volume.find('fieldCategory', namespaces={'': NS}).text,
        volume.find('fieldCodeName', namespaces={'': NS}).text,
    )


def test_material_monitor_becomes_a_phase_when_multiphase_is_on():
    assert migrated_field(build(multiphase='mixture', species='off')) == ('phase', 'water')


def test_material_monitor_becomes_a_species_when_species_is_on():
    assert migrated_field(build(multiphase='off', species='on')) == ('specie', 'water')


def test_material_monitor_stays_basic_otherwise():
    assert migrated_field(build(multiphase='off', species='off')) == ('basic', 'material')
