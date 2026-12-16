"""Offline tests. HA interfaces are simulated; no PDF fixtures are stored."""

import asyncio
from datetime import datetime
from decimal import Decimal
import importlib
import importlib.util
import json
from pathlib import Path
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components/tokyo_gas_adjustment"
# Load the pure parsers without executing HA's integration entry point.
PACKAGE = "custom_components.tokyo_gas_adjustment"
package = types.ModuleType(PACKAGE)
package.__path__ = [str(COMPONENT)]
sys.modules[PACKAGE] = package
parser = importlib.import_module(PACKAGE + ".parser")
client = importlib.import_module(PACKAGE + ".client")
schedule = importlib.import_module(PACKAGE + ".schedule")

NOTICE = '2027年1月分の調整単価(税込)\n東京電力エリア -5.32円/kWh ー -5.32円/kWh'
HTML = '<p>最新の燃料費調整単価は、<a href="/changed/notice_2027_01_final.pdf"><span>こちら</span></a></p>'
ARCHIVE = '<h4>2027年</h4><p><a href="/changed/january.pdf">1月分</a></p><h4>2026年</h4><p><a href="/changed/december.pdf">12月分</a></p>'
NOW = datetime.fromisoformat("2026-12-17T06:00:00+09:00")


class ParserTests(unittest.TestCase):
    def test_dynamic_filename(self):
        self.assertEqual(parser.latest_pdf_url(HTML),
                         'https://home.tokyo-gas.co.jp/changed/notice_2027_01_final.pdf')
        self.assertEqual(parser.archive_pdf_url(ARCHIVE, '2026-12'),
                         'https://home.tokyo-gas.co.jp/changed/december.pdf')

    def test_ignores_script_and_wrong_links(self):
        html = '<script>最新の燃料費調整単価は、<a href="/bad.pdf"></a></script>' + HTML
        self.assertTrue(parser.latest_pdf_url(html).endswith('notice_2027_01_final.pdf'))
        for body in ('<a href="/old.pdf">old</a>', HTML + HTML,
                     HTML.replace('/changed/notice_2027_01_final.pdf', 'https://example.test/notice.pdf')):
            with self.assertRaises(ValueError):
                parser.latest_pdf_url(body)

    def test_tokyo_total(self):
        price = parser.parse_layout(NOTICE)
        self.assertEqual(price.price_month, '2027-01')
        self.assertEqual(price.total_ab, Decimal('-5.32'))
        self.assertEqual(price.island_b, Decimal(0))

    def test_nonzero_b_unicode_and_fullwidth(self):
        price = parser.parse_layout('２０２７年２月分\n東京電力エリア −5.62円/kWh 0.03円/kWh −5.59円/kWh')
        self.assertEqual(price.total_ab, Decimal('-5.59'))
        self.assertEqual(price.island_b, Decimal('0.03'))

    def test_zero_and_positive_prices(self):
        self.assertEqual(parser.parse_layout('2027年1月分\n東京電力エリア 0.00円/kWh ー 0.00円/kWh').total_ab, 0)
        self.assertEqual(parser.parse_layout('2027年1月分\n東京電力エリア 4.89円/kWh ー 4.89円/kWh').total_ab, Decimal('4.89'))

    def test_wrong_row_or_total_or_month_rejected(self):
        for notice in (NOTICE.replace('-5.32円/kWh', '-4.32円/kWh', 1),
                       NOTICE.replace('東京電力', '北海道電力'),
                       NOTICE + '\n東京電力エリア -5.32円/kWh ー -5.32円/kWh',
                       NOTICE.replace('1月分', '13月分'),
                       NOTICE + '\n2027年2月分',
                       '2027年1月分\n東京電力エリア 低圧 62,500円/kl'):
            with self.assertRaises(ValueError):
                parser.parse_layout(notice)
        with self.assertRaises(ValueError):
            parser.parse_pdf(b'<html>Server error</html>')

    def test_expected_month_and_billing_dates(self):
        for stamp, month in (
            ('2026-12-09T23:59:59+09:00', '2026-12'),
            ('2026-12-10T00:05:00+09:00', '2027-01'),
            ('2027-01-09T23:59:59+09:00', '2027-01'),
            ('2027-01-10T00:05:00+09:00', '2027-02'),
            ('2026-12-09T15:05:00+00:00', '2027-01'),
        ):
            self.assertEqual(parser.expected_month(datetime.fromisoformat(stamp)), month)
        self.assertEqual(parser.billing_dates('2027-01'), ('2026-12-10', '2027-01-09'))


