"""Tests for deciding which switch and port a device is on."""

import importlib.util
import sys
import types
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest


def _load():
    def normalize_mac(mac):
        return mac.strip().lower().replace('-', ':')

    stubs = {
        'plugin_helper': {'Plugin_Objects': MagicMock(), 'normalize_mac': normalize_mac},
        'logger': {'mylog': MagicMock(), 'Logger': MagicMock()},
        'helper': {'get_setting_value': MagicMock(return_value='UTC')},
        'const': {'logPath': '/tmp'},
        'conf': {'tz': None},
        'pytz': {'timezone': MagicMock()},
        'librouteros': {'connect': MagicMock()},
    }
    modules = {}
    for name, attributes in stubs.items():
        modules[name] = types.ModuleType(name)
        vars(modules[name]).update(attributes)
    path = Path(__file__).resolve().parents[1] / 'mikrotik_ports' / 'mikrotik_ports.py'
    spec = importlib.util.spec_from_file_location('mikrotik_ports', path)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


plugin = _load()

CORE, DIST = '02:00:00:00:00:0a', '02:00:00:00:00:0b'
PC, CAMERA, AP, PHONE, GATEWAY, OTHER = (f'02:00:00:00:01:0{i}' for i in range(1, 7))


def host(mac, port, vid=50, **extra):
    return {'mac-address': mac.upper(), 'on-interface': port, 'vid': vid, 'local': False, **extra}


def neighbor(mac, interface, caps=''):
    return {'mac-address': mac.upper(), 'interface': interface, 'system-caps-enabled': caps}


def switch(name, mac, hosts, neighbors=(), bonds=()):
    return {'host': name, 'name': name, 'mac': mac, 'macs': {mac},
            'hosts': hosts, 'neighbors': list(neighbors), 'bonds': list(bonds)}


def places(*switches, uplinks=()):
    return {mac: (found['name'], port, vlan)
            for mac, (found, port, vlan) in plugin.locate(switches, uplinks).items()}


def test_device_is_reported_only_on_the_switch_it_is_plugged_into():
    core = switch('core', CORE, [host(DIST, 'sfp1'), host(PC, 'sfp1'), host(CAMERA, 'ether2', 20)])
    dist = switch('dist', DIST, [host(CORE, 'sfp1'), host(CAMERA, 'sfp1', 20), host(PC, 'ether7')])
    assert places(core, dist) == {PC: ('dist', 'ether7', '50'), CAMERA: ('core', 'ether2', '20')}


def test_access_point_is_reported_but_not_its_clients():
    core = switch('core', CORE, [host(AP, 'ether3'), host(PHONE, 'ether3')],
                  [neighbor(AP, 'ether3,bridge', 'bridge,wlan-ap,router')])
    assert places(core) == {AP: ('core', 'ether3', '50')}


def test_port_with_several_neighbors_reports_nothing():
    core = switch('core', CORE, [host(AP, 'ether3'), host(OTHER, 'ether3')],
                  [neighbor(AP, 'ether3', 'bridge'), neighbor(OTHER, 'ether3', 'bridge')])
    assert places(core) == {}


def test_gateway_port_reports_nothing():
    core = switch('core', CORE, [host(GATEWAY, 'ether1'), host(PC, 'ether1')],
                  [neighbor(GATEWAY, 'ether1', 'bridge,router')])
    assert places(core) == {}


def test_neighbor_without_capabilities_is_a_switch_but_an_end_device_is_not():
    core = switch('core', CORE, [host(OTHER, 'ether1'), host(PC, 'ether1'), host(CAMERA, 'ether2')],
                  [neighbor(OTHER, 'ether1'), neighbor(CAMERA, 'ether2', 'station-only')])
    assert places(core) == {OTHER: ('core', 'ether1', '50'), CAMERA: ('core', 'ether2', '50')}


def test_neighbor_on_a_bond_member_marks_the_bond_as_uplink():
    core = switch('core', CORE, [host(PC, 'bond1')], [neighbor(OTHER, 'sfp1', 'bridge')],
                  [{'name': 'bond1', 'slaves': 'sfp1,sfp2'}])
    assert places(core) == {}


def test_neighbor_seen_on_the_bridge_is_traced_to_its_port():
    core = switch('core', CORE, [host(OTHER, 'ether4'), host(PC, 'ether4')], [neighbor(OTHER, 'bridge')])
    assert places(core) == {OTHER: ('core', 'ether4', '50')}


def test_manual_uplink_applies_to_one_switch():
    core = switch('core', CORE, [host(PC, 'ether5')])
    dist = switch('dist', DIST, [host(CAMERA, 'ether5')])
    assert places(core, dist, uplinks=[('core', 'ether5')]) == {CAMERA: ('dist', 'ether5', '50')}


def test_ambiguous_and_local_entries_are_skipped():
    core = switch('core', CORE, [host(PC, 'ether1'), host(PC, 'ether2'),
                                 host(OTHER, 'bridge', local=True), host(PHONE, 'ether3', disabled=True)])
    assert places(core) == {}


def test_device_on_several_vlans_has_no_single_vlan():
    core = switch('core', CORE, [host(PC, 'ether1', 50), host(PC, 'ether1', 86)])
    assert places(core) == {PC: ('core', 'ether1', '')}


@pytest.mark.parametrize('missing, expected', [('', True), (False, False)])
def test_tls_is_only_disabled_explicitly(missing, expected):
    settings = {'MTPORTS_HOSTS': ['core'], 'MTPORTS_TLS': missing, 'MTPORTS_VERIFY_SSL': missing}
    with patch.object(plugin, 'get_setting_value', side_effect=lambda key: settings.get(key, '')), \
            patch.object(plugin, 'read_switch', side_effect=OSError('unreachable')) as read:
        assert plugin.main() == 1
    assert read.call_args.kwargs['tls'] is expected
    assert read.call_args.kwargs['verify'] is expected


def test_one_unreachable_switch_stops_the_run():
    settings = {'MTPORTS_HOSTS': ['core', 'dist']}
    with patch.object(plugin, 'get_setting_value', side_effect=lambda key: settings.get(key, '')), \
            patch.object(plugin, 'read_switch', side_effect=[switch('core', CORE, []), OSError('down')]), \
            patch.object(plugin, 'Plugin_Objects') as objects:
        assert plugin.main() == 1
    objects.assert_not_called()
