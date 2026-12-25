#!/usr/bin/env python
"""Report which MikroTik switch and port each device is plugged into."""

import os
import socket
import ssl
import sys
from collections import defaultdict

# Register NetAlertX directories
INSTALL_PATH = os.getenv('NETALERTX_APP', '/app')
sys.path.extend([f"{INSTALL_PATH}/server/plugins", f"{INSTALL_PATH}/server"])

from plugin_helper import Plugin_Objects, normalize_mac  # noqa: E402 [flake8 lint suppression]
from logger import mylog, Logger  # noqa: E402 [flake8 lint suppression]
from helper import get_setting_value  # noqa: E402 [flake8 lint suppression]
from const import logPath  # noqa: E402 [flake8 lint suppression]
import conf  # noqa: E402 [flake8 lint suppression]
from pytz import timezone  # noqa: E402 [flake8 lint suppression]
from librouteros import connect  # noqa: E402 [flake8 lint suppression]

conf.tz = timezone(get_setting_value('TIMEZONE'))
Logger(get_setting_value('LOG_LEVEL'))

pluginName = 'MTPORTS'
RESULT_FILE = os.path.join(logPath, 'plugins', f'last_result.{pluginName}.log')


def is_set(value):
    return value in (True, 'true', 'yes')


def split_host(entry):
    """'host' or 'host:port' -> (host, port or None)."""
    host, _, port = entry.strip().partition(':')
    return host, int(port) if port else None


def tls_wrapper(host, verify):
    context = ssl.create_default_context()
    if not verify:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return lambda sock: context.wrap_socket(sock, server_hostname=host)


def read_switch(entry, user, password, tls, verify, timeout):
    """Fetch everything locate() needs from one switch."""
    host, port = split_host(entry)
    options = {'ssl_wrapper': tls_wrapper(host, verify)} if tls else {}
    api = connect(host=host, username=user, password=password, timeout=timeout,
                  port=port or (8729 if tls else 8728), **options)
    try:
        def rows(path):
            return list(api(f'{path}/print'))

        interfaces = {str(i['name']): normalize_mac(i['mac-address'])
                      for i in rows('/interface') if i.get('mac-address')}
        address = socket.gethostbyname(host)
        management = next((str(a['interface']) for a in rows('/ip/address')
                           if str(a['address']).split('/')[0] == address), None)
        if management not in interfaces:
            raise ValueError(f'no interface with a MAC address holds {address}')

        return {
            'host': host,
            'name': str(rows('/system/identity')[0]['name']),
            # NetAlertX knows the switch by the MAC that answers ARP for this address.
            'mac': interfaces[management],
            'macs': set(interfaces.values()),
            'hosts': rows('/interface/bridge/host'),
            'neighbors': rows('/ip/neighbor'),
            'bonds': rows('/interface/bonding'),
        }
    finally:
        api.close()


def learned_hosts(switch):
    """MAC table entries for other devices, as (mac, port, vlan)."""
    for row in switch['hosts']:
        port = row.get('on-interface') or row.get('interface')
        if row.get('mac-address') and port and not any(
                is_set(row.get(flag)) for flag in ('local', 'disabled', 'invalid')):
            yield normalize_mac(row['mac-address']), str(port), str(row.get('vid') or '')


def neighbor_switches(switch, ports_by_mac):
    """Neighbors that forward traffic for others, as (mac, ports, is_gateway)."""
    bond_of = {member: str(bond['name']) for bond in switch['bonds']
               for member in str(bond.get('slaves', '')).split(',')}
    for row in switch['neighbors']:
        caps = set(str(row.get('system-caps-enabled') or row.get('system-caps') or '').split(','))
        # MNDP and CDP send no LLDP capabilities, so treat those neighbors as switches.
        if caps != {''} and not caps & {'bridge', 'wlan-ap'}:
            continue
        mac = normalize_mac(row['mac-address']) if row.get('mac-address') else ''
        ports = set(str(row.get('interface', '')).split(','))
        ports |= {bond_of[port] for port in ports if port in bond_of}
        yield mac, ports | ports_by_mac[mac], 'router' in caps and 'wlan-ap' not in caps


def locate(switches, manual_uplinks=()):
    """
    Return {mac: (switch, port, vlan)} for every device with one known port.

    A MAC shows up on every switch along its path, so ports that lead to another
    switch or access point are uplinks. On an uplink only the neighbor itself is
    reported, and only when it is the sole neighbor there.
    """
    switch_macs = set().union(*(switch['macs'] for switch in switches))
    seen = defaultdict(set)
    vlans = defaultdict(set)

    for index, switch in enumerate(switches):
        hosts = list(learned_hosts(switch))
        ports_by_mac = defaultdict(set)
        for mac, port, _ in hosts:
            ports_by_mac[mac].add(port)

        blocked = {port for host, port in manual_uplinks if host == switch['host']}
        blocked |= {port for mac, port, _ in hosts if mac in switch_macs}
        neighbors = defaultdict(set)
        for mac, ports, is_gateway in neighbor_switches(switch, ports_by_mac):
            for port in ports:
                neighbors[port].add(mac)
                # A gateway's parent is the internet, not a switch.
                if is_gateway or mac in switch_macs:
                    blocked.add(port)

        for mac, port, vlan in hosts:
            if port in blocked or (port in neighbors and neighbors[port] != {mac}):
                continue
            seen[mac].add((index, port))
            vlans[mac].add(vlan)

    located = {}
    for mac, places in seen.items():
        if len(places) > 1:
            names = ', '.join(sorted(f"{switches[i]['name']} {port}" for i, port in places))
            mylog('verbose', [f'[{pluginName}] Skipping {mac}, seen in several places: {names}'])
            continue
        index, port = next(iter(places))
        located[mac] = (switches[index], port, vlans[mac].pop() if len(vlans[mac]) == 1 else '')
    return located


def main():
    entries = get_setting_value('MTPORTS_HOSTS')
    uplinks = [tuple(part.strip() for part in uplink.split('=', 1))
               for uplink in get_setting_value('MTPORTS_UPLINKS') or []]
    if not entries or any(len(uplink) != 2 for uplink in uplinks):
        mylog('none', [f'[{pluginName}] ⚠ ERROR: set MTPORTS_HOSTS, and write each MTPORTS_UPLINKS entry as host=port'])
        return 1

    switches = []
    for entry in entries:
        try:
            switches.append(read_switch(
                entry,
                user=get_setting_value('MTPORTS_USER'),
                password=get_setting_value('MTPORTS_PASSWORD'),
                # A missing setting must not turn encryption or verification off.
                tls=get_setting_value('MTPORTS_TLS') is not False,
                verify=get_setting_value('MTPORTS_VERIFY_SSL') is not False,
                timeout=get_setting_value('MTPORTS_RUN_TIMEOUT')))
        except Exception as e:
            # Without this switch's MACs, its uplinks would look like device ports.
            mylog('none', [f'[{pluginName}] ⚠ ERROR: {entry}: {e}. No ports updated this run.'])
            return 1

    plugin_objects = Plugin_Objects(RESULT_FILE)
    for mac, (switch, port, vlan) in sorted(locate(switches, uplinks).items()):
        plugin_objects.add_object(
            primaryId=mac,
            # CurrentScan drops rows without an IP value; 'null' leaves the known IP alone.
            secondaryId='null',
            watched1=switch['name'],
            watched2=port,
            watched3=vlan or 'null',
            watched4=switch['mac'],
            foreignKey=mac)
    plugin_objects.write_result_file()
    mylog('verbose', [f'[{pluginName}] Located {len(plugin_objects)} devices on {len(switches)} switches'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
