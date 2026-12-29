# MQTT API Specification

GoodWe2MQTT uses a hierarchical topic structure based on the inverter serial number.

**Base Topic Pattern:** `<topic_prefix>/<serial_number>/`

By default, `<topic_prefix>` is `goodwe2mqtt`.

## Read Topics (Daemon -> Broker)

### 1. Runtime Data
- **Topic:** `goodwe2mqtt/<serial>/runtime_data`
- **Interval:** Configurable (`runtime_data_interval_seconds`)
- **Payload:** JSON object containing all available sensors from the inverter.
- **Example:**
  ```json
  {"timestamp": "2026-01-24T12:00:00", "vpv1": 450.5, "ppv": 3200, ...}
  ```

### 2. Fast Runtime Data
- **Topic:** `goodwe2mqtt/<serial>/fast_runtime_data`
- **Interval:** Configurable (`fast_runtime_data_interval_seconds`)
- **Payload:** Same format as Runtime Data, but published more frequently.

### 3. Grid Export Limit
- **Topic:** `goodwe2mqtt/<serial>/grid_export_limit`
- **Payload:** JSON object with current export limit.
  ```json
  {"grid_export_limit_watts": 5000, "serial_number": "...", "last_seen": "..."}
  ```

### 4. Operation Mode
- **Topic:** `goodwe2mqtt/<serial>/operation_mode`
- **Payload:** JSON object with current operation mode.
  ```json
  {"operation_mode": 1, "serial_number": "...", "last_seen": "..."}
  ```

### 5. EMS Mode
- **Topic:** `goodwe2mqtt/<serial>/ems_mode`
- **Payload:** JSON object with the current EMS mode and power limit.
  ```json
  {"ems_mode": 8, "ems_mode_name": "BATTERY_STANDBY", "ems_power_limit_watts": 0, "serial_number": "...", "last_seen": "..."}
  ```

### 6. Device Status
- **Topic:** `goodwe2mqtt/<serial>/status`, **retained**
- **Payload:** `online` while the inverter was read within three runtime intervals (at least 60 s); `offline` when it
  was not; `offline` as goodwe2mqtt's MQTT last will when goodwe2mqtt itself is gone. Plain text, not JSON.
- **Interval:** 30 seconds
- Until 2026-11-20 this was a JSON `"online"` every 30 s, sent even while the inverter could not be read, and never
  `offline`. A consumer of the old payload must read plain `online` / `offline` now.

---

## Control Topics (Broker -> Daemon)

### 1. Control Commands (Legacy JSON format)
- **Topic:** `goodwe2mqtt/<serial>/control`
- **Payload:** JSON object specifying the action.

The payload must be a valid JSON object (`{...}`); malformed JSON or a
non-object JSON value (e.g. a bare number, string, or array) is rejected and
logged as an error without affecting the inverter.

#### Actions:

- **Get Grid Export Limit:**
  `{"get_grid_export_limit_watts": 1}`
- **Set Grid Export Limit:**
  `{"set_grid_export_limit_watts": 3000}` (Value in Watts)
- **Get Operation Mode:**
  `{"get_operation_mode": 1}`
- **Set General Operation Mode:**
  `{"set_general_operation_mode": 1}`
- **Set Eco Discharge (Battery to Grid):**
  `{"set_eco_discharge_percent": 50}` (Value in % of rated power, 0–100)
- **Set Eco Charge (Grid to Battery):**
  `{"set_eco_charge_percent": 50, "target_battery_soc_percent": 80}` (Power % and Target SoC %)
- **Get EMS Mode:**
  `{"get_ems_mode": 1}`
- **Set EMS Mode:**
  `{"set_ems_mode": 8}` (integer value, see `EMSMode` enum below)
  `{"set_ems_mode": 12, "ems_power_limit_watts": 3000}` (with a power setpoint, 0 – 15000 W)

#### EMS Mode values (`goodwe.inverter.EMSMode`)

