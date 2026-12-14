from simmate.compute import schedule

from .models import PricedItem


@schedule(interval="hourly")
def run_update_yahoo_prices():
    """
    Hourly upsert of the last month of daily Yahoo Finance prices. Keeps each
    item's latest price current during the trading day, and fills gaps from
    outages shorter than a month.
    """
    PricedItem.load_yfinance_data(period="1mo")


@schedule(interval="weekly", on="saturday", at="05:00")
def run_update_fred_prices():
    """
    Weekly upsert of the full FRED history. These series are released monthly
    and older values get revised, so the whole series is re-pulled.
    """
    PricedItem.load_fred_data()


@schedule(interval="daily", at="06:00")
def run_update_price_calcs():
    """
    Nightly refresh of inflation-adjusted prices, price deltas, and stats.
    These are measured from today's date, so they shift every day.
    """
    PricedItem.update_price_points_calcs()
