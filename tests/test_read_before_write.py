"""Every inverter setting is read before it is written, and not written when the inverter already holds it: work mode,
Eco groups and limits are saved to the inverter's flash. General is the exception: it is the full command that clears a
bad state (SmartHomeDesign-EMS #105), so it is always written.

The real goodwe ET class runs here over a fake register bank; no network."""
import goodwe2mqtt  # noqa: I001 - goodwe2mqtt before conftest, as in the other test modules
from unittest.mock import AsyncMock, patch

import pytest
from goodwe.et import ET
from goodwe.exceptions import RequestFailedException
from goodwe.inverter import OperationMode
from test_battery_limits_and_allowlist import make_gw

WORK_MODE, EMS_MODE, CLEAR = 47000, 47511, 47533
CHARGE_A, DISCHARGE_A = 45353, 45355
ECO_1 = range(47547, 47553)


class Response:
    def __init__(self, data):
        self.data, self.at = data, 0

    def response_data(self):
        return self.data

    def seek(self, _address):
        self.at = 0

    def read(self, n):
        self.at += n
        return self.data[self.at - n:self.at]


class Bank:
    """The inverter's registers; `written` lists every register written."""
    def __init__(self):
        self.regs, self.written, self.fail_reads, self.fail_writes, self.frozen = {}, [], False, False, {}

    async def run(self, cmd):
        kind, reg, arg = cmd
        if kind == "read":
            if self.fail_reads:
                raise RequestFailedException("timeout", 1)
            return Response(b"".join(self.frozen.get(r, self.regs.get(r, 0)).to_bytes(2, "big")
                                     for r in range(reg, reg + arg)))
        if self.fail_writes:
            raise RequestFailedException("timeout", 1)
        words = [arg & 0xFFFF] if kind == "write" else [int.from_bytes(arg[i:i + 2], "big")
                                                        for i in range(0, len(arg), 2)]
        for i, w in enumerate(words):
            self.regs[reg + i] = w
            self.written.append(reg + i)
        return Response(b"")

    def take(self):
        out, self.written = self.written, []
        return out


@pytest.fixture
async def site(monkeypatch):
    bank, inv = Bank(), ET("test.invalid", 8899)
    inv.serial_number, inv.arm_version = "TEST_SN", 34
    inv._settings.update({x.id_: x for x in ET._ET__settings_arm_fw_19})      # Eco groups at 47547 (ARM 19 and newer)
    inv._read_command = lambda reg, n: ("read", reg, n)
    inv._write_command = lambda reg, v: ("write", reg, v)
    inv._write_multi_command = lambda reg, data: ("multi", reg, data)
    inv._read_from_socket = bank.run
    inv.set_keep_alive = lambda _on: None
    monkeypatch.setattr(goodwe2mqtt.asyncio, "sleep", AsyncMock())
    gw = make_gw()
    with patch("goodwe.connect", new_callable=AsyncMock, return_value=inv), \
         patch.object(gw, "send_mqtt_response", new_callable=AsyncMock) as pub:
        await gw.connect_inverter()
        gw.published = lambda: [c.args[1] for c in pub.await_args_list]
        yield gw, inv, bank


async def eco(inv, percent=14):
    await inv.set_operation_mode(OperationMode.ECO_CHARGE, eco_mode_power=percent, eco_mode_soc=100)


@pytest.mark.asyncio
@pytest.mark.parametrize("name,reg", [("battery_charge_current_limit_amps", CHARGE_A),
                                      ("battery_discharge_current_limit_amps", DISCHARGE_A)])
async def test_a_repeated_limit_is_written_once_and_its_state_published_each_time(site, name, reg):
    gw, _inv, bank = site
    await gw.handle_set_message(name, "25")
    assert bank.take() == [reg]                                   # the first after a start is always written
    await gw.handle_set_message(name, "25")
    assert bank.take() == []
    assert gw.published() == [{name: 25.0}, {name: 25.0}]


@pytest.mark.asyncio
async def test_a_setting_changed_by_something_else_is_written_again(site):
    gw, _inv, bank = site
    await gw.handle_set_message("battery_charge_current_limit_amps", "0")
    bank.regs[CHARGE_A] = 250
    bank.take()
    await gw.handle_set_message("battery_charge_current_limit_amps", "0")
    assert bank.take() == [CHARGE_A]


@pytest.mark.asyncio
async def test_a_stale_reading_after_another_value_does_not_hide_the_new_one(site):
    """25 A, then 0 A, and the register still reads 25 A for minutes: a new 25 A must be written."""
    gw, _inv, bank = site
    await gw.handle_set_message("battery_charge_current_limit_amps", "25")
    bank.frozen[CHARGE_A] = 250
    await gw.handle_set_message("battery_charge_current_limit_amps", "0")
    bank.take()
    await gw.handle_set_message("battery_charge_current_limit_amps", "25")
    assert bank.take() == [CHARGE_A]
    for task in list(gw._confirm_tasks.values()):
        await task


@pytest.mark.asyncio
async def test_after_a_failed_write_or_a_failed_reading_the_value_is_written(site):
    gw, _inv, bank = site
    await gw.handle_set_message("battery_charge_current_limit_amps", "25")
    bank.fail_writes = True
    await gw.handle_set_message("battery_charge_current_limit_amps", "0")      # may have reached the inverter
    bank.fail_writes = False
    bank.take()
    await gw.handle_set_message("battery_charge_current_limit_amps", "25")
    assert bank.take() == [CHARGE_A]
    bank.fail_reads = True
    await gw.handle_set_message("battery_charge_current_limit_amps", "25")
    assert bank.take() == [CHARGE_A]
    for task in list(gw._confirm_tasks.values()):
        await task


@pytest.mark.asyncio
async def test_a_repeated_eco_charge_writes_nothing_that_is_saved_to_flash(site):
    _gw, inv, bank = site
    await eco(inv)
    first = bank.take()
    assert set(ECO_1) <= set(first) and WORK_MODE in first
    await eco(inv)
    assert set(bank.take()) <= {EMS_MODE, EMS_MODE + 1}           # the EMS mode registers are not saved to flash


@pytest.mark.asyncio
async def test_another_eco_power_writes_only_the_group_and_eco_after_general_only_the_work_mode(site):
    _gw, inv, bank = site
    volatile = {EMS_MODE, EMS_MODE + 1, CLEAR}
    await eco(inv, 14)
    bank.take()
    await eco(inv, 20)
    assert set(bank.take()) - volatile == set(ECO_1)
    await inv.set_operation_mode(OperationMode.GENERAL)
    bank.take()
    await eco(inv, 20)
    assert set(bank.take()) - volatile == {WORK_MODE}
    assert bank.regs[WORK_MODE] == 3


@pytest.mark.asyncio
async def test_general_is_always_written_in_full(site):
    """General heals a bad state, so a reading that says General is already set never stops it."""
    gw, inv, bank = site
    for _ in range(2):
        await inv.set_operation_mode(OperationMode.GENERAL)
        assert bank.take() == [WORK_MODE, EMS_MODE, EMS_MODE + 1, CLEAR]
    await gw.handle_set_message("work_mode", "General mode")
    assert bank.take() == [WORK_MODE, EMS_MODE, EMS_MODE + 1, CLEAR]
    await gw.handle_set_message("battery_charge_current_limit_amps", "25")
    bank.take()
    await gw.handle_set_message("battery_charge_current_limit_amps", "25")
    assert bank.take() == []                                      # the exception ends with General