| Value | Name | Behaviour | `ems_power_limit_watts` |
|---|---|---|---|
| 1 | `AUTO` | Self-use; battery follows meter | Not used |
| 2 | `CHARGE_PV` | Charge from PV (priority) or Grid | Max charge W |
| 3 | `DISCHARGE_PV` | Discharge battery + PV surplus to grid | Max discharge W |
| 4 | `IMPORT_AC` | Charge from Grid (priority) or PV | Target charge W |
| 5 | `EXPORT_AC` | Sell to grid; PV preferred, battery tops up | Target export W |
| 6 | `CONSERVE` | Charge from PV only; no on-grid discharge | Not used |
| 7 | `OFF_GRID` | Forced off-grid operation | Not used |
| 8 | `BATTERY_STANDBY` | Battery idle (`P_battery = 0`) | Not used |
| 9 | `BUY_POWER` | Hold import at exactly `ems_power_limit_watts` W | Target import W |
| 10 | `SELL_POWER` | Hold export at exactly `ems_power_limit_watts` W | Target export W |
| 11 | `CHARGE_BATTERY` | Force charge at `ems_power_limit_watts` W | Target charge W |
| 12 | `DISCHARGE_BATTERY` | Force discharge at `ems_power_limit_watts` W | Target discharge W |

EMS mode is only meaningful when `work_mode` is General (0) or ECO (3).

---

### 2. Direct Setting Write (`/set/` topics)

Each writable inverter setting has a dedicated topic.  The daemon writes the
value to the inverter (with automatic retry / exponential backoff), then reads
the setting back and publishes the confirmed value on the matching state topic.

**Command Topic:** `goodwe2mqtt/<serial>/set/<setting_id>`  
**State Topic:**   `goodwe2mqtt/<serial>/state/<setting_id>`

Supported settings - **only these**. Any other `setting_id` is rejected and logged, and so is a
value outside its range; nothing is written. (The goodwe library underneath would write any
setting it knows, and any raw Modbus register under the name `modbus<register>`; the bridge does
not pass such names through.)

| `setting_id` | Description | Payload type | Valid values |
|---|---|---|---|
| `work_mode` | Operation mode | string or integer | `"General mode"` (0), `"Off grid mode"` (1), `"Backup mode"` (2), `"Eco mode"` (3) - set through the goodwe library's full mode switch, see below |
| `battery_charge_current_limit_amps` | Battery charge current **limit** (a setting, not the measured current) | number, 0.1 A steps | 0 – 25 (A) |
| `battery_discharge_current_limit_amps` | Battery discharge current **limit** | number, 0.1 A steps | 0 – 25 (A) |

`battery_charge_current_amps`, the old name of the charge limit, is still accepted on `/set/` and
`/get/`; the state is then published under both names. The inverter stores the current limits in
tenths of an amp (e.g. 18.5 A), so decimals are accepted and rounded to 0.1 A; the watt settings
take whole numbers.

Work mode, the Eco groups, the current limits and the export limit are saved to the inverter's flash (GoodWe's hybrid
Modbus map, 2025-03-28), so **every setting is read before it is written**, by `/set/` and by `/control` alike. When the
last write since the daemon's start was the same value and the registers still hold it, nothing is written and only the
state is published: a client may repeat a command as often as it likes, an Eco charge included. The value is written
when the registers hold another one or cannot be read, and always after the daemon's start, after another value and
after a failed write, because a register can read the previous value for minutes. **General is always written in full**:
it is also the command that clears a bad inverter state, so repeating it is how to repair one.

> **A current limit read back is the *effective* limit, not the configured one.** The inverter caps
> it with what the battery's BMS allows: a battery that accepts at most 18.5 A reads 18.5 A after
> 25 A is written, and the value falls to 0 A as the battery approaches its discharge safety limit.
> Do not save a read-back value to restore it later: restoring a 0 read near an empty battery would
> block discharging. Restore the configured value you intend (e.g. 25 A).
| `grid_export_limit_watts` | Grid export power limit | integer | 0 – 10000 (W) |
| `ems_mode` | EMS mode | string (name) or integer | `"BATTERY_STANDBY"`, `8`, etc. (see EMS Mode values above) |
| `ems_power_limit_watts` | EMS power setpoint | integer | 0 – 15000 (W) |

