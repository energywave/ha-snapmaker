# Snapmaker 2.0 for Home Assistant

Monitor and control a Snapmaker 2.0 (A150, A250, A350, also with enclosure) from Home Assistant, directly over the local network. No add-on, MQTT broker or long-lived access token needed.

The integration talks to the same HTTP API that Luban uses over Wi-Fi, and keeps the connection open, so the touchscreen shows the printer as connected instead of switching between connected and disconnected. A switch connects and disconnects Home Assistant whenever you want, because while connected the touchscreen only offers Disconnect.

<!-- ha-marketplace:exclude-start -->
## Installation

[![Open your Home Assistant instance and open this repository in the Marketplace.](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=energywave&repository=ha-snapmaker&category=integration)

1. Select the button above, or in Home Assistant go to **Marketplace**, open the menu and add `https://github.com/energywave/ha-snapmaker` as a custom repository of type **Integration**.
2. Download **Snapmaker 2.0**.
3. Go to **Settings > Devices & services > Add integration** and search for **Snapmaker 2.0**.

Manual installation: copy `custom_components/snapmaker` into the `custom_components` folder of your configuration and restart Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Setup

1. Enter the IP address of the printer (shown on the touchscreen under **Settings > Wi-Fi**) and the port, normally `8080`. If a printer answers on the network, its address is filled in for you.
2. The printer asks on its touchscreen to accept the connection. Accept it within 2 minutes.

That is all. The token the printer hands out is stored by the integration. If the printer ever forgets it, Home Assistant asks you to accept the connection again.

### Options

| Option | Default | Description |
| --- | --- | --- |
| Update interval | 10 s | How often the entities are updated (2 to 300 s). |
| Keep the connection open | On | Contacts the printer every 2 seconds. The printer closes a connection after about 5 seconds without requests; this keeps it open and the touchscreen shows it as connected. It is also how a Disconnect on the touchscreen is noticed. When off, the integration connects again at every update. |

The address can be changed later with **Reconfigure**.

## Connection

While Home Assistant is connected, the touchscreen of the printer is locked: it only offers **Disconnect**. The **Connection** switch decides whether Home Assistant is connected:

- **Off**: Home Assistant disconnects and stops contacting the printer, so the touchscreen is free. All other entities become unavailable.
- **On**: Home Assistant connects again, without asking on the touchscreen.
- **Disconnect on the touchscreen**: Home Assistant notices it and turns the switch off instead of connecting again. Turn it on to connect again. This needs the option *Keep the connection open*.

The state of the switch is kept across restarts, and it can be used in automations, for example to disconnect when a job ends.

## Entities

Entities are only created for what the printer reports: enclosure entities need the enclosure, dual extruder entities need the dual extruder. When you change the toolhead or connect the enclosure, the new entities appear at the next update, without restarting. Entities of a toolhead that is no longer mounted become unavailable, and work again when you mount it back.

### Sensors

| Entity | Description |
| --- | --- |
| Status | Job state: idle, starting, running, pausing, paused, stopping, stopped, finishing, completed. Its attributes tell which modules are connected (enclosure, rotary module, emergency stop button, air purifier). |
| Print status | Text the printer reports, for example `Printing`. |
| Progress | Job progress in %. |
| File name | File of the running job. |
| Elapsed time, Remaining time, Estimated time | Job durations. |
| Estimated end | When the job should end. |
| Nozzle temperature, Bed temperature | Current temperatures. With a dual extruder there is no single nozzle: Nozzle 1 and Nozzle 2 temperature instead. |
| Work speed | Current feed rate. |
| Current G-code line, Total G-code lines | Diagnostic. |
| Position X/Y/Z, Offset X/Y/Z | Diagnostic, in mm. |
| Toolhead | Diagnostic: extruder, dual extruder, laser or CNC. |
| Door openings | Diagnostic: how often the enclosure door was opened. |

### Binary sensors

Filament runout, Enclosure door, Homed (diagnostic).

### Controls

| Entity | Description |
| --- | --- |
| Pause job, Resume job, Stop job | Buttons. Refused when the job is not in a state where they make sense. |
| Load filament, Unload filament | Buttons, only when no job runs. |
| Z offset up, Z offset down | Buttons that move the Z offset by 0.05 mm during a job. |
| Nozzle target temperature, Bed target temperature | Numbers showing and changing the targets. With a dual extruder: Nozzle 1 and Nozzle 2 target temperature, set with G-code (`M104 T0`/`T1`) without changing the active nozzle. Sensors with the same targets exist as well, disabled on new installs. |
| Work speed factor | Number changing the speed factor in %. The printer does not report it, so it shows the last value set from Home Assistant. |
| Enclosure light | Light with brightness. |
| Enclosure fan | Fan with speed. |
| Connection | Switch: connect Home Assistant to the printer or free its touchscreen. See [Connection](#connection). |
| Door detection | Switch: pause the job when the enclosure door opens. |

### Actions

`snapmaker.send_gcode` sends G-code to a printer, one line at a time, and can return what the printer answers.

```yaml
action: snapmaker.send_gcode
data:
  config_entry_id: 0123456789abcdef0123456789abcdef
  gcode: M117 Hello
```

## Notes

- Only one connection at a time controls the printer. When Luban takes over the connection, Home Assistant may see it as a Disconnect and turn its connection switch off.
- The integration was tested on a Snapmaker 2.0 A350 with the enclosure, with the single and the dual extruder. Laser and CNC toolheads are recognized, but their specific values (laser power, spindle speed) are not shown yet.
- Download diagnostics from the device page when you open an issue; host, token and file name are removed from them.

## Development

```bash
pip install -r requirements_test.txt
pytest
```

Home Assistant only runs on Linux and macOS, so on Windows run the tests in WSL.

## License

MIT
