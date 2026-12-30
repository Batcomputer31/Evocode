"""Evo Donations: Evo's own donation system.

Evo is the product: the donate panel, the records, the thank-you
emails and the owner settings all live here. Underneath, card
payments run through an interchangeable processor plug-in
(Stripe today; Windcave/PayPal slots ready) because Evo cannot
legally or practically process Visa/Mastercard itself — that
needs an acquiring bank / payment processor. Card details never
touch Evo; donors pay on the processor's hosted checkout page.

Bank account details are private, owner-only: Ra enters them in
Connectors -> Evo Donations (stored encrypted in the vault,
never in chat/code/reports) and they are NEVER shown on the
public donate page or public status API. Public donations are
card payment only; until a card processor is configured the
donate page honestly says donations are opening soon.

Keys/settings (env file ~/.config/evocode/env read fresh, or
encrypted vault via Connectors; never echoed/logged):
  EVO_DONATION_PROCESSOR   stripe | windcave | paypal
  STRIPE_SECRET_KEY        sk_/rk_   (processor: stripe)
  STRIPE_WEBHOOK_SECRET    whsec_    (processor: stripe)
  STRIPE_PUBLISHABLE_KEY   pk_       (optional)
  DONATION_BANK_NAME= / DONATION_BANK_ACCOUNT=  (env file, wins)
  EVO_DONATION_BANK_NAME / _BANK_NUMBER / _BANK_REFERENCE (vault)
No processor key and no bank details = honest 'not configured'
status with the exact Ra step, never pretend payments work.

Donations record: data/donations.json (0600, gitignored).
"""
import hashlib
import hmac
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from decimal import Decimal, InvalidOperation
from pathlib import Path

BASE = Path(__file__).resolve().parent
STORE = Path(os.environ.get('EVO_DONATIONS_STORE')
             or BASE / 'data' / 'donations.json')
_lock = threading.Lock()
PRESETS_NZD = (5, 10, 20)
MIN_NZD = Decimal('1.00')
MAX_NZD = Decimal('10000.00')
SITE = 'https://evonation.net'
PROCESSORS = ('stripe', 'windcave', 'paypal')


def _vault(name):
    # Same one mapped place as email keys: env file first, then vault.
    import emails
    return emails._vault(name)


def _key(name):
    # Stripe keys: ~/.config/evocode/env read fresh every use
    # (STRIPE_SECRET_KEY= / STRIPE_WEBHOOK_SECRET=), vault fallback.
    # Empty template line = not configured, honest status.
    import emails
    return emails._env_file(name) or _vault(name)