> **`work_mode` is never a raw register write.** goodwe2mqtt calls the goodwe library's
> `set_operation_mode`, which for General mode also resets the EMS mode to AUTO with a power limit
> of 0 (registers 47511/47512) and the battery mode parameter (47533). Writing register 47000 alone
> once left two GW10K-ET inverters charging their batteries from the grid at 10.6 kW (#18). The
> numbers are the library's `OperationMode` values; 4 (peak shaving) and 5 (self-use) are not offered.

**Examples:**

```bash
# Set operation mode to Eco mode (enables grid charging)
mosquitto_pub -h localhost -t goodwe2mqtt/SERIAL/set/work_mode -m "Eco mode"

# Set grid export limit to 5000 W
mosquitto_pub -h localhost -t goodwe2mqtt/SERIAL/set/grid_export_limit_watts -m "5000"

# Set the battery charge current limit to 10 A
mosquitto_pub -h localhost -t goodwe2mqtt/SERIAL/set/battery_charge_current_limit_amps -m "10"

# Set EMS mode to BATTERY_STANDBY (by name or raw integer)
mosquitto_pub -h localhost -t goodwe2mqtt/SERIAL/set/ems_mode -m "BATTERY_STANDBY"
mosquitto_pub -h localhost -t goodwe2mqtt/SERIAL/set/ems_mode -m "8"

# Set EMS power limit to 3000 W
mosquitto_pub -h localhost -t goodwe2mqtt/SERIAL/set/ems_power_limit_watts -m "3000"
```

### Reading a setting (`/get/` topics)

**Topic:** `goodwe2mqtt/<serial>/get/<setting_id>` (payload ignored), for the same settings as
`/set/`. The daemon reads the setting from the inverter and publishes it on the state topic, exactly
as after a write. Use it to learn the current value before changing it, e.g. to restore it later:

```bash
mosquitto_pub -h localhost -t goodwe2mqtt/SERIAL/get/battery_charge_current_limit_amps -n
mosquitto_sub -h localhost -t goodwe2mqtt/SERIAL/state/battery_charge_current_limit_amps -C 1
```

The state topic payload is a JSON object:
```json
{"work_mode": 3}
{"grid_export_limit_watts": 5000}
{"battery_charge_current_limit_amps": 10.0}
{"battery_discharge_current_limit_amps": 18.5}
```

> **Note:** `ems_mode` and `ems_power_limit_watts` are the exception — writes to
> these two `/set/` topics republish the full combined state on
> `goodwe2mqtt/<serial>/ems_mode` (see [EMS Mode](#5-ems-mode) above) rather
> than on a `/state/ems_mode` topic, so that the Home Assistant select and
> number entities share a single, always-consistent state source.

---

### 3. Home Assistant MQTT Discovery

**Published (read-only):** on every connection, retained, one sensor per device with the device's status as its
availability and **no command topic**: the inverter's PV power (`homeassistant/sensor/<serial>/ppv/config`, from
`runtime_data`) and the SEC1000S's grid power (`homeassistant/sensor/sec1000s_<serial>/meters_power_watts/config`,
from `telemetry`). A monitor that reads discovery (Home Assistant, the SmartHomeDesign EMS edge, REQ-081) finds each
device and whether it is online; nothing gains control. Prefix: `mqtt.ha_discovery_prefix`
(`G2M_MQTT_HA_DISCOVERY_PREFIX`, default `homeassistant`; empty: none).

**Not published:** the controllable entities below (`publish_ha_discovery()`). The method exists but nothing calls it;
publishing it would give any Home Assistant on the broker control of the batteries and the export limit.

| Entity | HA Component | Discovery topic |
|---|---|---|
| Operation Mode | `select` | `homeassistant/select/<serial>_work_mode/config` |
| Battery Charge Current Limit | `number` | `homeassistant/number/<serial>_battery_charge_current_amps/config` (unique_id kept from the old name) |
| Battery Discharge Current Limit | `number` | `homeassistant/number/<serial>_battery_discharge_current_limit_amps/config` |
| Grid Export Limit | `number` | `homeassistant/number/<serial>_grid_export_limit_watts/config` |
| EMS Mode | `select` | `homeassistant/select/<serial>_ems_mode/config` |
| EMS Power Limit | `number` | `homeassistant/number/<serial>_ems_power_limit_watts/config` |

---

## SEC1000S Energy Controller

The SEC1000S uses `goodwe2mqtt/sec1000s/<serial_number>/` as its base topic,
where `<serial_number>` is set via `G2M_SEC1000S_<N>_SERIAL_NUMBER`.

### Read Topics

| Topic | Interval | Payload |
|---|---|---|
| `goodwe2mqtt/sec1000s/<serial_number>/grid_export_limit` | `grid_export_limit_interval_seconds` | `{"control_mode": 3, "total_capacity_watts": 14000, "grid_export_limit_watts": 2500, "serial_number": "...", "effective_ceiling_watts": 9000, "last_seen": "..."}` |
| `goodwe2mqtt/sec1000s/<serial_number>/telemetry` | `telemetry_interval_seconds` | `{"v1": 240.0, ..., "meters_power_watts": 3084, "serial_number": "...", "last_seen": "..."}` |
| `goodwe2mqtt/sec1000s/<serial_number>/status` | 30 s, retained | `online` while its telemetry was read within three telemetry intervals (at least 60 s), `offline` when not, `offline` as the last will |

### Control Topic

**Topic:** `goodwe2mqtt/sec1000s/<serial_number>/control`

| Command | Payload |
|---|---|
| Set grid export limit | `{"set_grid_export_limit_watts": 1000}` |
| Get grid export limit | `{"get_grid_export_limit_watts": 1}` |

A set reads the device first. When it already holds the requested limit in VALUE mode (`control_mode` 3), nothing is
written and the read-back is published on `.../grid_export_limit`: the limit is a persistent setting of the SEC1000S,
the same one an installer makes in ProMate, with no timeout, so it never needs re-sending. Otherwise the limit is
written (cmd 0x42), VALUE mode armed (cmd 0x40) and the result verified by a read-back.

**Examples:**

```bash
# Set grid export limit to 1000 W
mosquitto_pub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/sec1000s/99000SEC235L0256/control \
  -m '{"set_grid_export_limit_watts":1000}'

# Ask the SEC1000S to report the current limit (reply arrives on the grid_export_limit topic)
mosquitto_pub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/sec1000s/99000SEC235L0256/control \
  -m '{"get_grid_export_limit_watts":1}'

# Listen to the SEC1000S grid export limit topic (verify the limit was accepted)
mosquitto_sub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/sec1000s/99000SEC235L0256/grid_export_limit

# Listen to SEC1000S telemetry (voltage, current, power per phase)
mosquitto_sub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/sec1000s/99000SEC235L0256/telemetry

# Listen to all SEC1000S topics at once
mosquitto_sub -h localhost -u mqtt_username -P mqtt_password \
  -t 'goodwe2mqtt/sec1000s/99000SEC235L0256/#'
```

---

## Useful mosquitto_sub Examples (GoodWe ET Inverters)

Replace `SERIAL` with the inverter serial number (matches `G2M_GOODWE_INVERTERS_<N>_SERIAL_NUMBER`).

```bash
# Listen to fast runtime data (updated every second by default)
mosquitto_sub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/SERIAL/fast_runtime_data

# Listen to regular runtime data
mosquitto_sub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/SERIAL/runtime_data

# Listen to grid export limit changes on the inverter
mosquitto_sub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/SERIAL/grid_export_limit

# Ask the inverter to report its current grid export limit
mosquitto_pub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/SERIAL/control \
  -m '{"get_grid_export_limit_watts":1}'

# Set the inverter grid export limit to 5000 W via /set/ topic
mosquitto_pub -h localhost -u mqtt_username -P mqtt_password \
  -t goodwe2mqtt/SERIAL/set/grid_export_limit_watts \
  -m '5000'

# Listen to all topics for one inverter
mosquitto_sub -h localhost -u mqtt_username -P mqtt_password \
  -t 'goodwe2mqtt/SERIAL/#'
```
