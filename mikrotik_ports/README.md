## Overview

Shows which MikroTik switch and port each device is plugged into. The plugin reads the MAC tables and neighbor lists of your RouterOS switches over the RouterOS API, then fills in the parent device, parent port, and VLAN of devices NetAlertX already knows.

It never creates devices or marks them online.

### Set up the switches

Run this on every RouterOS switch, with your own password and the address of your NetAlertX host:

```routeros
/user group add name=netalertx policy=read,api
/user add name=netalertx group=netalertx password="CHANGE-ME" address=192.168.88.10/32
```

By default, the plugin connects over TLS and checks the certificate. For each switch, you need:

- `api-ssl` enabled, with a certificate that includes the address you list in `MTPORTS_HOSTS`.
- A certificate authority the NetAlertX container trusts. For a private one, set the `SSL_CERT_FILE` environment variable to its PEM file.

### Set up NetAlertX

> [!WARNING]
> Give this plugin the same schedule as your main device scan, such as `ARPSCAN_RUN_SCHD`. If it runs without that scan, NetAlertX marks your devices offline until the next one.

| Setting | Value |
|---|---|
| `MTPORTS_RUN` | `schedule` |
| `MTPORTS_RUN_SCHD` | The same as your main device scan |
| `MTPORTS_HOSTS` | Every RouterOS switch, as `host` or `host:port`. Use the address NetAlertX knows the switch by. |
| `MTPORTS_USER`, `MTPORTS_PASSWORD` | The login you created |
| `MTPORTS_TLS`, `MTPORTS_VERIFY_SSL` | Leave enabled |
| `MTPORTS_UPLINKS` | Usually empty. See [Uplinks](#uplinks). |

If you use `APP_CONF_OVERRIDE`, also put `MTPORTS_RUN='schedule'` in `app.conf`. NetAlertX chooses which plugins to load before it applies overrides.

### Use with the UniFi plugin

`UNIFIAPI` also sets the parent device. Remove `devParentMAC` from `UNIFIAPI_SET_ALWAYS` so that it only fills in devices this plugin can't locate, such as wireless clients. The tradeoff is that a client's access point no longer updates when it roams.

### Uplinks

A MAC address appears on every switch along its path, so the plugin ignores ports that lead to another switch, access point, or gateway. It detects them from the MAC addresses of the switches in `MTPORTS_HOSTS`, and from neighbor discovery (LLDP, MNDP, and CDP).

If devices behind another switch all show the same port, that switch isn't being detected. Add the port to `MTPORTS_UPLINKS` as `host=port`, for example `192.168.88.2=ether5`. Write the host as you did in `MTPORTS_HOSTS`, without the API port.

### Limits

- Devices behind a switch that doesn't run RouterOS get no port. The switch or access point itself does, if it's the only neighbor on its port.
- A server that announces itself as a bridge over LLDP is treated as a switch, so its virtual machines get no port.
- Devices on a bonded link show the name of the bond.
- A device seen on several ports is skipped until only one remains.
- If any switch can't be read, the run stops and existing values stay as they are. Without that switch, its uplinks would look like device ports.
- A device keeps its last known port after it is unplugged.
