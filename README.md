# GoodWe2MQTT
Daemon to read runtime data and configure GoodWe Inverters reporting and control via MQTT.
It is based on GoodWe project https://github.com/marcelblijleven/goodwe

SEC1000S protocol reverse-engineering sourced from https://github.com/jozef-moravcik-homeassistant/GoodWe-SEC1000S

Each inverter is reached over **UDP 8899** (first-generation WiFi/LAN sticks) or **Modbus TCP 502**
(WiFi/LAN Kit-20), set per inverter with `G2M_GOODWE_INVERTERS_<n>_PROTOCOL`; see
[Choosing the protocol](docs/docker.md#choosing-the-protocol).

## Documentation
- [Docker Deployment Guide](docs/docker.md)
- [Architecture](docs/architecture.md)
- [Dependency Management](docs/dependency_management.md)
- [MQTT API Specification](docs/mqtt_api.md)
- [EMS Mode Usage Guide](docs/ems_mode_usage.md)
- [Contributing Guidelines](CONTRIBUTING.md)