class ScheduleTests(unittest.TestCase):
    def test_next_due_and_year_rollover(self):
        for stamp, expected in (
            ('2026-12-09T23:59:59+09:00', '2026-12-10T00:05:00+09:00'),
            ('2026-12-10T00:04:59+09:00', '2026-12-10T00:05:00+09:00'),
            ('2026-12-10T00:05:00+09:00', '2027-01-10T00:05:00+09:00'),
            ('2026-12-17T06:00:00+09:00', '2027-01-10T00:05:00+09:00'),
            ('2027-02-28T00:00:00+09:00', '2027-03-10T00:05:00+09:00'),
        ):
            self.assertEqual(schedule.next_monthly_update(datetime.fromisoformat(stamp)).isoformat(), expected)

    def test_non_tokyo_host_timezone(self):
        actual = schedule.next_monthly_update(datetime.fromisoformat('2026-12-09T07:00:00-08:00'))
        self.assertEqual(actual.isoformat(), '2026-12-10T00:05:00+09:00')

    def test_startup_waits_until_0005(self):
        self.assertFalse(schedule.startup_refresh_due(None, datetime.fromisoformat('2027-01-10T00:02:00+09:00')))
        self.assertTrue(schedule.startup_refresh_due('2027-01', datetime.fromisoformat('2027-01-10T00:05:00+09:00')))
        self.assertFalse(schedule.startup_refresh_due('2027-01', NOW))


class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_current_notice(self):
        with patch.object(client, 'read_url', AsyncMock(side_effect=[HTML.encode(), b'fake-pdf'])), \
             patch.object(client, 'parse_pdf', return_value=parser.parse_layout(NOTICE)):
            price, url = await client.fetch_price(None, asyncio.to_thread, NOW)
        self.assertEqual(price.total_ab, Decimal('-5.32'))
        self.assertTrue(url.endswith('notice_2027_01_final.pdf'))

    async def test_early_publication_uses_published_archive(self):
        old = parser.Price('2026-12', Decimal('-4'), Decimal('0'), Decimal('-4'))
        with patch.object(client, 'read_url', AsyncMock(side_effect=[HTML.encode(), b'x', ARCHIVE.encode(), b'y'])), \
             patch.object(client, 'parse_pdf', side_effect=[parser.parse_layout(NOTICE), old]):
            price, url = await client.fetch_price(None, asyncio.to_thread, datetime.fromisoformat('2026-12-09T12:00:00+09:00'))
        self.assertEqual(price.price_month, '2026-12')
        self.assertTrue(url.endswith('december.pdf'))

    async def test_wrong_archive_month_rejected(self):
        with patch.object(client, 'read_url', AsyncMock(side_effect=[HTML.encode(), b'x', ARCHIVE.encode(), b'y'])), \
             patch.object(client, 'parse_pdf', return_value=parser.parse_layout(NOTICE)):
            with self.assertRaisesRegex(ValueError, 'Expected 2026-12'):
                await client.fetch_price(None, asyncio.to_thread, datetime.fromisoformat('2026-12-09T12:00:00+09:00'))


