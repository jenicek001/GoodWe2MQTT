"""Per-inverter transport: UDP (AA55 / Modbus RTU over UDP, the first-generation WiFi/LAN
sticks) or Modbus TCP (WiFi/LAN Kit-20), chosen explicitly in the configuration."""
import os
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import goodwe2mqtt
from goodwe2mqtt import Goodwe_MQTT, resolve_inverter_transport


def _inverter(**transport):
    return Goodwe_MQTT(
        serial_number="SN1",
        ip_address="10.0.0.5",
        mqtt_broker_ip="127.0.0.1",
        mqtt_broker_port=1883,
        mqtt_username="",
        mqtt_password="",
        mqtt_topic_prefix="t",
        mqtt_control_topic_postfix="control",
        mqtt_runtime_data_topic_postfix="data",
        mqtt_runtime_data_interval_seconds=5,
        mqtt_fast_runtime_data_topic_postfix="fast",
        mqtt_fast_runtime_data_interval_seconds=1,
        mqtt_grid_export_limit_topic_postfix="limit",
        transport=transport or None,
    )


# --- resolving the configured transport -------------------------------------------------

def test_unset_protocol_keeps_udp_on_8899():
    """An existing configuration (no protocol) keeps today's behaviour."""
    t = resolve_inverter_transport({"serial_number": "SN1", "ip_address": "10.0.0.5"})
    assert t == {"protocol": "udp", "port": 8899, "timeout": 1.0, "retries": 3, "keep_alive": False}


def test_tcp_defaults_to_502_with_keep_alive():
    t = resolve_inverter_transport({"protocol": "tcp"})
    assert t["protocol"] == "tcp"
    assert t["port"] == 502
    assert t["keep_alive"] is True


def test_explicit_values_win():
    t = resolve_inverter_transport(
        {"protocol": "TCP", "port": "1502", "timeout": "3", "retries": "5", "keep_alive": "false"}
    )
    assert t == {"protocol": "tcp", "port": 1502, "timeout": 3.0, "retries": 5, "keep_alive": False}


@pytest.mark.parametrize("bad", [
    {"protocol": "auto"},
    {"protocol": "modbus"},
    {"protocol": "tcp", "port": "0"},
    {"protocol": "tcp", "port": "70000"},
    {"protocol": "tcp", "port": "abc"},
    {"protocol": "tcp", "timeout": "0"},
    {"protocol": "tcp", "timeout": "x"},
    {"protocol": "tcp", "retries": "x"},
    {"protocol": "tcp", "retries": "-1"},
    {"protocol": "tcp", "keep_alive": "maybe"},
])
def test_invalid_transport_is_rejected(bad):
    with pytest.raises(ValueError):
        resolve_inverter_transport(bad)


def test_udp_on_the_tcp_port_is_rejected():
    """goodwe picks the protocol from the port: UDP must stay on 8899, or it would silently
    speak Modbus TCP."""
    with pytest.raises(ValueError):
        resolve_inverter_transport({"protocol": "udp", "port": "502"})


def test_tcp_on_the_udp_port_is_rejected():
    with pytest.raises(ValueError):
        resolve_inverter_transport({"protocol": "tcp", "port": "8899"})


# --- environment variables -------------------------------------------------------------

def test_env_reads_per_inverter_transport():
    with patch.dict(os.environ, {
        "G2M_GOODWE_INVERTERS_0_SERIAL_NUMBER": "SN0",
        "G2M_GOODWE_INVERTERS_0_IP_ADDRESS": "10.0.0.5",
        "G2M_GOODWE_INVERTERS_1_SERIAL_NUMBER": "SN1",
        "G2M_GOODWE_INVERTERS_1_IP_ADDRESS": "10.0.0.6",
        "G2M_GOODWE_INVERTERS_1_PROTOCOL": "tcp",
        "G2M_GOODWE_INVERTERS_1_TIMEOUT": "3",
        "G2M_GOODWE_INVERTERS_1_RETRIES": "2",
        "G2M_GOODWE_INVERTERS_1_PORT": "502",
        "G2M_GOODWE_INVERTERS_1_KEEP_ALIVE": "true",
    }, clear=False):
        config = goodwe2mqtt.read_config("unused")
    inv0, inv1 = config["goodwe"]["inverters"][:2]
    assert inv0["transport"]["protocol"] == "udp"
    assert inv1["transport"] == {
        "protocol": "tcp", "port": 502, "timeout": 3.0, "retries": 2, "keep_alive": True,
    }


def test_env_invalid_protocol_stops_the_daemon():
    with patch.dict(os.environ, {
        "G2M_GOODWE_INVERTERS_0_SERIAL_NUMBER": "SN0",
        "G2M_GOODWE_INVERTERS_0_IP_ADDRESS": "10.0.0.5",
        "G2M_GOODWE_INVERTERS_0_PROTOCOL": "auto",
    }, clear=False):
        with pytest.raises(SystemExit):
            goodwe2mqtt.read_config("unused")


# --- connecting ------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_connect_udp_passes_the_udp_port():
    gw = _inverter()
    inv = MagicMock()
    with patch("goodwe.connect", new_callable=AsyncMock, return_value=inv) as connect:
        assert await gw.connect_inverter() is inv
    connect.assert_called_once_with(
        host="10.0.0.5", port=8899, family="ET", timeout=1.0, retries=3,
    )
    inv.set_keep_alive.assert_called_once_with(False)


@pytest.mark.asyncio
async def test_connect_tcp_passes_502_and_keeps_the_connection():
    gw = _inverter(protocol="tcp", timeout="3")
    inv = MagicMock()
    with patch("goodwe.connect", new_callable=AsyncMock, return_value=inv) as connect:
        assert await gw.connect_inverter() is inv
    connect.assert_called_once_with(
        host="10.0.0.5", port=502, family="ET", timeout=3.0, retries=3,
    )
    inv.set_keep_alive.assert_called_once_with(True)


@pytest.mark.asyncio
async def test_connect_never_falls_back_to_the_other_protocol():
    """A failed TCP connect is a failure; there is no UDP retry (no try-fail discovery)."""
    gw = _inverter(protocol="tcp")
    with patch("goodwe.connect", new_callable=AsyncMock, side_effect=OSError("refused")) as connect:
        assert await gw.connect_inverter() is None
    assert connect.call_count == 1
    assert connect.call_args.kwargs["port"] == 502


@pytest.mark.asyncio
async def test_str_names_the_transport():
    assert "tcp:502" in str(_inverter(protocol="tcp"))
