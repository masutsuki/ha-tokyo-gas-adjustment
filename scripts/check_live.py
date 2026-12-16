"""Read the official website and PDF in memory and print only the result."""

import asyncio
from datetime import datetime
import importlib
import json
from pathlib import Path
import sys
import types

component = Path(__file__).resolve().parents[1] / 'custom_components/tokyo_gas_adjustment'
package_name = 'custom_components.tokyo_gas_adjustment'
package = types.ModuleType(package_name)
package.__path__ = [str(component)]
sys.modules[package_name] = package
client = importlib.import_module(package_name + '.client')
parser = importlib.import_module(package_name + '.parser')


async def main():
    from aiohttp import ClientSession
    async with ClientSession() as session:
        price, url = await client.fetch_price(session, asyncio.to_thread, datetime.now(parser.TOKYO))
    first, last = parser.billing_dates(price.price_month)
    print(json.dumps({'price': str(price.total_ab), 'unit': 'JPY/kWh',
                      'price_month': price.price_month, 'billing_start': first,
                      'billing_end': last, 'source_url': url}, ensure_ascii=True))


if __name__ == '__main__':
    asyncio.run(main())