def fake_ha():
    for name in ('homeassistant', 'homeassistant.const', 'homeassistant.core',
                 'homeassistant.config_entries', 'homeassistant.components',
                 'homeassistant.components.sensor', 'homeassistant.helpers',
                 'homeassistant.helpers.aiohttp_client', 'homeassistant.helpers.event'):
        sys.modules[name] = types.ModuleType(name)
    sys.modules['homeassistant.core'].callback = lambda f: f
    sys.modules['homeassistant.const'].Platform = types.SimpleNamespace(SENSOR='sensor')

    class RestoreSensor:
        async def async_added_to_hass(self):
            pass

        async def async_will_remove_from_hass(self):
            pass

        async def async_get_last_sensor_data(self):
            return None

        async def async_get_last_state(self):
            return None

        def async_write_ha_state(self):
            self.writes = getattr(self, 'writes', 0) + 1

    class ConfigFlow:
        def __init_subclass__(cls, **kwargs):
            pass

        async def async_set_unique_id(self, value):
            self.unique_id = value

        def _abort_if_unique_id_configured(self):
            if getattr(self, 'configured', False):
                raise ValueError('already_configured')

        def async_create_entry(self, title, data):
            return {'type': 'create_entry', 'title': title, 'data': data}

        def async_show_form(self, **kwargs):
            return {'type': 'form', **kwargs}

    def track(hass, action, at):
        event = {'callback': action, 'at': at, 'cancelled': False}
        hass.timers.append(event)
        def cancel():
            event['cancelled'] = True
        return cancel

    sys.modules['homeassistant.config_entries'].ConfigFlow = ConfigFlow
    sys.modules['homeassistant'].config_entries = sys.modules['homeassistant.config_entries']
    sys.modules['homeassistant.components.sensor'].RestoreSensor = RestoreSensor
    sys.modules['homeassistant.helpers.aiohttp_client'].async_get_clientsession = lambda hass: None
    sys.modules['homeassistant.helpers.event'].async_track_point_in_utc_time = track


fake_ha()
sensor_module = importlib.import_module(PACKAGE + '.sensor')
flow_module = importlib.import_module(PACKAGE + '.config_flow')


class SensorTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.sensor = sensor_module.TokyoGasPrice()
        self.sensor.hass = types.SimpleNamespace(
            timers=[], async_add_executor_job=asyncio.to_thread,
            async_create_task=lambda coro, name: asyncio.create_task(coro, name=name),
        )
        self.clock = patch.object(sensor_module, 'datetime')
        self.mock_clock = self.clock.start()
        self.mock_clock.now.return_value = NOW
        self.fetch = patch.object(sensor_module, 'fetch_price', AsyncMock(return_value=(
            parser.parse_layout(NOTICE), 'https://home.tokyo-gas.co.jp/changed/jan.pdf'
        )))
        self.mock_fetch = self.fetch.start()

    def tearDown(self):
        self.fetch.stop()
        self.clock.stop()

    async def test_initial_fetch_creates_state_and_monthly_timer(self):
        await self.sensor.async_added_to_hass()
        await self.sensor._refresh_task
        self.assertEqual(self.sensor._attr_native_value, -5.32)
        self.assertTrue(self.sensor.available)
        self.assertEqual(self.sensor.writes, 1)
        self.assertEqual(self.sensor.hass.timers[-1]['at'].isoformat(), '2027-01-09T15:05:00+00:00')
        self.assertTrue(self.sensor.hass.timers[0]['cancelled'])
        await self.sensor.async_will_remove_from_hass()
        self.assertTrue(self.sensor.hass.timers[-1]['cancelled'])

    async def test_timer_fetches_next_month_without_external_automation(self):
        await self.sensor.async_added_to_hass()
        await self.sensor._refresh_task
        self.mock_clock.now.return_value = datetime.fromisoformat('2027-01-10T00:05:00+09:00')
        self.mock_fetch.return_value = (parser.Price('2027-02', Decimal('-3.1'), Decimal(0), Decimal('-3.1')), 'https://home.tokyo-gas.co.jp/renamed/new.pdf')
        self.sensor.hass.timers[-1]['callback'](self.mock_clock.now.return_value)
        await self.sensor._refresh_task
        self.assertEqual(self.sensor._attr_native_value, -3.1)
        self.assertEqual(self.sensor.extra_state_attributes['billing_start'], '2027-01-10')
        self.assertEqual(self.sensor.extra_state_attributes['billing_end'], '2027-02-09')
        self.assertEqual(self.sensor.hass.timers[-1]['at'].isoformat(), '2027-02-09T15:05:00+00:00')
        await self.sensor.async_will_remove_from_hass()

    async def test_failure_retries_later_and_does_not_replace_price_with_zero(self):
        await self.sensor.async_update()
        self.mock_fetch.side_effect = ValueError('unreachable')
        with patch.object(sensor_module.asyncio, 'sleep', AsyncMock()), self.assertLogs(sensor_module.__name__, level='ERROR'):
            await self.sensor.async_update()
        self.assertEqual(self.sensor._attr_native_value, -5.32)
        self.assertTrue(self.sensor.available)
        self.assertIn('unreachable', self.sensor.extra_state_attributes['last_error'])
        self.assertEqual(self.sensor._next_update.isoformat(), '2026-12-17T07:00:00+09:00')
        self.mock_clock.now.return_value = datetime.fromisoformat('2027-01-10T00:05:00+09:00')
        self.assertFalse(self.sensor.available)
        await self.sensor.async_will_remove_from_hass()

    async def test_restart_reuses_price_and_schedules(self):
        self.sensor.async_get_last_sensor_data = AsyncMock(return_value=types.SimpleNamespace(native_value=-5.32))
        self.sensor.async_get_last_state = AsyncMock(return_value=types.SimpleNamespace(attributes={'price_month': '2027-01'}))
        await self.sensor.async_added_to_hass()
        self.assertIsNone(self.sensor._refresh_task)
        self.assertTrue(self.sensor.available)
        self.assertIsNotNone(self.sensor._unsub_timer)
        await self.sensor.async_will_remove_from_hass()

    async def test_startup_0002_waits_until_0005(self):
        self.mock_clock.now.return_value = datetime.fromisoformat('2027-01-10T00:02:00+09:00')
        await self.sensor.async_added_to_hass()
        self.assertIsNone(self.sensor._refresh_task)
        self.assertEqual(self.sensor._next_update.isoformat(), '2027-01-10T00:05:00+09:00')
        await self.sensor.async_will_remove_from_hass()

    async def test_unload_cancels_running_request_and_timer(self):
        waiting = asyncio.Event()
        async def slow(*args):
            await waiting.wait()
        self.mock_fetch.side_effect = slow
        await self.sensor.async_added_to_hass()
        await asyncio.sleep(0)
        await self.sensor.async_will_remove_from_hass()
        self.assertTrue(self.sensor._refresh_task.cancelled())
        self.assertTrue(self.sensor.hass.timers[-1]['cancelled'])


