# MikroTik switch ports for NetAlertX

A [NetAlertX](https://github.com/netalertx/NetAlertX) plugin that shows which MikroTik switch and port each device is plugged into. Tested with NetAlertX 26.12.0 against simulated switches, not yet against real RouterOS hardware.

## Install

Mount the plugin folder into the NetAlertX container:

```yaml
volumes:
  - ./mikrotik_ports:/app/server/plugins/mikrotik_ports:ro
```

Then follow the [plugin README](mikrotik_ports/README.md) to set up the switches and NetAlertX.

## Test

```sh
uvx pytest test
```

`test/fake_routeros.py` serves a switch from a JSON file over the RouterOS API, for testing without hardware.

## License

GPL-3.0, the same as NetAlertX.