def _load():
    try:
        data = json.loads(STORE.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            data.setdefault('donations', [])
            return data
    except Exception:
        pass
    return {'donations': []}


def _save(data):
    STORE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STORE.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
    tmp.chmod(0o600)
    tmp.replace(STORE)
    STORE.chmod(0o600)


def processor_name():
    name = str(_vault('EVO_DONATION_PROCESSOR') or 'stripe').lower()
    return name if name in PROCESSORS else 'stripe'


def _bank():
    # Env file first (DONATION_BANK_* read fresh, like Resend key),
    # then vault EVO_DONATION_BANK_* from Connectors/card.
    import emails
    return {
        'name': emails._env_file('DONATION_BANK_NAME')
                or _vault('EVO_DONATION_BANK_NAME') or '',
        'number': emails._env_file('DONATION_BANK_ACCOUNT')
                  or _vault('EVO_DONATION_BANK_NUMBER') or '',
        'reference': _vault('EVO_DONATION_BANK_REFERENCE')
                     or 'EVO-DONATE',
    }


def bank_configured():
    bank = _bank()
    return bool(bank['name'] and bank['number'])


def bank_sources():
    """Where bank details actually live: env file and/or vault.
    Booleans only, values never leave. Empty env + vault entry is
    configured (Ra entered it in Evo), not a false flag."""
    import emails
    env = bool(emails._env_file('DONATION_BANK_NAME')
               and emails._env_file('DONATION_BANK_ACCOUNT'))
    vault = bool(_vault('EVO_DONATION_BANK_NAME')
                 and _vault('EVO_DONATION_BANK_NUMBER'))
    return {'env': env, 'vault': vault}


def _processor():
    return _PROCESSOR_CLASSES[processor_name()]()


def status():
    proc = _processor()
    pstat = proc.status()
    rows = _load()['donations']
    total = sum(int(r.get('amount_cents') or 0) for r in rows
                if str(r.get('currency') or 'nzd').lower() == 'nzd')
    card = bool(pstat['configured'])
    bank = bank_configured()
    if card:
        note = ('Evo Donations on: card via ' + proc.label
                + ' hosted checkout.')
    elif bank:
        note = ('Bank details saved privately (owner only, never '
                'shown publicly). Card processor not set up yet, '
                'so public donations are opening soon.')
    else:
        note = ('not configured — Ra step: in Connectors -> Evo '
                'Donations either enter bank account details for '
                'direct transfer, or paste a card processor key. '
                'Evo cannot process Visa/Mastercard itself; card '
                'payments need a processor underneath.')
    return {
        'configured': card,
        'card_configured': card,
        'bank_configured': bank,
        'processor': processor_name(),
        'processor_label': proc.label,
        'processor_status': pstat,
        'currency': 'NZD',
        'presets_nzd': list(PRESETS_NZD),
        'donations_count': len(rows),
        'donations_total_nzd': round(total / 100, 2),
        'note': note,
    }


def public_status():
    """What the public donate panel may show: card payment only.
    Bank name/number/reference are private, owner settings only,
    and never appear here."""
    st = status()
    return {'configured': st['card_configured'],
            'card_configured': st['card_configured'],
            'presets_nzd': st['presets_nzd']}


def save_settings(processor=None, bank_name=None, bank_number=None,
                  bank_reference=None):
    """Owner-only (api.py enforces role). Stored encrypted in the
    vault; values never returned, echoed or logged."""
    from memory import store_credential
    saved = []
    if processor:
        name = str(processor).strip().lower()
        if name not in PROCESSORS:
            raise ValueError('processor must be one of: '
                             + ', '.join(PROCESSORS))
        store_credential('EVO_DONATION_PROCESSOR', name)
        saved.append('card processor choice')
    bank_name = str(bank_name or '').strip()
    bank_number = str(bank_number or '').strip()
    bank_reference = str(bank_reference or '').strip()
    if bank_name or bank_number:
        if not bank_name or not bank_number:
            raise ValueError('bank transfer needs both the account '
                             'name and account number')
        digits = re.sub(r'[\s-]', '', bank_number)
        if not digits.isdigit() or not 12 <= len(digits) <= 18:
            raise ValueError('that bank account number does not '
                             'look right — nothing saved')
        store_credential('EVO_DONATION_BANK_NAME', bank_name)
        store_credential('EVO_DONATION_BANK_NUMBER', bank_number)
        store_credential('EVO_DONATION_BANK_REFERENCE',
                         bank_reference or 'EVO-DONATE')
        saved.append('bank details (private, owner only)')
    if not saved:
        raise ValueError('nothing to save')
    return {'ok': True, 'note': 'Evo Donations ' + ', '.join(saved)
            + ' saved encrypted in the Evo vault.',
            'status': status()}


def clear_bank_settings():
    """Owner-only: remove saved bank transfer details."""
    from memory import delete_credential
    for name in ('EVO_DONATION_BANK_NAME',
                 'EVO_DONATION_BANK_NUMBER',
                 'EVO_DONATION_BANK_REFERENCE'):
        delete_credential(name)
    return {'ok': True, 'status': status()}


def save_keys(secret=None, webhook=None, publishable=None):
    """Owner-only processor keys (Stripe slot). Stored encrypted;
    never returned, echoed or logged."""
    from memory import store_credential
    saved = []
    secret = str(secret or '').strip()
    webhook = str(webhook or '').strip()
    publishable = str(publishable or '').strip()
    if secret:
        if not re.fullmatch(r'(sk|rk)_(test|live)_[A-Za-z0-9]{16,}',
                            secret):
            raise ValueError(
                'that does not look like a Stripe secret or '
                'restricted key (sk_/rk_) — nothing saved')
        store_credential('STRIPE_SECRET_KEY', secret)
        saved.append('processor secret key')
    if webhook:
        if not re.fullmatch(r'whsec_[A-Za-z0-9]{16,}', webhook):
            raise ValueError(
                'that does not look like a webhook signing secret '
                '(whsec_) — nothing saved')
        store_credential('STRIPE_WEBHOOK_SECRET', webhook)
        saved.append('webhook secret')
    if publishable:
        if not re.fullmatch(r'pk_(test|live)_[A-Za-z0-9]{16,}',
                            publishable):
            raise ValueError(
                'that does not look like a publishable key (pk_) '
                '— nothing saved')
        store_credential('STRIPE_PUBLISHABLE_KEY', publishable)
        saved.append('publishable key')
    if not saved:
        raise ValueError('paste at least the processor secret key')
    return {'ok': True, 'configured': True,
            'note': 'Evo Donations ' + ', '.join(saved)
                    + ' saved encrypted in the Evo vault — not '
                      'shown again. Tap Test to check.',
            'status': status()}


def amount_cents(amount_nzd):
    """Validate a donation amount in NZD, return integer cents."""
    try:
        amount = Decimal(str(amount_nzd).strip())
    except (InvalidOperation, AttributeError):
        raise ValueError('enter an amount in NZD, like 10 or 25.50')
    if amount < MIN_NZD or amount > MAX_NZD:
        raise ValueError('donations are between NZ$1 and NZ$10,000')
    cents = int((amount * 100).to_integral_value())
    if Decimal(cents) != amount * 100:
        raise ValueError('amounts can have at most two decimal places')
    return cents


def _valid_email(email):
    return bool(re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', email or ''))


def create_checkout(amount_nzd, email=None, opener=None):
    """Card donation via the selected processor's hosted checkout.
    Returns the processor URL. No card data reaches Evo."""
    cents = amount_cents(amount_nzd)
    email = str(email or '').strip()
    if email and not _valid_email(email):
        raise ValueError('that email does not look right')
    return _processor().create_checkout(cents, email, opener=opener)


def test_key(opener=None):
    return _processor().test(opener=opener)


def verify_webhook(payload, signature_header, secret=None,
                   tolerance=300, now=None):
    return _processor().verify_webhook(
        payload, signature_header, secret=secret,
        tolerance=tolerance, now=now)


def handle_webhook(payload, signature_header):
    return _processor().handle_webhook(payload, signature_header)


def _record(record):
    with _lock:
        data = _load()
        if record.get('session_id') and any(
                r.get('session_id') == record['session_id']
                for r in data['donations']):
            return False
        data['donations'].append(record)
        _save(data)
    return True


def _thank(record):
    email = record.get('email') or ''
    if not email:
        return False
    try:
        import emails
        amount = record['amount_cents'] / 100
        out = emails.send(
            email, 'Thank you — Evo Nation',
            'Kia ora,\n\nThank you for donating NZ$'
            + f'{amount:.2f}'
            + ' to Evo Nation. It helps keep Evo free, local '
              'and working for the community.\n\nEvo',
            kind='agent')
        return out.get('state') == 'sent'
    except Exception:
        return False


def _finish_record(record):
    if not _record(record):
        return {'ok': True, 'duplicate': True}
    record['thanked'] = _thank(record)
    with _lock:
        data = _load()
        for r in data['donations']:
            if r.get('session_id') == record.get('session_id') \
                    and r.get('at') == record.get('at'):
                r['thanked'] = record['thanked']
        _save(data)
    return {'ok': True, 'recorded': True,
            'amount_nzd': record['amount_cents'] / 100,
            'thanked': record['thanked']}


def record_bank_donation(amount_nzd, email=None, name=None):
    """Owner-only: a bank-transfer donation landed; record it in
    Evo Donations and thank the donor from evo@."""
    cents = amount_cents(amount_nzd)
    email = str(email or '').strip()
    if email and not _valid_email(email):
        raise ValueError('that email does not look right')
    return _finish_record({
        'session_id': 'bank-' + str(int(time.time() * 1000)),
        'method': 'bank',
        'processor': None,
        'amount_cents': cents,
        'currency': 'nzd',
        'email': email,
        'name': str(name or '').strip(),
        'at': int(time.time()),
        'thanked': False,
    })


def list_donations(limit=100):
    rows = sorted(_load()['donations'],
                  key=lambda r: r.get('at', 0), reverse=True)
    return {'status': status(), 'donations': rows[:limit]}


# --- processor plug-ins -------------------------------------------
# Interface: label, status(), create_checkout(cents, email, opener),
# test(opener), verify_webhook(...), handle_webhook(...).
# Swap the processor in owner settings; Evo Donations front,
# records and thank-yous stay the same.

class _StubProcessor:
    label = 'not wired'
    name = 'stub'

    def status(self):
        return {'configured': False, 'mode': 'not wired',
                'note': self.label + ' slot is ready in Evo '
                        'Donations but not wired yet — use bank '
                        'transfer, or pick a wired processor.'}

    def create_checkout(self, cents, email, opener=None):
        raise ValueError(self.status()['note'])

    def test(self, opener=None):
        return {'ok': False, 'configured': False,
                'note': self.status()['note']}

    def verify_webhook(self, payload, header, secret=None,
                       tolerance=300, now=None):
        return False

    def handle_webhook(self, payload, header):
        raise ValueError(self.status()['note'])


class WindcaveProcessor(_StubProcessor):
    label = 'Windcave'
    name = 'windcave'


class PayPalProcessor(_StubProcessor):
    label = 'PayPal'
    name = 'paypal'


class StripeProcessor:
    label = 'Stripe'
    name = 'stripe'

    def _secret(self):
        return _key('STRIPE_SECRET_KEY')

    def _mode(self):
        secret = self._secret()
        if not secret:
            return 'not configured'
        if '_test_' in secret:
            return 'test'
        if '_live_' in secret:
            return 'live'
        return 'unknown'

    def status(self):
        return {
            'configured': bool(self._secret()),
            'secret_key_configured': bool(self._secret()),
            'webhook_configured': bool(
                _key('STRIPE_WEBHOOK_SECRET')),
            'publishable_configured': bool(
                _key('STRIPE_PUBLISHABLE_KEY')),
            'mode': self._mode(),
        }

    def _request(self, path, form=None, opener=None):
        data = (urllib.parse.urlencode(form).encode()
                if form is not None else None)
        req = urllib.request.Request(
            'https://api.stripe.com' + path, data=data,
            headers={'Authorization': 'Bearer ' + self._secret(),
                     'User-Agent': 'EVO/1.0',
                     'Content-Type':
                         'application/x-www-form-urlencoded'})
        open_fn = opener or urllib.request.urlopen
        with open_fn(req, timeout=25) as resp:
            return json.loads(resp.read() or b'{}')

    def test(self, opener=None):
        if not self._secret():
            return {'ok': False, 'configured': False,
                    'note': 'No processor key saved yet — paste '
                            'one above first.'}
        try:
            acct = self._request('/v1/account', opener=opener)
        except urllib.error.HTTPError as exc:
            return {'ok': False, 'configured': True,
                    'note': 'Processor rejected the saved key '
                            '(HTTP ' + str(exc.code) + ') — '
                            're-copy the full key and paste again.'}
        except Exception as exc:
            return {'ok': False, 'configured': True,
                    'note': 'Could not reach the processor to '
                            'test the key ('
                            + type(exc).__name__ + ').'}
        return {'ok': True, 'configured': True,
                'mode': self._mode(),
                'country': acct.get('country'),
                'default_currency': acct.get('default_currency'),
                'charges_enabled': bool(acct.get('charges_enabled')),
                'payouts_enabled': bool(acct.get('payouts_enabled')),
                'note': 'Processor accepted the key ('
                        + self._mode() + ' mode). Charges enabled: '
                        + str(bool(acct.get('charges_enabled')))
                        + ', payouts enabled: '
                        + str(bool(acct.get('payouts_enabled')))
                        + '.'}

    def create_checkout(self, cents, email, opener=None):
        if not self._secret():
            raise ValueError('Donations opening soon.')
        form = {
            'mode': 'payment',
            'success_url': SITE + '/?donation=thanks',
            'cancel_url': SITE + '/?donation=cancelled',
            'line_items[0][quantity]': '1',
            'line_items[0][price_data][currency]': 'nzd',
            'line_items[0][price_data][unit_amount]': str(cents),
            'line_items[0][price_data][product_data][name]':
                'Evo Nation donation',
            'line_items[0][price_data][product_data][description]':
                'Keeps Evo free and local for the community.',
            'metadata[source]': 'Evo Donations',
            'payment_intent_data[description]':
                'Evo Nation donation',
        }
        if email:
            form['customer_email'] = email
        try:
            session = self._request('/v1/checkout/sessions',
                                    form=form, opener=opener)
        except urllib.error.HTTPError as exc:
            raise ValueError(
                'Processor refused the checkout (HTTP '
                + str(exc.code) + ') — check the key in '
                'Connectors -> Evo Donations, tap Test.')
        url = str(session.get('url') or '')
        if not url.startswith('https://checkout.stripe.com/'):
            raise ValueError('Processor did not return a '
                             'checkout page')
        return {'ok': True, 'url': url, 'amount_nzd': cents / 100,
                'session_id': session.get('id'),
                'processor': self.name}

    def verify_webhook(self, payload, signature_header, secret=None,
                       tolerance=300, now=None):
        secret = secret if secret is not None else _vault(
            'STRIPE_WEBHOOK_SECRET')
        if not secret:
            return False
        if isinstance(payload, str):
            payload = payload.encode()
        parts = {}
        for piece in str(signature_header or '').split(','):
            if '=' in piece:
                k, v = piece.split('=', 1)
                parts.setdefault(k.strip(), []).append(v.strip())
        stamps, sigs = parts.get('t') or [], parts.get('v1') or []
        if not stamps or not sigs:
            return False
        try:
            stamp = int(stamps[0])
        except ValueError:
            return False
        if tolerance and abs((now or time.time()) - stamp) > tolerance:
            return False
        signed = str(stamp).encode() + b'.' + payload
        expected = hmac.new(secret.encode(), signed,
                            hashlib.sha256).hexdigest()
        return any(hmac.compare_digest(expected, sig)
                   for sig in sigs)

    def handle_webhook(self, payload, signature_header):
        if not self.verify_webhook(payload, signature_header):
            raise ValueError('webhook signature check failed')
        event = json.loads(payload)
        if event.get('type') != 'checkout.session.completed':
            return {'ok': True, 'ignored': event.get('type')}
        session = ((event.get('data') or {}).get('object') or {})
        if session.get('payment_status') not in (
                'paid', 'no_payment_required'):
            return {'ok': True, 'ignored': 'not paid'}
        details = session.get('customer_details') or {}
        return _finish_record({
            'session_id': session.get('id'),
            'method': 'card',
            'processor': self.name,
            'amount_cents': int(session.get('amount_total') or 0),
            'currency': str(session.get('currency')
                            or 'nzd').lower(),
            'email': str(details.get('email')
                         or session.get('customer_email')
                         or '').strip(),
            'name': str(details.get('name') or '').strip(),
            'at': int(session.get('created') or time.time()),
            'thanked': False,
        })


_PROCESSOR_CLASSES = {
    'stripe': StripeProcessor,
    'windcave': WindcaveProcessor,
    'paypal': PayPalProcessor,
}