class ConfigTests(unittest.IsolatedAsyncioTestCase):
    async def test_confirmation_and_single_instance(self):
        flow = flow_module.TokyoGasConfigFlow()
        self.assertEqual((await flow.async_step_user())['type'], 'form')
        self.assertEqual((await flow.async_step_user({}))['type'], 'create_entry')
        flow.configured = True
        with self.assertRaisesRegex(ValueError, 'already_configured'):
            await flow.async_step_user({})

    async def test_platform_forwards_and_unloads(self):
        spec = importlib.util.spec_from_file_location('entry_under_test', COMPONENT / '__init__.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        manager = types.SimpleNamespace(async_forward_entry_setups=AsyncMock(), async_unload_platforms=AsyncMock(return_value=True))
        hass = types.SimpleNamespace(config_entries=manager)
        entry = object()
        self.assertTrue(await module.async_setup_entry(hass, entry))
        manager.async_forward_entry_setups.assert_awaited_once_with(entry, ['sensor'])
        self.assertTrue(await module.async_unload_entry(hass, entry))

    async def test_sensor_added_from_config_entry(self):
        entities = []
        await sensor_module.async_setup_entry(None, object(), entities.extend)
        self.assertEqual(len(entities), 1)
        self.assertEqual(entities[0]._attr_unique_id, 'tokyo_gas_tokyo_fuel_adjustment')


class PackagingTests(unittest.TestCase):
    def test_metadata_and_translations(self):
        manifest = json.loads((COMPONENT / 'manifest.json').read_text())
        self.assertTrue(manifest['config_flow'])
        self.assertEqual(manifest['codeowners'], ['@masutsuki'])
        for key in ('domain', 'documentation', 'issue_tracker', 'codeowners', 'name', 'version'):
            self.assertIn(key, manifest)
        hacs = json.loads((ROOT / 'hacs.json').read_text())
        self.assertTrue(hacs['render_readme'])
        for path in [COMPONENT / 'strings.json', *(COMPONENT / 'translations').glob('*.json')]:
            value = json.loads(path.read_text(encoding='utf-8'))
            self.assertIn('user', value['config']['step'])
        self.assertFalse(list(ROOT.rglob('*.pdf')))


if __name__ == '__main__':
    unittest.main(verbosity=2)
