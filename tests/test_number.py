"""Tests for the number platform."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from homeassistant.core import HomeAssistant
from msmart.device import AirConditioner as AC

from custom_components.midea_ac.climate import MideaClimateACDevice
from custom_components.midea_ac.coordinator import MideaDeviceUpdateCoordinator
from custom_components.midea_ac.device_proxy import MideaDeviceProxy
from custom_components.midea_ac.number import (MideaFanSpeedNumber,
                                               MideaPowerOffTimerNumber,
                                               MideaPowerOnTimerNumber)


@pytest.mark.parametrize("value", [1.0, 22.0, 23.0, 99.0, 100.0])
async def test_custom_fan_speed_float(
    hass: HomeAssistant,
    value: float,
) -> None:
    """Number writes must leave climate fan mode readable before a refresh."""
    device = MideaDeviceProxy(AC("0.0.0.0", 0, 0))
    coordinator = MagicMock()
    coordinator.device = device
    coordinator.apply = AsyncMock()
    number = MideaFanSpeedNumber(coordinator)
    climate = MideaClimateACDevice(hass, coordinator, {})

    await number.async_set_native_value(value)

    assert isinstance(device.fan_speed, int)
    assert device.fan_speed == value
    assert number.native_value == value
    expected_mode = (
        device.fan_speed.name.lower()
        if isinstance(device.fan_speed, AC.FanSpeed) else "custom"
    )
    assert climate.fan_mode == expected_mode
    coordinator.apply.assert_awaited_once_with()


@pytest.mark.parametrize("speed,expected", [
    (AC.FanSpeed.AUTO, None),
    (102, None),
    (AC.FanSpeed.MAX, 100),
    (100, 100),
    (AC.FanSpeed.LOW, 40),
    (30, 30),
])
def test_fan_speed_percentage_excludes_auto(speed, expected) -> None:
    """Auto is a sentinel; manual 100 percent is a distinct valid speed."""
    coordinator = MagicMock()
    coordinator.device.fan_speed = speed
    coordinator.device.FanSpeed = AC.FanSpeed
    number = MideaFanSpeedNumber(coordinator)

    assert number.native_value == expected


async def test_manual_speed_can_be_selected_from_auto() -> None:
    """An unknown number value in Auto must not prevent a manual write."""
    device = MideaDeviceProxy(AC("0.0.0.0", 0, 0))
    coordinator = MagicMock()
    coordinator.device = device
    coordinator.apply = AsyncMock()
    number = MideaFanSpeedNumber(coordinator)
    device.fan_speed = AC.FanSpeed.AUTO

    assert number.native_value is None
    await number.async_set_native_value(100.0)

    assert number.native_value == 100
    assert device.fan_speed != AC.FanSpeed.AUTO
    coordinator.apply.assert_awaited_once_with()


async def test_timers_set_together(hass: HomeAssistant) -> None:
    """Both timers must reach the device when the second is set mid-write."""
    device = AC("0.0.0.0", 0, 0)
    coordinator = MideaDeviceUpdateCoordinator(hass, device)
    on_timer = MideaPowerOnTimerNumber(coordinator)
    off_timer = MideaPowerOffTimerNumber(coordinator)
    sending = asyncio.Event()
    release = asyncio.Event()
    sent = []

    async def send(cmd) -> list:
        sent.append((cmd.on_timer, cmd.off_timer, cmd.timer_valid))
        sending.set()
        await release.wait()
        return []

    async def set_off_timer() -> None:
        await sending.wait()
        write = asyncio.create_task(off_timer.async_set_native_value(30.0))
        await asyncio.sleep(0)
        release.set()
        await write

    try:
        with patch.object(device, "_send_commands_get_responses", send), patch.object(device, "refresh"):
            async with asyncio.timeout(5):
                await asyncio.gather(on_timer.async_set_native_value(90.0), set_off_timer())
    finally:
        await coordinator.async_shutdown()

    assert sent == [(90, 0, True), (90, 30, True)]


@pytest.mark.parametrize("power", [True, False])
def test_timer_availability(power) -> None:
    """The power-on timer must be usable while the unit is off."""
    coordinator = MagicMock()
    coordinator.device.online = True
    coordinator.device.power_state = power

    assert MideaPowerOnTimerNumber(coordinator).available
    assert MideaPowerOffTimerNumber(coordinator).available == power
