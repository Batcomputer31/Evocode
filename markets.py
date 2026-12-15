"""EVO market tracking: watchlist, price history, pattern detection, alerts.
Public price APIs only (CoinGecko for crypto, Stooq for stocks/FX), no keys,
no trading or orders. Graceful when offline."""
import datetime
import json
import os
import urllib.parse
import urllib.request
from pathlib import Path

from memory import _EVO_BASE

CRYPTO = {'BTC': 'bitcoin', 'ETH': 'ethereum', 'SOL': 'solana', 'DOGE': 'dogecoin',
          'ADA': 'cardano', 'XRP': 'ripple', 'LTC': 'litecoin', 'DOT': 'polkadot',
          'LINK': 'chainlink', 'AVAX': 'avalanche-2', 'MATIC': 'matic-network',
          'UNI': 'uniswap', 'ATOM': 'cosmos', 'NEAR': 'near', 'ARB': 'arbitrum'}

def _file():
    return Path(os.environ.get('EVO_MARKETS_FILE') or _EVO_BASE / 'data' / 'markets.json')

def _load():
    try:
        data = json.loads(_file().read_text(encoding='utf-8'))
        if isinstance(data, dict):
            data.setdefault('symbols', []); data.setdefault('history', {})
            return data
    except (OSError, ValueError):
        pass
    return {'symbols': [], 'history': {}}

def _save(data):
    path = _file(); path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')

def _fetch_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'EVO market tracker'})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read(200000).decode('utf-8', 'replace'))

def fetch_price(symbol):
    """Current price for one symbol, or None offline/unknown. No keys needed."""
    sym = symbol.strip().upper()
    try:
        if sym in CRYPTO:
            data = _fetch_json('https://api.coingecko.com/api/v3/simple/price?ids='
                               + CRYPTO[sym] + '&vs_currencies=usd')
            return float(data[CRYPTO[sym]]['usd'])
        # stocks/FX via Stooq CSV: AAPL -> aapl.us, EURUSD -> eurusd, ^SPX as-is
        stooq = sym.lower()
        if stooq.isalpha() and len(stooq) <= 5 and not (len(stooq) == 6):
            stooq += '.us'
        url = ('https://stooq.com/q/l/?s=' + urllib.parse.quote(stooq)
               + '&f=sd2t2ohlcv&h&e=csv')
        req = urllib.request.Request(url, headers={'User-Agent': 'EVO market tracker'})
        with urllib.request.urlopen(req, timeout=15) as resp:
            lines = resp.read(5000).decode('utf-8', 'replace').strip().splitlines()
        if len(lines) >= 2:
            close = lines[1].split(',')[6]
            return float(close)
    except Exception:
        return None
    return None

def detect_patterns(prices):
    """Plain pattern reading on a price series: trend, breakout, repeated
    highs/lows, % moves, volatility. Returns list of plain-English lines."""
    p = [float(x) for x in prices if x is not None]
    if len(p) < 3:
        return ['not enough history yet (need 3+ points)']
    out = []
    def pct(a, b):
        return (b - a) / a * 100 if a else 0.0
    out.append(f'last {p[-1]:g}, move since first point {pct(p[0], p[-1]):+.2f}% '
               f'({len(p)} points)')
    if len(p) >= 8:
        out.append(f'last 7 moves {pct(p[-8], p[-1]):+.2f}%')
    # trend: simple linear slope vs mean
    n = len(p); mx = (n - 1) / 2; my = sum(p) / n
    denom = sum((i - mx) ** 2 for i in range(n)) or 1
    slope = sum((i - mx) * (v - my) for i, v in enumerate(p)) / denom
    trend_pct = slope * (n - 1) / my * 100 if my else 0
    out.append('trend ' + ('up' if trend_pct > 1 else 'down' if trend_pct < -1 else 'flat')
               + f' ({trend_pct:+.2f}% across the series)')
    prior = p[:-1]
    if p[-1] > max(prior):
        out.append(f'breakout: new high {p[-1]:g} above prior max {max(prior):g}')
    elif p[-1] < min(prior):
        out.append(f'breakdown: new low {p[-1]:g} below prior min {min(prior):g}')
    hi, lo = max(p), min(p)
    near_hi = sum(1 for v in p if hi and v >= hi * 0.995)
    near_lo = sum(1 for v in p if lo and v <= lo * 1.005)
    if near_hi >= 3:
        out.append(f'repeated highs near {hi:g} ({near_hi}x) — possible resistance')
    if near_lo >= 3:
        out.append(f'repeated lows near {lo:g} ({near_lo}x) — possible support')
    moves = [abs(pct(p[i - 1], p[i])) for i in range(1, n)]
    if moves:
        out.append(f'average move {sum(moves) / len(moves):.2f}%, biggest {max(moves):.2f}%')
    return out

def market_watch(args):
    action = (args.get('action') or 'list').strip().lower()
    data = _load()
    if action == 'list':
        return 'Watchlist: ' + (', '.join(data['symbols']) or '(empty — market_watch add BTC)')
    sym = (args.get('symbol') or '').strip().upper()
    if not sym:
        return 'Give a symbol, e.g. BTC, ETH, AAPL, EURUSD.'
    if action == 'add':
        if sym not in data['symbols']:
            data['symbols'].append(sym); _save(data)
        return f'Watching {sym}. Watchlist: {", ".join(data["symbols"])}'
    if action == 'remove':
        data['symbols'] = [s for s in data['symbols'] if s != sym]; _save(data)
        return f'Stopped watching {sym}. Watchlist: {", ".join(data["symbols"]) or "(empty)"}'
    return 'action must be add, remove or list.'

def market_check(args=None):
    """Fetch prices for the watchlist, store history, alert on big moves."""
    args = args or {}
    data = _load()
    symbols = [args['symbol'].strip().upper()] if args.get('symbol') else data['symbols']
    if not symbols:
        return 'Watchlist empty — market_watch add BTC first.'
    try:
        alert_pct = float(args.get('alert_pct') or os.environ.get('EVO_MARKET_ALERT_PCT', '3'))
    except ValueError:
        alert_pct = 3.0
    now = datetime.datetime.now().astimezone().isoformat(timespec='seconds')
    lines = []
    for sym in symbols:
        price = fetch_price(sym)
        if price is None:
            lines.append(f'{sym}: no price (offline or unknown symbol)')
            continue
        hist = data['history'].setdefault(sym, [])
        prev = hist[-1][1] if hist else None
        if not (hist and hist[-1][0] == now and hist[-1][1] == price):
            hist.append([now, price])  # dedupe same timestamp+price
        data['history'][sym] = hist[-500:]
        line = f'{sym} {price:g}'
        if prev:
            move = (price - prev) / prev * 100
            line += f' ({move:+.2f}% since last check)'
            if abs(move) >= alert_pct:
                line += ' — ALERT'
                try:
                    import system as _system
                    _system.notify({'title': f'EVO market alert: {sym}',
                                    'body': f'{sym} {price:g} ({move:+.2f}%)'})
                except Exception:
                    pass
        lines.append(line)
    _save(data)
    return '\n'.join(lines)

def market_patterns(args=None):
    args = args or {}
    data = _load()
    symbols = [args['symbol'].strip().upper()] if args.get('symbol') else data['symbols']
    if not symbols:
        return 'Watchlist empty — market_watch add BTC first.'
    out = []
    for sym in symbols:
        prices = [row[1] for row in data['history'].get(sym, [])]
        out.append(sym + ':')
        out += ['  ' + line for line in detect_patterns(prices)]
    return '\n'.join(out)
