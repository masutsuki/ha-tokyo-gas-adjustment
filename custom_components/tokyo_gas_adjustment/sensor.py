"""Restorable price sensor with a monthly Tokyo timer and failure recovery."""

import asyncio
from contextlib import suppress
from datetime import datetime, timedelta, timezone
import logging
import math

from homeassistant.components.sensor import RestoreSensor
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_track_point_in_utc_time

from .client import fetch_price
from .const import SENSOR_NAME, UNIQUE_ID
from .parser import PAGE_URL, TOKYO, billing_dates, expected_month
from .schedule import next_monthly_update, startup_refresh_due

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([TokyoGasPrice()])


class TokyoGasPrice(RestoreSensor):
    _attr_should_poll = False
    _attr_name = SENSOR_NAME
    _attr_unique_id = UNIQUE_ID
    _attr_native_unit_of_measurement = "JPY/kWh"
    _attr_icon = "mdi:currency-jpy"

    def __init__(self):
        self._attr_native_value = None
        self._details = {}
        self._last_error = None
        self._last_attempt = None
        self._next_update = None
        self._retry_at = None
        self._unsub_timer = None
        self._refresh_task = None
        self._removed = False
        self._lock = asyncio.Lock()

    @property
    def available(self):
        return (self._attr_native_value is not None
                and self._details.get("price_month") == expected_month(datetime.now(TOKYO)))

    @property
    def extra_state_attributes(self):
        return {
            **self._details,
            "area": "東京電力エリア",
            "source_page": PAGE_URL,
            "schedule_timezone": "Asia/Tokyo",
            "next_update": self._next_update.isoformat() if self._next_update else None,
            "last_attempt": self._last_attempt,
            "last_error": self._last_error,
            "last_valid_price": self._attr_native_value,
        }

    async def async_added_to_hass(self):
        await super().async_added_to_hass()
        restored = await self.async_get_last_sensor_data()
        state = await self.async_get_last_state()
        if restored is not None:
            try:
                value = float(restored.native_value)
                if math.isfinite(value):
                    self._attr_native_value = value
            except (TypeError, ValueError):
                pass
        if state is not None:
            self._details = {
                key: state.attributes[key] for key in (
                    "price_month", "billing_start", "billing_end", "fuel_a",
                    "island_b", "source_pdf_url", "last_success",
                ) if key in state.attributes
            }
        self._schedule_next()
        saved_month = self._details.get("price_month") if self._attr_native_value is not None else None
        if startup_refresh_due(saved_month, datetime.now(TOKYO)):
            self._launch_refresh()

    @callback
    def _schedule_next(self):
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None
        if self._removed:
            return
        now = datetime.now(TOKYO)
        due = next_monthly_update(now)
        if self._retry_at is not None:
            due = min(due, max(now + timedelta(seconds=1), self._retry_at))
        self._next_update = due
        self._unsub_timer = async_track_point_in_utc_time(
            self.hass, self._timer_fired, due.astimezone(timezone.utc)
        )

    @callback
    def _timer_fired(self, _now):
        self._unsub_timer = None
        self._retry_at = None
        if not self._removed:
            # Publish expiry immediately while the new-cycle request is in flight.
            self.async_write_ha_state()
            self._launch_refresh()

    @callback
    def _launch_refresh(self):
        if self._refresh_task is None or self._refresh_task.done():
            self._refresh_task = self.hass.async_create_task(
                self._async_refresh_and_write(), "Tokyo Gas adjustment refresh"
            )

    async def _async_refresh_and_write(self):
        await self.async_update()
        if not self._removed:
            self.async_write_ha_state()

    async def async_update(self):
        async with self._lock:
            if self._removed:
                return
            self._last_attempt = datetime.now(TOKYO).isoformat(timespec="seconds")
            session = async_get_clientsession(self.hass)
            for attempt in range(3):
                try:
                    result, url = await fetch_price(
                        session, self.hass.async_add_executor_job, datetime.now(TOKYO)
                    )
                    if self._removed:
                        return
                    if result.price_month != expected_month(datetime.now(TOKYO)):
                        raise ValueError("The billing cycle changed while fetching")
                    first, last = billing_dates(result.price_month)
                    self._attr_native_value = float(result.total_ab)
                    self._details = {
                        "price_month": result.price_month,
                        "billing_start": first,
                        "billing_end": last,
                        "fuel_a": float(result.fuel_a),
                        "island_b": float(result.island_b),
                        "source_pdf_url": url,
                        "last_success": datetime.now(TOKYO).isoformat(timespec="seconds"),
                    }
                    self._last_error = None
                    self._retry_at = None
                    self._schedule_next()
                    return
                except Exception as err:
                    self._last_error = f"{type(err).__name__}: {err}"
                    if attempt < 2:
                        await asyncio.sleep((5, 15)[attempt])
            _LOGGER.error("Tokyo Gas adjustment update failed: %s", self._last_error)
            self._retry_at = datetime.now(TOKYO) + timedelta(hours=1)
            self._schedule_next()

    async def async_will_remove_from_hass(self):
        self._removed = True
        if self._unsub_timer is not None:
            self._unsub_timer()
            self._unsub_timer = None
        if self._refresh_task is not None and not self._refresh_task.done():
            self._refresh_task.cancel()
            with suppress(asyncio.CancelledError):
                await self._refresh_task
        await super().async_will_remove_from_hass()
