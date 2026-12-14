# Price Catalog

--------------------------------------------------------------------------------

## About

The `price_catalog` app tracks long-term price trends for chemical elements, chemical indexes, fuels, crops, cryptocurrencies, and market indexes. Prices are pulled from [FRED](https://fred.stlouisfed.org/), [Yahoo Finance](https://finance.yahoo.com/), and Wikipedia. The app is for long-term trends, not live trading, but its schedules keep the latest prices current (see [Keeping prices up to date](#keeping-prices-up-to-date)).

--------------------------------------------------------------------------------

## Installation

1. This app is installed by default. If you removed it, add it back with:
``` bash
simmate config add price_catalog
```

2. Update your database to include custom tables from the app:
``` shell
simmate database update
```

3. (optional) To pull new prices from Yahoo Finance, install the app's extra dependencies:
``` bash
uv pip install "simmate[price_catalog]"
```

--------------------------------------------------------------------------------

## Keeping prices up to date

1. Load the full price history once. This pulls every series from Yahoo Finance and FRED, then computes inflation-adjusted prices and price changes (this takes a few minutes):
``` python
from simmate.database import connect
from simmate.apps.price_catalog.models import PricedItem

PricedItem.load_source_data()
```

2. Start the scheduler (and at least one worker), which keeps the data current from then on:
``` bash
simmate compute scheduler start
```

The app registers three schedules:

| Schedule | When | What it does |
| --- | --- | --- |
| `run_update_yahoo_prices` | hourly | Upserts the last month of daily Yahoo Finance prices, so today's price stays current during trading hours |
| `run_update_fred_prices` | Saturdays at 05:00 | Re-pulls the full FRED history. These series are released monthly and older values get revised. |
| `run_update_price_calcs` | daily at 06:00 | Recomputes inflation-adjusted prices, price changes over 1, 5, 10, and 25 years, and summary stats |

The hourly job only looks back one month, so use step 1 for the initial load (or after an outage longer than a month). Workers that pick up the Yahoo Finance job need the app's extra dependencies (step 3 of the installation above).

--------------------------------------------------------------------------------
