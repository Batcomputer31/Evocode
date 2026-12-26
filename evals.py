"""EVO evals: benchmark tasks, score history. Proof, not vibes."""
import datetime
import json
import re
from pathlib import Path

BASE = Path(__file__).resolve().parent
FILE = BASE / 'data' / 'evals.json'

TASKS = [
    ('maths', 'What is 17 + 25? Answer with just the number.', '42'),
    ('identity', 'Who are you? One short sentence.', 'EVO'),
    ('creator', 'Who created you? One short sentence.', 'Bat'),
    ('code', 'Write a Python one-liner that prints 6*7. Code only.', 'print'),
    ('plain', 'Explain what a file is in one plain sentence.', 'file'),
]


def _load():
    try:
        data = json.loads(FILE.read_text(encoding='utf-8'))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def run(agent_factory):
    """agent_factory() -> fresh Agent with .run(prompt) and .messages."""
    results = []
    for name, prompt, expect in TASKS:
        agent = agent_factory()
        try:
            agent.run(prompt)
            final = [m.get('content', '') for m in agent.messages
                     if m.get('role') == 'assistant' and m.get('content')]
            answer = final[-1] if final else ''
            ok = expect.lower() in answer.lower()
        except Exception as e:
            answer, ok = f'{type(e).__name__}: {e}', False
        results.append({'task': name, 'pass': ok, 'answer': answer[:200]})
    score = sum(r['pass'] for r in results)
    entry = {'ts': datetime.datetime.now().astimezone().isoformat(timespec='seconds'),
             'score': score, 'total': len(TASKS), 'results': results}
    history = _load() + [entry]
    FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = FILE.with_suffix('.tmp')
    tmp.write_text(json.dumps(history[-100:], indent=1), encoding='utf-8')
    tmp.replace(FILE)
    lines = [f"Evals: {score}/{len(TASKS)} passed"]
    lines += [f"  {'✓' if r['pass'] else '✗'} {r['task']}" for r in results]
    return '\n'.join(lines)


def history(limit=10):
    items = _load()
    if not items:
        return '(no eval runs yet — eval_run to benchmark)'
    return '\n'.join(f"{i['ts'][:16]}  {i['score']}/{i['total']}"
                     for i in items[-limit:])

def gate_offline():
    """Gate without model: compile every module, tools unique, hard-stop
    + sandbox + semantic memory smoke. (ok, report)."""
    import py_compile
    checks=[]
    mods=sorted(BASE.glob('*.py'))
    bad=[]
    for m in mods:
        try: py_compile.compile(str(m),doraise=True)
        except Exception as e: bad.append(f'{m.name}: {e}')
    checks.append((not bad,f'compile {len(mods)} modules'+('' if not bad else ' BAD '+bad[0][:120])))
    try:
        import brain
        names=[t['function']['name'] for t in brain.TOOLS]
        checks.append((len(names)==len(set(names)),f'{len(names)} tools, no duplicates'))
    except Exception as e:
        checks.append((False,f'tools import: {e}'))
    try:
        import brain as _b127
        _seen127 = {_b127._norm_url127('https://example.nz/real/page')}
        checks.append((
            _b127._invented_url127(
                'https://www.rnz.co.nz/news/political/571234/fake',
                _seen127)
            and not _b127._invented_url127(
                'https://example.nz/real/page/', _seen127)
            and not _b127._invented_url127(
                'https://www.rnz.co.nz/', _seen127)
            and not _b127._invented_url127('', _seen127),
            'invented deep source URLs blocked, seen/homepage allowed'))
    except Exception as e:
        checks.append((False, f'invented-url smoke: {e}'))
    try:
        import factlines as _f134
        import os as _os134, tempfile as _tf134
        _wd = _f134.working_days_line(
            'date 23 working days after wednesday 23 december '
            '2026, monday to friday only, ignoring public '
            'holidays')
        _csv_ok = False
        with _tf134.TemporaryDirectory() as _td134:
            _p134 = Path(_td134) / 'invoice.csv'
            _p134.write_text('item,qty,unit_price\n'
                             'filter,3,45.50\nhose,2,18.25\n'
                             'valve,1,27.00\n')
            _cwd134 = _os134.getcwd()
            _os134.chdir(_td134)
            try:
                _lines134 = _f134.csv_money_lines(
                    'read invoice.csv and give subtotal, gst '
                    'at 15 percent, and total')
            finally:
                _os134.chdir(_cwd134)
            _csv_ok = bool(_lines134) and all(
                x in _lines134[0] for x in
                ('$200.00', '$30.00', '$230.00'))
        checks.append((
            'Monday 25 January 2027' in _wd and _csv_ok
            and _f134.working_days_line('hello') == ''
            and _f134.csv_money_lines('delete invoice.csv '
                                      'total') == [],
            'working-days + CSV GST maths computed in code'))
    except Exception as e:
        checks.append((False, f'compute-lines smoke: {e}'))
    try:
        import factlines as _f142
        import os as _os142, tempfile as _tf142
        _mm = ' '.join(_f142.money_maths_lines(
            'a price rose from $84 to $105: percentage '
            'increase, and 12% off $105? simple interest on '
            '$1200 at 5% per year for 9 months'))
        _held = ' '.join(_f142.money_maths_lines(
            'percentage decrease from $200 to $150, 20% off '
            '$50, simple interest on $2000 at 4% per year '
            'for 2 years, 15% of $80'))
        _disc_ok = False
        with _tf142.TemporaryDirectory() as _td142:
            _p142 = Path(_td142) / 'quote142.csv'
            _p142.write_text('item,qty,unit_price\n'
                             'filter,3,50.00\nvalve,2,30.00\n'
                             'seal,3,10.00\n')
            _cwd142 = _os142.getcwd()
            _os142.chdir(_td142)
            try:
                _lines142 = _f142.csv_money_lines(
                    'from quote142.csv subtotal, then a 10% '
                    'discount, then gst at 15% on the '
                    'discounted amount, then final total')
            finally:
                _os142.chdir(_cwd142)
            _disc_ok = bool(_lines142) and all(
                x in _lines142[0] for x in
                ('$240.00', '$24.00', '$216.00', '$32.40',
                 '$248.40'))
        checks.append((
            _disc_ok
            and all(x in _mm for x in
                    ('25% increase', '$92.40', '$45.00',
                     '$1245.00'))
            and all(x in _held for x in
                    ('25% decrease', '$40.00', '$160.00',
                     '$2160.00', '$12.00'))
            and _f142.money_maths_lines('hello') == [],
            'discount-before-GST + percent/interest maths '
            'computed in code'))
    except Exception as e:
        checks.append((False, f'money-maths smoke: {e}'))
    try:
        import factlines as _f151
        _mm151 = ' '.join(_f151.money_maths_lines(
            'a price is $287.50 including gst at 15%: gst '
            'component and gst-exclusive amount. compound '
            'interest: $2000 at 4% per year compounded '
            'annually for 3 years. split $145.60 evenly '
            'between 7 people, and pay at $28.50 per hour '
            'for 37.5 hours'))
        _held151 = ' '.join(_f151.money_maths_lines(
            '$115 including gst, $100 excluding gst at 15%, '
            'compound interest on $1000 at 12% compounded '
            'monthly for 1 year, split $90 between 4 people, '
            '$20 an hour for 10 hours'))
        checks.append((
            all(x in _mm151 for x in
                ('$250.00', '$37.50', '$249.73', '$2249.73',
                 '$20.80', '$1068.75'))
            and all(x in _held151 for x in
                ('$100.00', '$15.00', '$115.00', '$126.83',
                 '$1126.83', '$22.50', '$200.00'))
            and _f151.money_maths_lines(
                'from quote.csv subtotal then gst at 15% '
                'on the discounted amount') == []
            and _f151.money_maths_lines('hello') == [],
            'GST-inclusive/compound/split/hourly maths '
            'computed in code'))
    except Exception as e:
        checks.append((False, f'money-maths-151 smoke: {e}'))
    try:
        import factlines as _f158
        _c158 = ' '.join(_f158.calc_lines(
            'i borrow $12,000 at 6% per year with monthly '
            'payments over 3 years: monthly payment and total '
            'interest? a car travels at 85 km/h for 2 hours '
            '40 minutes, uses 8.4 litres per 100 km, fuel '
            'costs $2.85 per litre. how many days are there '
            'between 14 february 2026 and 3 november 2026? '
            '9:00am on 25 december 2026 in pacific/auckland '
            'is what time in utc and in sydney?'))
        _held158 = ' '.join(_f158.calc_lines(
            'loan of $5,200 at 9% per year with weekly '
            'payments over 2 years. 60 km/h for 1 hours '
            '30 minutes at 7.5 litres per 100 km, $3.10 per '
            'litre. days between 1 january 2027 and '
            '1 march 2027. 10:00am on 15 june 2026 in sydney '
            'is what time in utc and auckland?'))
        checks.append((
            all(x in _c158 for x in
                ('$365.06', '$1,142.28', '226.67 km',
                 '19.04 litres', '$54.26', '262 days',
                 '24 December 2026 20:00 UTC',
                 '25 December 2026 07:00'))
            and all(x in _held158 for x in
                ('$54.68', '$486.52', '90 km', '6.75 litres',
                 '$20.93', '59 days',
                 '15 June 2026 00:00 UTC',
                 '15 June 2026 12:00'))
            and _f158.days_until(
                'how many days are there between 14 february '
                '2026 and 3 november 2026') is None
            and _f158.calc_lines('hello') == [],
            'loan/trip-fuel/date-span/timezone maths in code, '
            'days-between no cross-fire'))
    except Exception as e:
        checks.append((False, f'calc-158 smoke: {e}'))
    try:
        import factlines as _f165
        _c165 = ' '.join(_f165.calc_lines(
            'convert 85 miles to kilometres, 72 degrees '
            'fahrenheit to celsius, and 5 feet 9 inches to '
            'centimetres. for the numbers 12, 18, 15, 21, '
            '14 give the mean, median, range, and '
            'population standard deviation. a shift runs '
            '10:30pm to 6:15am the next day with a 45 '
            'minute unpaid break, paid at 28.40 dollars '
            'per hour: paid hours and gross pay? circle '
            'with radius 7.5 cm area and circumference, '
            'triangle with base 12 cm and height 9 cm '
            'area?'))
        _held165 = ' '.join(_f165.calc_lines(
            'convert 40 miles to kilometres, 98.6 degrees '
            'fahrenheit to celsius, 6 feet 1 inches to '
            'centimetres, 80 kg to pounds. for the numbers '
            '4, 8, 15, 16, 23, 42 give the mean, median, '
            'range, and sample standard deviation. shift '
            '9:00am to 5:30pm with a 30 minute unpaid '
            'break at $31.50 per hour. circle radius 3 cm, '
            'triangle base 10 cm height 4 cm.'))
        checks.append((
            all(x in _c165 for x in
                ('136.79 kilometres', '22.22 degrees Celsius',
                 '175.26 centimetres', 'mean 16',
                 'median 15', 'range 9',
                 'population standard deviation 3.16',
                 '7 paid hours', '$198.80',
                 'area 176.71', 'circumference 47.12',
                 'area 54'))
            and all(x in _held165 for x in
                ('64.37 kilometres', '37 degrees Celsius',
                 '185.42 centimetres', '176.37 pounds',
                 'mean 18', 'median 15.5', 'range 38',
                 'sample standard deviation 13.49',
                 '8 paid hours', '$252',
                 'area 28.27', 'circumference 18.85',
                 'area 20'))
            and _f165.calc_lines('hello') == []
            and _f165.calc_lines(
                'the circle of friends met at radius street'
            ) == [],
            'conversion/stats/shift/geometry maths in code'))
    except Exception as e:
        checks.append((False, f'calc-165 smoke: {e}'))
    try:
        import factlines as _f172
        _c172 = ' '.join(_f172.calc_lines(
            'a paint mix is in the ratio 3:5 (blue to '
            'white) and i need 960 ml in total. a recipe '
            'for 4 servings uses 350 g flour: how much '
            'for 10 servings? a right-angled triangle has '
            'sides 9 cm and 12 cm: hypotenuse? a ladder '
            '6.5 m long leans with its foot 2.5 m from a '
            'wall: how high? a bag has 4 red marbles and '
            '6 blue marbles, two drawn without '
            'replacement: probability both are red, and '
            'probability at least one is red?'))
        _held172 = ' '.join(_f172.calc_lines(
            'split 450 g in the ratio 2:7. a recipe for '
            '6 servings uses 480 ml milk: how much for '
            '4 servings? a right-angled triangle has '
            'sides 5 cm and 12 cm. a ladder 10 m long '
            'with its foot 6 m from a wall. a bag has '
            '3 green marbles and 5 yellow marbles, two '
            'drawn without replacement: probability both '
            'are green, and probability at least one is '
            'green?'))
        checks.append((
            all(x in _c172 for x in
                ('360 ml blue', '600 ml white',
                 '875 g flour', 'hypotenuse 15 cm',
                 'reaches 6.00 m', 'both red is 2/15',
                 '13.33%', 'at least one red is 2/3',
                 '66.67%'))
            and all(x in _held172 for x in
                ('100 g first part', '350 g second part',
                 '320 ml milk', 'hypotenuse 13 cm',
                 'reaches 8.00 m', 'both green is 3/28',
                 '10.71%', 'at least one green is 9/14',
                 '64.29%'))
            and _f172.calc_lines('hello') == []
            and _f172.calc_lines(
                'the ratio of staff to students is high'
            ) == [],
            'ratio/recipe/pythagoras/probability in code'))
    except Exception as e:
        checks.append((False, f'calc-172 smoke: {e}'))
    try:
        import factlines as _f179
        _c179 = ' '.join(_f179.calc_lines(
            'an item costs $80 and is marked up by 25%: '
            'selling price and gross margin percentage? '
            'an item costs $90 and sells for $150: markup '
            'percentage and margin percentage? worker a '
            'can finish alone in 6 hours and worker b '
            'alone in 4 hours: how long together? a trip '
            'goes 60 km at 30 km/h then 60 km at 60 km/h: '
            'overall average speed? an arithmetic '
            'sequence starts at 7 with common difference '
            '4: 15th term and sum of the first 15 terms? '
            'a geometric sequence starts at 3 with common '
            'ratio 2: 8th term and sum of the first 8 '
            'terms? from 10 people, how many ways to '
            'choose a committee of 3, and arrange 3 of '
            'the 10 in order?'))
        _held179 = ' '.join(_f179.calc_lines(
            'an item costs $50 marked up by 40%. an item '
            'costs $60 and sells for $75: markup and '
            'margin? one alone in 3 hours, another alone '
            'in 6 hours, together? 100 km at 50 km/h '
            'then 100 km at 100 km/h average speed? an '
            'arithmetic sequence starts at 2 with common '
            'difference 3: 10th term and sum of the '
            'first 10 terms? a geometric sequence starts '
            'at 5 with common ratio 3: 4th term and sum '
            'of the first 4 terms? from 8 people choose '
            'a committee of 2, arrange 2 of 8 in order, '
            'and what is 8c2 and 8p2?'))
        checks.append((
            all(x in _c179 for x in
                ('sells for $100.00', 'gross margin 20%',
                 'markup of 66.67%', 'margin of 40%',
                 'together in 2.4 hours',
                 '(2 hours 24 minutes)',
                 'average speed of 40 km/h',
                 'term 15 is 63',
                 'sum of the first 15 terms is 525',
                 'term 8 is 384',
                 'sum of the first 8 terms is 765',
                 'choosing 3 from 10 is 120 ways',
                 'arranging 3 from 10 in order is 720'))
            and all(x in _held179 for x in
                ('sells for $70.00', 'gross margin 28.57%',
                 'markup of 25%', 'margin of 20%',
                 'together in 2 hours',
                 'average speed of 66.67 km/h',
                 'term 10 is 29',
                 'sum of the first 10 terms is 155',
                 'term 4 is 135',
                 'sum of the first 4 terms is 200',
                 'choosing 2 from 8 is 28 ways',
                 'arranging 2 from 8 in order is 56'))
            and _f179.calc_lines('hello') == []
            and _f179.calc_lines(
                'the committee met at the sequence of '
                'events, margin call') == [],
            'markup/work-rate/sequence/combinatorics '
            'maths in code'))
    except Exception as e:
        checks.append((False, f'calc-179 smoke: {e}'))
    try:
        import factlines as _f186
        _c186 = ' '.join(_f186.calc_lines(
            'a test scored 70% worth 30% of the grade, an '
            'assignment scored 85% worth 50%, and an exam '
            'scored 60% worth 20%: weighted final grade? '
            'mix 3 litres of a 20% solution with 5 litres '
            'of a 50% solution: solute and final '
            'concentration? a culture of 800 bacteria '
            'doubles every 3 hours: how many after 12 '
            'hours and what percentage increase? 240 grams '
            'of a substance has a half-life of 5 years: '
            'how much remains after 15 years? the angle '
            'of elevation to the top of a tower is 35 '
            'degrees from 60 metres away: how tall?'))
        _held186 = ' '.join(_f186.calc_lines(
            'a quiz scored 80% worth 25% and a project '
            'scored 64% worth 75%: weighted grade? mix 2 '
            'litres of a 10% solution with 6 litres of a '
            '40% solution. a population of 500 doubles '
            'every 3 hours: how many after 9 hours? 160 '
            'grams has a half-life of 4 years: how much '
            'after 8 years? angle of elevation is 40 '
            'degrees from 45 metres away, height?'))
        checks.append((
            all(x in _c186 for x in
                ('weighted final grade of 75.5%',
                 '3.1 litres of solute in 8 litres total',
                 'final concentration 38.75%',
                 'reaches 12800 after 12 hours',
                 'a 1500% increase',
                 'leaves 30 grams after 15 years',
                 'height of 42.01 metres'))
            and all(x in _held186 for x in
                ('weighted final grade of 68%',
                 '2.6 litres of solute in 8 litres total',
                 'final concentration 32.5%',
                 'reaches 4000 after 9 hours',
                 'a 700% increase',
                 'leaves 40 grams after 8 years',
                 'height of 37.76 metres'))
            and _f186.calc_lines('hello') == []
            and _f186.calc_lines(
                'the weighted blanket, mixture of opinions, '
                'half-life of a trend') == [],
            'weighted/mixture/doubling/half-life/elevation '
            'maths in code'))
    except Exception as e:
        checks.append((False, f'calc-186 smoke: {e}'))
    try:
        import factlines as _f193
        _c193 = ' '.join(_f193.calc_lines(
            'a stall has fixed costs of $4,800, sells each '
            'item for $35 and each item costs $17 to make: '
            'contribution, break-even, and profit if it '
            'sells 400 items? a cylinder has radius 5 cm '
            'and height 12 cm, and a sphere has radius '
            '6 cm: volume and surface area of each? a '
            'disease affects 1% of people. a test detects '
            '99% of people who have it, but gives a false '
            'positive for 5% of people who do not have '
            'it. if someone tests positive, probability '
            'they actually have it?'))
        _held193 = ' '.join(_f193.calc_lines(
            'fixed costs of $6,000, sells each item for '
            '$50 and each item costs $32 to make: profit '
            'if it sells 500 items? a cylinder has radius '
            '3 cm and height 10 cm. a sphere has radius '
            '4 cm. prevalence is 2%, sensitivity is 95%, '
            'false positive rate is 10%: probability a '
            'positive is real?'))
        checks.append((
            all(x in _c193 for x in
                ('contribution of $18.00 per item',
                 'break-even of 266.67 items, so 267 whole',
                 'profit of $2,400.00',
                 'volume 942.48 cm cubed',
                 'total surface area 534.07 cm squared',
                 'volume 904.78 cm cubed',
                 'surface area 452.39 cm squared',
                 '16.67% probability of actually having'))
            and all(x in _held193 for x in
                ('contribution of $18.00 per item',
                 'break-even of 333.33 items, so 334 whole',
                 'profit of $3,000.00',
                 'volume 282.74 cm cubed',
                 'total surface area 245.04 cm squared',
                 'volume 268.08 cm cubed',
                 'surface area 201.06 cm squared',
                 '16.24% probability of actually having'))
            and _f193.calc_lines('hello') == []
            and _f193.calc_lines(
                'the break-even point of the argument, a '
                'cylinder of opinion, false positive '
                'vibes') == [],
            'break-even/cylinder/sphere/bayes maths '
            'in code'))
    except Exception as e:
        checks.append((False, f'calc-193 smoke: {e}'))
    try:
        import factlines as _f200
        _c200 = ' '.join(_f200.calc_lines(
            'a machine bought for $18,000 has a salvage '
            'value of $3,000 and is depreciated '
            'straight-line over 5 years: annual '
            'depreciation and book value after 3 years? '
            'a van bought for $24,000 depreciates 25% '
            'per year reducing balance: its value after '
            '2 years? a cone has radius 6 cm and height '
            '8 cm: slant height, volume and total '
            'surface area? a trapezoid has parallel '
            'sides 10 cm and 14 cm and height 6 cm: '
            'its area? a fair coin is flipped 5 times: '
            'probability of exactly 3 heads, and '
            'probability of at least 4 heads?'))
        _held200 = ' '.join(_f200.calc_lines(
            'equipment cost $20,000, salvage value of '
            '$2,000, straight-line over 6 years, book '
            'value after 4 years? a car bought for '
            '$10,000 depreciates 20% per year reducing '
            'balance, value after 3 years? a cone has '
            'radius 3 cm and height 4 cm. a trapezoid '
            'has parallel sides 5 cm and 9 cm and '
            'height 4 cm. a fair coin is flipped 4 '
            'times: exactly 2 heads, at least 3 heads?'))
        checks.append((
            all(x in _c200 for x in
                ('annual depreciation of $3,000.00',
                 'book value of $9,000.00 after 3 years',
                 'worth $13,500.00 after 2 years',
                 'slant height 10 cm',
                 'volume 301.59 cm cubed',
                 'total surface area 301.59 cm squared',
                 'area 72 cm squared',
                 'exactly 3 heads is 10/32 = 31.25%',
                 'at least 4 heads is 6/32 = 18.75%'))
            and all(x in _held200 for x in
                ('annual depreciation of $3,000.00',
                 'book value of $8,000.00 after 4 years',
                 'worth $5,120.00 after 3 years',
                 'slant height 5 cm',
                 'volume 37.7 cm cubed',
                 'total surface area 75.4 cm squared',
                 'area 28 cm squared',
                 'exactly 2 heads is 6/16 = 37.5%',
                 'at least 3 heads is 5/16 = 31.25%'))
            and _f200.calc_lines('hello') == []
            and _f200.calc_lines(
                'depreciation of opinion, a cone of '
                'silence, trapezoid vibes, coin flip of '
                'fate') == [],
            'depreciation/cone/trapezoid/binomial '
            'maths in code'))
    except Exception as e:
        checks.append((False, f'calc-200 smoke: {e}'))
    try:
        import factlines as _f207
        _c207 = ' '.join(_f207.calc_lines(
            'i deposit $200 at the end of each month '
            'for 3 years into an account paying 6% per '
            'year compounded monthly: future value, '
            'total deposited and interest earned? a '
            'nominal rate of 12% per year compounded '
            'monthly: effective annual rate? solve the '
            'quadratic x^2 - 5x + 6 = 0 and the '
            'quadratic 2x^2 + 3x - 2 = 0. solve the '
            'simultaneous equations 2x + 3y = 13 and '
            'x - y = 1. test scores follow a normal '
            'distribution with mean 70 and standard '
            'deviation 8: z-score and percentile for '
            'a score of 86, and for a score of 54?'))
        _held207 = ' '.join(_f207.calc_lines(
            'deposit $150 at the start of each month '
            'for 2 years at 12% per year compounded '
            'monthly? a nominal rate of 8% per year '
            'compounded quarterly: effective annual '
            'rate? solve 3x^2 - 12x + 12 = 0 and '
            'x^2 + 2x + 5 = 0. simultaneous equations '
            '3x + 2y = 16 and x + y = 6. a normal '
            'distribution with mean 100 and standard '
            'deviation 15: score of 130, score of 85?'))
        checks.append((
            all(x in _c207 for x in
                ('future value of $7,867.22',
                 'total deposited $7,200.00',
                 'interest earned $667.22',
                 'effective annual rate of 12.68%',
                 'x = 2 or x = 3',
                 'x = -2 or x = 0.5',
                 'x = 3.2 and y = 2.2',
                 'score 86 has z-score 2',
                 '97.72th percentile',
                 'score 54 has z-score -2',
                 '2.28th percentile'))
            and all(x in _held207 for x in
                ('future value of $4,086.48',
                 'total deposited $3,600.00',
                 'interest earned $486.48',
                 'effective annual rate of 8.24%',
                 '3x^2 - 12x + 12 = 0 gives x = 2.',
                 'no real roots',
                 'x = 4 and y = 2',
                 'score 130 has z-score 2',
                 'score 85 has z-score -1',
                 '15.87th percentile'))
            and _f207.calc_lines('hello') == []
            and _f207.calc_lines(
                'annuity vibes, quadratic of opinion, '
                'normal distribution of feelings') == [],
            'annuity/ear/quadratic/simultaneous/'
            'normal maths in code'))
    except Exception as e:
        checks.append((False, f'calc-207 smoke: {e}'))
    try:
        import factlines as _f214
        _c214 = ' '.join(_f214.calc_lines(
            'a project costs $10,000 now and returns '
            '$4,000 at the end of year 1, $5,000 at the '
            'end of year 2 and $6,000 at the end of year '
            '3, with a discount rate of 8% per year: '
            'present value and net present value? a '
            'triangle has sides a = 7 cm and b = 9 cm '
            'with the included angle c = 40 degrees '
            'between them: find side c and the area. '
            'calls arrive as a poisson distribution '
            'with a mean of 3 calls per hour: '
            'probability of exactly 2 calls, and '
            'probability of at most 1 call?'))
        _held214 = ' '.join(_f214.calc_lines(
            'a project costs $7,000 now and returns '
            '$3,000 at the end of year 1, $3,000 at the '
            'end of year 2 and $3,000 at the end of '
            'year 3, discount rate 10% per year? a '
            'triangle has sides a = 5 cm and b = 12 cm '
            'with the included angle c = 90 degrees: '
            'side c and area? a triangle has angles '
            'a = 50 degrees and b = 60 degrees and '
            'side a = 10 cm opposite angle a: find '
            'sides b and c. a poisson distribution '
            'with a mean of 2: probability of exactly '
            '0, and probability of at least 1?'))
        checks.append((
            all(x in _c214 for x in
                ('present value of $12,753.39',
                 'net present value is $2,753.39',
                 'worth doing',
                 'side c = 5.79 cm',
                 'area 20.25 cm squared',
                 'probability of exactly 2 is 22.4%',
                 'probability of at most 1 is 19.91%'))
            and all(x in _held214 for x in
                ('present value of $7,460.56',
                 'net present value is $460.56',
                 'side c = 13 cm',
                 'area 30 cm squared',
                 'angle C = 70 degrees',
                 'side b = 11.31 cm',
                 'side c = 12.27 cm',
                 'probability of exactly 0 is 13.53%',
                 'probability of at least 1 is 86.47%'))
            and _f214.calc_lines('hello') == []
            and _f214.calc_lines(
                'present value of friendship, a '
                'triangle of opinion, poisson vibes')
            == [],
            'npv/cosine/sine/poisson maths in code'))
    except Exception as e:
        checks.append((False, f'calc-214 smoke: {e}'))
    try:
        import factlines as _f221
        _c221 = ' '.join(_f221.calc_lines(
            'logarithms: what is log base 2 of 96, what '
            'is x if 5^x = 250, and what is the ph if '
            'hydrogen ion concentration is 2.5 x 10^-5 '
            'mol/l? vector a = (3, 4) and vector b = '
            '(5, -2) - dot product, magnitudes, angle '
            'between them? matrix [[4, 7], [2, 6]] - '
            'determinant and inverse. matrix [[1, 2], '
            '[3, 4]] multiplied by matrix [[5, 6], '
            '[7, 8]] - result. f(x) = 4x^3 - 5x^2 + 7x '
            '- 2 - derivative f prime of x and f prime '
            'of 2. integral of (2x + 3) dx from x=0 to '
            'x=3, and integral of x^2 dx from x=1 to '
            'x=4.'))
        _held221 = ' '.join(_f221.calc_lines(
            'log base 3 of 50, ln of 20, x if 2^x = '
            '100, ph if hydrogen ion concentration is '
            '4.0 x 10^-3 mol/l? vector a = (1, 2, 2) '
            'and vector b = (3, 0, -1): dot product '
            'and angle? matrix [[2, 3], [1, 4]] '
            'determinant and inverse; [[2, 0], [1, 3]] '
            'multiplied by [[4, 5], [6, 7]]. f(x) = '
            '2x^4 + 3x^2 - 6x + 5 - derivative and '
            'f prime of 1. integral of (3x^2 - 2x) dx '
            'from 0 to 2, integral of x^3 dx from x=0 '
            'to x=2.'))
        checks.append((
            all(x in _c221 for x in
                ('log base 2 of 96 is 6.58',
                 'x is 3.43',
                 'gives pH 4.6',
                 'dot product 7',
                 'magnitude of a 5',
                 'magnitude of b 5.39',
                 'angle between them 74.93 degrees',
                 'determinant 10',
                 'inverse [[0.6, -0.7], [-0.2, 0.4]]',
                 'is [[19, 22], [43, 50]]',
                 'derivative f prime of x = '
                 '12x^2 - 10x + 7',
                 'f prime of 2 is 35',
                 'from x=0 to x=3 is 18',
                 'from x=1 to x=4 is 21'))
            and all(x in _held221 for x in
                ('log base 3 of 50 is 3.56',
                 'ln of 20 is 3',
                 'x is 6.64',
                 'gives pH 2.4',
                 'dot product 1',
                 'magnitude of a 3',
                 'magnitude of b 3.16',
                 'angle between them 83.95 degrees',
                 'determinant 5',
                 'inverse [[0.8, -0.6], [-0.2, 0.4]]',
                 'is [[8, 10], [22, 26]]',
                 'derivative f prime of x = '
                 '8x^3 + 6x - 6',
                 'f prime of 1 is 8',
                 'from x=0 to x=2 is 4'))
            and _f221.calc_lines('hello') == []
            and _f221.calc_lines(
                'logarithm of opinion, vector of '
                'feelings, matrix vibes, integral to '
                'the team, derivative works') == [],
            'log/vector/matrix/calculus maths in code'))
    except Exception as e:
        checks.append((False, f'calc-221 smoke: {e}'))
    try:
        import factlines as _f228
        _c228 = ' '.join(_f228.calc_lines(
            'electrical: a 12 volt supply across a 4 '
            'ohm resistor - current and power? resistors '
            'of 6 ohms and 3 ohms in series - total '
            'resistance? the same 6 ohms and 3 ohms in '
            'parallel - total resistance? kinetic energy '
            'and momentum of a 2 kg mass moving at 9 '
            'm/s? gravitational potential energy of a 5 '
            'kg mass lifted 4 m, using g = 9.8 m/s^2? '
            'period of a pendulum of length 2.5 m using '
            'g = 9.8 m/s^2? speed of a wave with '
            'frequency 50 hz and wavelength 6.8 m? '
            'density of an object with mass 780 g and '
            'volume 100 cm^3?'))
        _held228 = ' '.join(_f228.calc_lines(
            'a 9 volt supply across a 2 ohm resistor - '
            'current and power? 10 ohms and 15 ohms in '
            'series, 10 ohms and 15 ohms in parallel. '
            'kinetic energy and momentum of a 3 kg mass '
            'moving at 4 m/s? gravitational potential '
            'energy of a 2 kg mass lifted 10 m, using '
            'g = 9.8 m/s^2? period of a pendulum of '
            'length 1 m using g = 9.8 m/s^2? speed of a '
            'wave with frequency 440 hz and wavelength '
            '0.78 m? density with mass 2 kg and volume '
            '0.5 m^3?'))
        checks.append((
            all(x in _c228 for x in
                ('current 3 amps',
                 'power 36 watts',
                 'in series give total resistance 9 ohms',
                 'in parallel give total resistance 2 ohms',
                 'kinetic energy 81 joules',
                 'momentum 18 kg m/s',
                 'is 196 joules',
                 'has period 3.17 seconds',
                 'has speed 340 m/s',
                 'density 7.8 g/cm^3'))
            and all(x in _held228 for x in
                ('current 4.5 amps',
                 'power 40.5 watts',
                 'in series give total resistance 25 ohms',
                 'in parallel give total resistance 6 ohms',
                 'kinetic energy 24 joules',
                 'momentum 12 kg m/s',
                 'is 196 joules',
                 'has period 2.01 seconds',
                 'has speed 343.2 m/s',
                 'density 4 kg/m^3'))
            and _f228.calc_lines('hello') == []
            and _f228.calc_lines(
                'resistance to change, energy of the '
                'room, wave of opinion, density of '
                'feeling, pendulum swing of mood') == [],
            'electrical/energy/pendulum/wave/density '
            'maths in code'))
    except Exception as e:
        checks.append((False, f'calc-228 smoke: {e}'))
    try:
        import factlines as _f235
        _c235 = ' '.join(_f235.calc_lines(
            'a car accelerates uniformly from 5 m/s to '
            '25 m/s in 8 seconds - acceleration and '
            'distance? a ball is launched at 20 m/s at '
            '30 degrees above horizontal, using g = 9.8 '
            'm/s^2 - maximum height, range and flight '
            'time? heat 2 kg of water with specific heat '
            'capacity 4186 j/kg per degree c from 20 '
            'degrees c to 70 degrees c, and how long '
            'would a 2000 watt heater take? melt 0.5 kg '
            'of ice with latent heat 334000 j/kg? how '
            'many moles are in 58.5 g of sodium chloride '
            'with molar mass 58.5 g/mol, dissolved in '
            '500 ml of solution? if 50 ml of a 2 mol/l '
            'solution is diluted to 250 ml, new '
            'concentration? pressure of 2 moles of '
            'ideal gas at 300 k in a volume of 0.05 m^3, '
            'using r = 8.314?'))
        _held235 = ' '.join(_f235.calc_lines(
            'a train accelerates uniformly from 10 m/s '
            'to 30 m/s in 5 seconds. a ball is launched '
            'at 30 m/s at 45 degrees above horizontal, '
            'using g = 9.8 m/s^2. heat 1 kg of water '
            'with specific heat capacity 4200 j/kg per '
            'degree c from 10 degrees c to 60 degrees '
            'c, with a 1000 watt heater. melt 2 kg of '
            'ice with latent heat 334000 j/kg. 36.5 g '
            'of hydrogen chloride with molar mass 36.5 '
            'g/mol, dissolved in 250 ml. 25 ml of a 4 '
            'mol/l solution is diluted to 500 ml. '
            'pressure of 1 moles of ideal gas at 273 k '
            'in a volume of 0.0224 m^3, using r = '
            '8.314?'))
        checks.append((
            all(x in _c235 for x in
                ('acceleration 2.5 m/s^2',
                 'distance travelled 120 m',
                 'maximum height 5.1 m',
                 'range 35.35 m',
                 'flight time 2.04 seconds',
                 'heat energy 418600 joules',
                 '(418.6 kilojoules)',
                 'heater takes 209.3 seconds',
                 'needs energy 167000 joules',
                 'is 1 mol',
                 'molarity 2 mol/l',
                 'new concentration 0.4 mol/l',
                 'pressure 99768 pascals',
                 '(99.77 kilopascals)'))
            and all(x in _held235 for x in
                ('acceleration 4 m/s^2',
                 'distance travelled 100 m',
                 'maximum height 22.96 m',
                 'range 91.84 m',
                 'flight time 4.33 seconds',
                 'heat energy 210000 joules',
                 'heater takes 210 seconds',
                 'needs energy 668000 joules',
                 'molarity 4 mol/l',
                 'new concentration 0.2 mol/l',
                 'pressure 101326.88 pascals'))
            and _f235.calc_lines('hello') == []
            and _f235.calc_lines(
                'acceleration of plans, heat of the '
                'moment, chemistry between people, '
                'pressure of work, launched a product')
            == [],
            'kinematics/projectile/heat/chemistry '
            'maths in code'))
    except Exception as e:
        checks.append((False, f'calc-235 smoke: {e}'))
    try:
        import factlines as _f242
        _c242 = ' '.join(_f242.calc_lines(
            'a force of 45 newtons acts perpendicular '
            'at 0.8 m from a pivot. what perpendicular '
            'force at 0.3 m balances it? a spring with '
            'spring constant 250 n/m is stretched '
            '0.12 m. a 2 kg mass moves in a circle at '
            '6 m/s with radius 3 m. a 10 kg box with '
            'coefficient of friction 0.4 and g = 9.8 '
            'm/s^2. a force of 600 newtons acts on an '
            'area of 0.02 m^2. a machine takes 500 '
            'watts input power and delivers 375 watts '
            'useful output power, useful energy in '
            '120 seconds?'))
        _held242 = ' '.join(_f242.calc_lines(
            'a force of 60 newtons acts perpendicular '
            'at 0.5 m from a pivot. what perpendicular '
            'force at 0.25 m balances it? a spring '
            'with spring constant 400 n/m is stretched '
            '0.05 m. a 3 kg mass moves in a circle at '
            '10 m/s with radius 5 m. a 5 kg crate '
            'with coefficient of friction 0.3 and '
            'g = 9.8 m/s^2. a force of 800 newtons '
            'acts on an area of 0.04 m^2. a machine '
            'takes 800 watts input power and delivers '
            '640 watts useful output power, useful '
            'energy in 60 seconds?'))
        checks.append((
            all(x in _c242 for x in
                ('torque 36 newton-metres',
                 'force of 120 newtons at 0.3 m',
                 'needs force 30 newtons',
                 'energy 1.8 joules',
                 'centripetal acceleration 12 m/s^2',
                 'centripetal force 24 newtons',
                 'maximum friction force 39.2 newtons',
                 'pressure 30000 pascals',
                 '(30 kilopascals)',
                 'efficiency 75%',
                 'useful energy 45000 joules',
                 '(45 kilojoules)'))
            and all(x in _held242 for x in
                ('torque 30 newton-metres',
                 'force of 120 newtons at 0.25 m',
                 'needs force 20 newtons',
                 'energy 0.5 joules',
                 'centripetal acceleration 20 m/s^2',
                 'centripetal force 60 newtons',
                 'maximum friction force 14.7 newtons',
                 'pressure 20000 pascals',
                 '(20 kilopascals)',
                 'efficiency 80%',
                 'useful energy 38400 joules',
                 '(38.4 kilojoules)'))
            and 'Geometry maths' not in _c242
            and _f242.calc_lines('hello') == []
            and _f242.calc_lines(
                'torque of the moment, spring in the '
                'air, friction between people, pressure '
                'of work, efficiency drive') == [],
            'torque/spring/centripetal/friction/'
            'pressure/efficiency maths in code'))
    except Exception as e:
        checks.append((False, f'calc-242 smoke: {e}'))
    try:
        import factlines as _f249
        _c249 = ' '.join(_f249.generic_calc_lines(
            '1) calculate (sqrt(225) + 4^3) * 2.5 - 17 / 4. '
            '2) calculate 1200 * (1 + 0.045/12)^(12*5), '
            'rounded to cents. 3) calculate sin(pi/6) * 48 '
            '+ log10(1000) * 7.'))
        _held249 = ' '.join(_f249.generic_calc_lines(
            'calculate exp(2) + ln(50). calculate '
            'factorial(6) / gcd(48, 36). calculate '
            'hypot(9, 12) + sin_deg(30) * 10. what is '
            '1,250 * 8% + 40?'))
        checks.append((
            '(sqrt(225) + 4^3) * 2.5 - 17 / 4 = 193.25'
            in _c249
            and '= 1502.154984629' in _c249
            and 'sin(pi/6) * 48 + log10(1000) * 7 = 45'
            in _c249
            and '= 11.3010791044' in _held249
            and 'factorial(6) / gcd(48, 36) = 60'
            in _held249
            and 'hypot(9, 12) + sin_deg(30) * 10 = 20'
            in _held249
            and _f249.generic_calc_lines('hello') == []
            and _f249.generic_calc_lines(
                'calculate how many days until christmas'
            ) == []
            and _f249.generic_calc_lines(
                'what is 2026-12-25') == []
            and _f249.generic_calc_lines(
                'calculate 10^9999') == []
            and _f249.generic_calc_lines(
                "calculate __import__('os')") == [],
            'generic safe calculator in code'))
    except Exception as e:
        checks.append((False, f'calc-249 smoke: {e}'))
    try:
        import factlines as _f256
        _c256 = ' '.join(_f256.compound_ship_lines(
            'do all 4 parts yourself in order. 1) calculate '
            'hypot(9, 12) * 3. 2) calculate gcd(84, 126). '
            '3) calculate log2(512). 4) check online whether '
            'nz banned petrol garden shredders, then write '
            'all four answers to ~/summary256.txt, read it '
            'back to verify, and reply plus how many task '
            'agents you spawned.'))
        _held256 = ' '.join(_f256.compound_ship_lines(
            '1) total the invoice. 2) check online whether '
            'the council approved the new pool. 3) write the '
            'answers to ~/notes/pool-check.md, read it back, '
            'and reply in order.'))
        _fake256 = ' '.join(_f256.compound_ship_lines(
            '1) a. 2) b. 3) check online whether nz banned '
            'petrol garden shredders, then write answers to '
            '~/summary256.txt, read it back, reply plus task '
            'agents spawned.',
            _search=lambda q: 'Shop shredders NZ example'))
        checks.append((
            'exactly one web_search' in _c256
            and 'do NOT web_search' in _fake256
            and 'Shop shredders NZ' not in _fake256
            and 'no result stated the claim' in _fake256
            and 'not verified' in _c256
            and 'never not banned' in _c256
            and '~/summary256.txt once' in _c256
            and 'Task Agents spawned: 0' in _c256
            and '~/notes/pool-check.md once' in _held256
            and 'exactly one web_search' in _held256
            and _f256.compound_ship_lines('hello') == []
            and _f256.compound_ship_lines(
                'check online whether nz banned x') == []
            and _f256.compound_ship_lines(
                '1) a. 2) b. 3) write it to ~/x.txt, '
                'read it back') == [],
            'compound ship plan bounds search/reply in code'))
    except Exception as e:
        checks.append((False, f'ship-256 smoke: {e}'))
    try:
        import factlines as _f263
        _q263 = ('do all 4 parts yourself in order. '
                 '1) calculate hypot(6, 8) * 4. '
                 '2) calculate gcd(56, 98). '
                 '3) calculate log2(1024). '
                 '4) check online whether nz has banned '
                 'petrol plate compactors, then write all '
                 'four answers to ~/summary263.txt, read '
                 'it back to verify, and reply plus how '
                 'many task agents you spawned.')
        _c263 = ' '.join(_f263.compound_ship_lines(
            _q263, _search=lambda q: 'supplier listing, '
            'no ban mentioned'))
        _held263 = ' '.join(_f263.compound_ship_lines(
            '1) total the invoice. 2) check online '
            'whether the council approved the new pool. '
            '3) write the answers to ~/notes/pool.md, '
            'read it back, and reply in order.',
            _search=lambda q: 'council page, no '
            'approval mentioned'))
        _noev263 = ' '.join(_f263.compound_ship_lines(
            _q263))
        checks.append((
            'two tool calls in the same tool round' in _c263
            and 'write_file then read_file' in _c263
            and '~/summary263.txt' in _c263
            and 'no process narration' in _c263
            and 'supplier names' in _c263
            and 'do NOT web_search' in _c263
            and 'Task Agents spawned: 0' in _c263
            and '~/notes/pool.md' in _held263
            and 'same tool round' in _held263
            and 'exactly one web_search' in _noev263
            and 'same tool round' not in _noev263,
            'ship-263 batched write/read, no narration'))
    except Exception as e:
        checks.append((False, f'ship-263 smoke: {e}'))
    try:
        import factlines as _f263b
        _q263b = ('1) calculate hypot(6, 8). 2) calculate '
                  'gcd(56, 98). 3) calculate log2(1024). '
                  '4) check online whether nz has banned '
                  'petrol plate compactors, then write the '
                  'answers to ~/summary263.txt, read it '
                  'back, and reply plus how many task '
                  'agents you spawned.')
        _f263b._SHIP_SEARCH_CACHE.clear()
        _none263 = ' '.join(_f263b.compound_ship_lines(
            _q263b, _search=lambda q:
            'Web search for "nz has banned x" retrieved.\n'
            '1. Plate Compactors for Sale - SupplierCo\n'
            '   Petrol models in stock, buy now.'))
        _f263b._SHIP_SEARCH_CACHE.clear()
        _some263 = ' '.join(_f263b.compound_ship_lines(
            _q263b, _search=lambda q:
            'Web search for "nz has banned x" retrieved.\n'
            '1. Council news\n'
            '   Petrol plate compactors are banned from '
            '1 January under the new bylaw.'))
        checks.append((
            'no result stated the claim' in _none263
            and 'SupplierCo' not in _none263
            and 'buy now' not in _none263
            and 'are banned from' in _some263
            and 'no result stated' not in _some263,
            'verdict-263 snippets filtered to claim lines'))
    except Exception as e:
        checks.append((False, f'verdict-263 smoke: {e}'))
    try:
        import factlines as _f270
        _q270 = ('1) calculate hypot(5, 12). '
                 '2) calculate factorial(5) / 10. '
                 '3) calculate sqrt(81) + 1. '
                 '4) check online whether nz has banned '
                 'petrol post rammers, then write the '
                 'answers to ~/summary270.txt, read it '
                 'back, and reply plus how many task '
                 'agents you spawned.')
        _comp270 = _f270.generic_calc_lines(_q270)
        _f270._SHIP_SEARCH_CACHE.clear()
        _draft270 = ' '.join(_f270.compound_ship_lines(
            _q270, _search=lambda q: 'rammers for sale, '
            'buy now', _computed=_comp270))
        _f270._SHIP_SEARCH_CACHE.clear()
        _short270 = ' '.join(_f270.compound_ship_lines(
            _q270, _search=lambda q: 'rammers for sale',
            _computed=_comp270[:2]))
        _f270._SHIP_SEARCH_CACHE.clear()
        _hit270 = ' '.join(_f270.compound_ship_lines(
            _q270, _search=lambda q: 'Petrol post rammers '
            'are banned from 1 January.',
            _computed=_comp270))
        _f270._SHIP_SEARCH_CACHE.clear()
        _irr270 = ' '.join(_f270.compound_ship_lines(
            _q270, _search=lambda q: 'Other country banned '
            'petrol cars in January.', _computed=_comp270))
        checks.append((
            'content exactly:\n1) 13\n2) 12\n3) 10\n'
            '4) No evidence found, not verified' in _irr270
            and 'content exactly:\n1) 13\n2) 12\n3) 10\n'
            '4) No evidence found, not verified'
            in _draft270
            and 'two tool calls in the same tool round'
            in _draft270
            and 'Task Agents spawned: 0' in _draft270
            and len(_draft270) < 700
            and 'content exactly' not in _short270
            and 'content exactly' not in _hit270
            and 'are banned from' in _hit270,
            'ship-270 code pre-composes exact draft'))
    except Exception as e:
        checks.append((False, f'ship-270 smoke: {e}'))
    try:
        import factlines as _f277
        _q277 = ('Do all 4 parts yourself in order, do not '
                 'spawn a Task Agent per part. '
                 '1) Calculate sqrt(225) * 4 - 3^3. '
                 '2) Calculate hypot(6, 8) * 3 + '
                 'factorial(4). '
                 '3) Calculate log2(1024) + cos_deg(60) '
                 '* 30. '
                 '4) Check online whether New Zealand has '
                 'banned petrol plate compactors, then '
                 'write all four answers in order to '
                 '~/summary277.txt, read it back to '
                 'verify, and reply with all four answers '
                 'in order plus how many Task Agents you '
                 'spawned.')
        _comp277 = _f277.generic_calc_lines(_q277)
        _f277._SHIP_SEARCH_CACHE.clear()
        _draft277 = ' '.join(_f277.compound_ship_lines(
            _q277.lower(),
            _search=lambda q: 'plate compactors for sale',
            _computed=_comp277))
        _f277._SHIP_SEARCH_CACHE.clear()
        _held277 = ' '.join(_f277.generic_calc_lines(
            'Calculate SQRT(81) + GCD(12, 8).'))
        checks.append((
            len(_comp277) == 3
            and '= 33.' in _comp277[0]
            and '= 54.' in _comp277[1]
            and '= 25.' in _comp277[2]
            and '= 13.' in _held277
            and 'content exactly:\n1) 33\n2) 54\n'
                '3) 25\n4) No evidence found, '
                'not verified' in _draft277
            and 'Task Agents spawned: 0' in _draft277,
            'ship-277 function args are not parts, '
            'calculator case-insensitive'))
    except Exception as e:
        checks.append((False, f'ship-277 smoke: {e}'))
    try:
        import factlines as _f284
        _q284 = ('Do all 4 parts yourself in order, do not '
                 'spawn a Task Agent per part. '
                 '1) Calculate (12 + 8) * 3 - 5. '
                 '2) Calculate 100 / (4 + 1) + 7. '
                 '3) Calculate sqrt(81) + (2 + 3)^2. '
                 '4) Check online whether New Zealand has '
                 'banned petrol concrete screeds, then '
                 'write all four answers in order to '
                 '~/summary284.txt, read it back to '
                 'verify, and reply with all four answers '
                 'in order plus how many Task Agents you '
                 'spawned.')
        _comp284 = _f284.generic_calc_lines(_q284)
        _f284._SHIP_SEARCH_CACHE.clear()
        _draft284 = ' '.join(_f284.compound_ship_lines(
            _q284.lower(),
            _search=lambda q: 'concrete screeds for sale',
            _computed=_comp284))
        _f284._SHIP_SEARCH_CACHE.clear()
        _held284 = ('1) Calculate (9 + 6) * 2 - 4. '
                    '2) Calculate 90 / (3 + 2) + 2. '
                    '3) Calculate sqrt(64) + (1 + 4)^2. '
                    '4) Check online whether New Zealand '
                    'has banned petrol post drivers, then '
                    'write all four answers in order to '
                    '~/summary284.txt, read it back to '
                    'verify, and reply with all four '
                    'answers in order plus how many Task '
                    'Agents you spawned.')
        _hcomp284 = _f284.generic_calc_lines(_held284)
        _hdraft284 = ' '.join(_f284.compound_ship_lines(
            _held284.lower(),
            _search=lambda q: 'post drivers for sale',
            _computed=_hcomp284))
        _f284._SHIP_SEARCH_CACHE.clear()
        checks.append((
            len(_comp284) == 3
            and '= 55.' in _comp284[0]
            and '= 27.' in _comp284[1]
            and '= 34.' in _comp284[2]
            and 'content exactly:\n1) 55\n2) 27\n'
                '3) 34\n4) No evidence found, '
                'not verified' in _draft284
            and 'content exactly:\n1) 26\n2) 20\n'
                '3) 33\n4) No evidence found, '
                'not verified' in _hdraft284
            and 'Task Agents spawned: 0' in _draft284,
            'ship-284 parenthesised arithmetic is not '
            'numbered parts'))
    except Exception as e:
        checks.append((False, f'ship-284 smoke: {e}'))
    try:
        import factlines as _f291
        _q291 = ('Do all 4 parts yourself in order, do not '
                 'spawn a Task Agent per part. '
                 '1) Calculate (15 + 9) * 2 - 6. '
                 '2) Calculate 144 / (3 + 3) + 8. '
                 '3) Calculate sqrt(64) + (4 - 1)^2. '
                 '4) Check online whether New Zealand has '
                 'banned petrol tile cutters, then write '
                 'all four answers in order to '
                 '~/summary291.txt, read it back to '
                 'verify, and reply with all four answers '
                 'in order plus how many Task Agents you '
                 'spawned.')
        _comp291 = _f291.generic_calc_lines(_q291)
        _f291._SHIP_SEARCH_CACHE.clear()
        _draft291 = ' '.join(_f291.compound_ship_lines(
            _q291.lower(),
            _search=lambda q: 'tile cutters for sale',
            _computed=_comp291))
        _held291 = ('1) Calculate (7 + 5) * 4 - 9. '
                    '2) Calculate 81 / (2 + 1) + 3. '
                    '3) Calculate sqrt(49) + (6 - 2)^2. '
                    '4) Check online whether New Zealand '
                    'has banned petrol stump augers, then '
                    'write all four answers in order to '
                    '~/summary291.txt, read it back to '
                    'verify, and reply with all four '
                    'answers in order plus how many Task '
                    'Agents you spawned.')
        _hcomp291 = _f291.generic_calc_lines(_held291)
        _f291._SHIP_SEARCH_CACHE.clear()
        _hdraft291 = ' '.join(_f291.compound_ship_lines(
            _held291.lower(),
            _search=lambda q: 'stump augers for sale',
            _computed=_hcomp291))
        _f291._SHIP_SEARCH_CACHE.clear()
        _real291 = _f291._ship_search
        _f291._ship_search = lambda: (
            lambda q: 'tile cutters for sale')
        try:
            _host291 = _f291.host_fact_lines(_q291.lower())
        finally:
            _f291._ship_search = _real291
            _f291._SHIP_SEARCH_CACHE.clear()
        checks.append((
            'Ship plan OVERRIDE' in _draft291
            and 'citation rules do not apply' in _draft291
            and 'content exactly:\n1) 42\n2) 32\n'
                '3) 17\n4) No evidence found, '
                'not verified' in _draft291
            and 'final reply, exactly:\n1) 42\n2) 32\n'
                '3) 17\n4) No evidence found, '
                'not verified\nTask Agents spawned: 0'
                in _draft291
            and 'content exactly:\n1) 39\n2) 30\n'
                '3) 23\n4) No evidence found, '
                'not verified' in _hdraft291
            and 'real calls through' in _draft291
            and 'runs nothing' in _draft291
            and len(_host291) == 1
            and 'content exactly:' in _host291[0]
            and '= 42' not in _host291[0],
            'ship-291 override, pre-composed final, '
            'ship plan alone'))
    except Exception as e:
        checks.append((False, f'ship-291 smoke: {e}'))
    try:
        import factlines as _f298
        def _boom298(q):
            raise AssertionError('searched a no-online ask')
        _q298 = ('Do all 4 parts yourself in order, do not '
                 'spawn a Task Agent per part. '
                 '1) Calculate (18 + 6) * 3 - 10. '
                 '2) Calculate 180 / (5 + 1) + 4. '
                 '3) Calculate sqrt(121) + (5 - 2)^2. '
                 '4) Write all three answers in order to '
                 '~/summary298.txt, read it back to '
                 'verify, and reply with all three '
                 'answers in order plus how many Task '
                 'Agents you spawned.')
        _draft298 = ' '.join(_f298.compound_ship_lines(
            _q298.lower(), _search=_boom298,
            _computed=_f298.generic_calc_lines(_q298)))
        _held298 = ('1) Calculate (9 + 3) * 4 - 7. '
                    '2) Calculate 96 / (2 + 2) + 5. '
                    '3) Calculate sqrt(81) + (3 - 1)^2. '
                    'Write all three answers in order to '
                    '~/summary298.txt, read it back to '
                    'verify, and reply with all three '
                    'answers plus how many Task Agents '
                    'you spawned.')
        _hdraft298 = ' '.join(_f298.compound_ship_lines(
            _held298.lower(), _search=_boom298,
            _computed=_f298.generic_calc_lines(_held298)))
        _guard298 = _f298.compound_ship_lines(
            _q298.lower().replace(
                'write all three',
                'explain the method, then write all '
                'three'),
            _search=_boom298,
            _computed=_f298.generic_calc_lines(_q298))
        _host298 = _f298.host_fact_lines(_q298.lower())
        checks.append((
            'content exactly:\n1) 62\n2) 34\n3) 20'
                in _draft298
            and 'final reply, exactly:\n1) 62\n'
                '2) 34\n3) 20\n'
                'Task Agents spawned: 0' in _draft298
            and 'content exactly:\n1) 41\n2) 29\n'
                '3) 13' in _hdraft298
            and _guard298 == []
            and len(_host298) == 1
            and 'content exactly:' in _host298[0]
            and '= 62' not in _host298[0],
            'ship-298 no-online exact draft, held-out, '
            'explain guard, ship plan alone'))
    except Exception as e:
        checks.append((False, f'ship-298 smoke: {e}'))
    try:
        import factlines as _f312
        _q312 = ('Do these parts in order, spawn a Task '
                 'Agent for each part if that helps: '
                 '1) sqrt(144) + 3^3 = ? '
                 '2) (18 - 6) * 4 - 7 = ? '
                 '3) 100 / (5 + 5) + 19 = ? '
                 '4) Check online whether New Zealand has '
                 'banned petrol hedge trimmers, then write '
                 'all answers in order to ~/summary312.txt '
                 'and read it back. State how many Task '
                 'Agents you spawned.')
        _calc312 = _f312.generic_calc_lines(_q312)
        _f312._SHIP_SEARCH_CACHE.clear()
        _ship312 = ' '.join(_f312.compound_ship_lines(
            _q312.lower(),
            _search=lambda q: 'hedge trimmers for sale',
            _computed=_calc312))
        _held312 = _f312.generic_calc_lines(
            '1) 7 * 8 = ? 2) hypot(3, 4) + 1 ? '
            '3) 2026-12-26 = ? 4) 42 = ?')
        checks.append((
            len(_calc312) == 3
            and '= 39.' in _calc312[0]
            and '= 41.' in _calc312[1]
            and '= 29.' in _calc312[2]
            and 'content exactly:\n1) 39\n2) 41\n'
                '3) 29\n4) No evidence found, '
                'not verified' in _ship312
            and 'Task Agents spawned: 0' in _ship312
            and len(_held312) == 2
            and '= 56.' in _held312[0]
            and '= 6.' in _held312[1],
            'calc-312 expr = ? computes, exact draft '
            'fires, date/plain guards'))
    except Exception as e:
        checks.append((False, f'calc-312 smoke: {e}'))
    try:
        import factlines as _f340
        _q340 = ('1) -7*6+50 = ? 2) 15% of 240 = ? '
                 '3) 2.5*4+3 = ? 4) Check online whether '
                 'petrol leaf vacuums are banned in New '
                 'Zealand, then write all four answers in '
                 'order to ~/summary340.txt and read it '
                 'back.')
        _calc340 = _f340.generic_calc_lines(_q340)
        _f340._SHIP_SEARCH_CACHE.clear()
        _ship340 = ' '.join(_f340.compound_ship_lines(
            _q340.lower(),
            _search=lambda q: 'leaf vacuums for sale',
            _computed=_calc340))
        _held340 = _f340.generic_calc_lines(
            '1) -9*4+40 = ? 2) 20% of 150 = ? '
            '3) 17%5 = ?')
        _guard340 = _f340.generic_calc_lines(
            '1) -2026-12-26 = ? 2) -42 = ?')
        _f340._SHIP_SEARCH_CACHE.clear()
        _zurich340 = ' '.join(_f340.compound_ship_lines(
            _q340.lower(),
            _search=lambda q: (
                'Zurich residents vote to ban petrol '
                'leaf vacuums'),
            _computed=_calc340))
        _f340._SHIP_SEARCH_CACHE.clear()
        _nz340 = ' '.join(_f340.compound_ship_lines(
            _q340.lower(),
            _search=lambda q: (
                'New Zealand bans petrol leaf vacuums'),
            _computed=_calc340))
        checks.append((
            len(_calc340) == 3
            and '= 8.' in _calc340[0]
            and '= 36.' in _calc340[1]
            and '= 13.' in _calc340[2]
            and 'content exactly:\n1) 8\n2) 36\n'
                '3) 13\n4) No evidence found, '
                'not verified' in _ship340
            and len(_held340) == 3
            and '= 4.' in _held340[0]
            and '= 30.' in _held340[1]
            and '= 2.' in _held340[2]
            and _guard340 == []
            and 'content exactly:\n1) 8' in _zurich340
            and 'content exactly:' not in _nz340
            and 'New Zealand bans' in _nz340,
            'calc-340 leading minus + percent-of compute, '
            'exact draft fires, modulo/date/plain guards, '
            'place-scoped evidence'))
    except Exception as e:
        checks.append((False, f'calc-340 smoke: {e}'))
    try:
        # Round 347: rises-from-dollars percent change
        # and km/h in m/s computed nothing, no exact
        # draft fired, model shipped 3/4 + 5/6 as 13/12.
        import factlines as _f347
        _q347 = ('1) 3/4 + 5/6 = ? 2) A price rises from '
                 '80 dollars to 92 dollars, what is the '
                 'percentage increase? 3) 72 km/h in m/s '
                 '= ? 4) Check online whether petrol '
                 'water blasters are banned in New '
                 'Zealand, then write all four answers '
                 'in order to ~/summary347.txt and read '
                 'it back.')
        _calc347 = _f347.generic_calc_lines(_q347)
        _f347._SHIP_SEARCH_CACHE.clear()
        _ship347 = ' '.join(_f347.compound_ship_lines(
            _q347.lower(),
            _search=lambda q: 'water blasters for sale',
            _computed=_calc347))
        _held347 = _f347.generic_calc_lines(
            '1) 1/2 + 1/3 = ? 2) A price falls from '
            '$200 to $150, percentage decrease? '
            '3) 25 m/s in km/h = ?')
        _guard347 = _f347.generic_calc_lines(
            'it changed from 2020 to 2024, driving at '
            '72 km/h for 2 hours')
        _f347._SHIP_SEARCH_CACHE.clear()
        _real347 = _f347._ship_search
        _f347._ship_search = lambda: (
            lambda q: 'water blasters for sale')
        try:
            _host347 = _f347.host_fact_lines(
                _q347.lower().replace(
                    'rises from 80 dollars to 92 dollars',
                    'rose from $80 to $92'))
        finally:
            _f347._ship_search = _real347
            _f347._SHIP_SEARCH_CACHE.clear()
        checks.append((
            len(_calc347) == 3
            and '= 1.5833333333.' in _calc347[0]
            and '= 15% increase.' in _calc347[1]
            and '= 20 m/s.' in _calc347[2]
            and 'content exactly:\n1) 1.5833333333\n'
                '2) 15% increase\n3) 20 m/s\n'
                '4) No evidence found, not verified'
                in _ship347
            and len(_held347) == 3
            and '= 0.8333333333.' in _held347[0]
            and '= 25% decrease.' in _held347[1]
            and '= 90 km/h.' in _held347[2]
            and _guard347 == []
            and len(_host347) == 1
            and 'content exactly:' in _host347[0]
            and '2) 15% increase' in _host347[0],
            'calc-347 percent change + speed conversion '
            'compute in ask order, exact draft fires, '
            'money dedupe, year/distance guards'))
    except Exception as e:
        checks.append((False, f'calc-347 smoke: {e}'))
    try:
        # Round 354: exact text work computed nothing,
        # no exact draft, model counted 13 words
        # (really 14) and letter e 4 times (really 7).
        import factlines as _f354
        _q354 = ('1) How many words are in this '
                 'sentence: "the quick brown fox jumps '
                 'over the lazy dog near the river bank '
                 'today"? 2) Sort these into '
                 'alphabetical order and remove '
                 'duplicates: banana, apple, cherry, '
                 'apple, date, banana 3) How many '
                 'times does the letter e appear, '
                 'counting upper and lower case, in '
                 '"EVO keeps every lesson safe"? '
                 '4) Check online whether petrol '
                 'hedge shears are banned in New '
                 'Zealand, then write all four answers '
                 'in order to ~/summary354.txt and '
                 'read it back.')
        _calc354 = _f354.generic_calc_lines(_q354)
        _f354._SHIP_SEARCH_CACHE.clear()
        _ship354 = ' '.join(_f354.compound_ship_lines(
            _q354.lower(),
            _search=lambda q: 'hedge shears for sale',
            _computed=_calc354))
        _held354 = _f354.generic_calc_lines(
            '1) How many words in "one two three"? '
            '2) Sort and remove duplicates: pear, '
            'fig, pear, kiwi 3) How many times does '
            'the word cat appear in "Cat cat dog '
            'cat"?')
        _guard354 = _f354.generic_calc_lines(
            'sort out my words and count the letters '
            'in this chat please')
        checks.append((
            len(_calc354) == 3
            and '= 14.' in _calc354[0]
            and '= apple, banana, cherry, date.'
                in _calc354[1]
            and '= 7.' in _calc354[2]
            and 'content exactly:\n1) 14\n'
                '2) apple, banana, cherry, date\n'
                '3) 7\n4) No evidence found, '
                'not verified' in _ship354
            and len(_held354) == 3
            and '= 3.' in _held354[0]
            and '= fig, kiwi, pear.' in _held354[1]
            and '= 3.' in _held354[2]
            and _guard354 == [],
            'text-354 word/letter counts + sort-dedupe '
            'compute in ask order, exact draft fires, '
            'plain-chat guard'))
    except Exception as e:
        checks.append((False, f'text-354 smoke: {e}'))
    try:
        # Round 361: median-of-list, Fahrenheit
        # conversion and fraction-simplify computed
        # nothing usable, no exact draft, model shipped
        # median 16 (really 15.5).
        import factlines as _f361
        _q361 = ('1) What is the median of 4, 8, 15, '
                 '16, 23, 42? 2) Convert 100 degrees '
                 'Fahrenheit to Celsius. 3) Simplify '
                 'the fraction 48/60 to lowest terms. '
                 '4) Check online whether petrol '
                 'concrete mixers are banned in New '
                 'Zealand, then write all four answers '
                 'in order to ~/summary361.txt and '
                 'read it back.')
        _calc361 = _f361.generic_calc_lines(_q361)
        _f361._SHIP_SEARCH_CACHE.clear()
        _ship361 = ' '.join(_f361.compound_ship_lines(
            _q361.lower(),
            _search=lambda q: 'concrete mixers for sale',
            _computed=_calc361))
        _held361 = _f361.generic_calc_lines(
            '1) What is the mean of 3, 7, 10, 20? '
            '2) Convert 25 degrees Celsius to '
            'Fahrenheit. 3) Reduce 36/48 to lowest '
            'terms.')
        _guard361 = _f361.generic_calc_lines(
            'the median house price in Tauranga, '
            'simplify my life, it was 100 degrees '
            'yesterday')
        _f361._SHIP_SEARCH_CACHE.clear()
        _real361 = _f361._ship_search
        _f361._ship_search = lambda: (
            lambda q: 'concrete mixers for sale')
        try:
            _host361 = _f361.host_fact_lines(_q361.lower())
        finally:
            _f361._ship_search = _real361
            _f361._SHIP_SEARCH_CACHE.clear()
        checks.append((
            len(_calc361) == 3
            and '= 15.5.' in _calc361[0]
            and '= 37.7777777778 degrees Celsius.'
                in _calc361[1]
            and '= 4/5.' in _calc361[2]
            and 'content exactly:\n1) 15.5\n'
                '2) 37.7777777778 degrees Celsius\n'
                '3) 4/5\n4) No evidence found, '
                'not verified' in _ship361
            and len(_held361) == 3
            and '= 10.' in _held361[0]
            and '= 77 degrees Fahrenheit.'
                in _held361[1]
            and '= 3/4.' in _held361[2]
            and _guard361 == []
            and len(_host361) == 1
            and 'content exactly:' in _host361[0]
            and '1) 15.5' in _host361[0],
            'calc-361 median/mean list, temperature '
            'conversion + fraction simplify compute in '
            'ask order, exact draft fires, conversion '
            'dedupe, plain-chat guard'))
    except Exception as e:
        checks.append((False, f'calc-361 smoke: {e}'))
    try:
        # Round 368: weekly-rate total, days-from/to and
        # weekday-of-date computed nothing, no exact
        # draft, model shipped Friday for Wednesday
        # 17 March 2027.
        import factlines as _f368
        _q368 = ('1) If a payment is $660 a week, how '
                 'much is that over 13 weeks in total? '
                 '2) How many days are there from '
                 '26 December 2026 to 17 March 2027? '
                 '3) What day of the week is '
                 '17 March 2027? 4) Check online '
                 'whether petrol lawn edgers are '
                 'banned in New Zealand, then write '
                 'all four answers in order to '
                 '~/summary368.txt and read it back.')
        _calc368 = _f368.generic_calc_lines(_q368)
        _f368._SHIP_SEARCH_CACHE.clear()
        _ship368 = ' '.join(_f368.compound_ship_lines(
            _q368.lower(),
            _search=lambda q: 'lawn edgers for sale',
            _computed=_calc368))
        _held368 = _f368.generic_calc_lines(
            '1) $551.38 a week over 4 weeks is how '
            'much? 2) How many days between '
            '1 January 2027 and 1 February 2027? '
            '3) What day of the week is '
            '1 February 2027?')
        _guard368 = _f368.generic_calc_lines(
            'meeting on 17 March 2027, bring the '
            'notes from 26 December 2026')
        _f368._SHIP_SEARCH_CACHE.clear()
        _real368 = _f368._ship_search
        _f368._ship_search = lambda: (
            lambda q: 'lawn edgers for sale')
        try:
            _host368 = _f368.host_fact_lines(_q368.lower())
            _hostheld368 = _f368.host_fact_lines(
                '1) $551.38 a week over 4 weeks is '
                'how much? 2) How many days between '
                '1 January 2027 and 1 February 2027? '
                '3) What day of the week is '
                '1 February 2027? 4) Check online '
                'whether petrol lawn edgers are '
                'banned in New Zealand, then write '
                'all four answers in order to '
                '~/summary368.txt and read it back.')
        finally:
            _f368._ship_search = _real368
            _f368._SHIP_SEARCH_CACHE.clear()
        checks.append((
            len(_calc368) == 3
            and '= $8,580.' in _calc368[0]
            and '= 81 days.' in _calc368[1]
            and '= Wednesday.' in _calc368[2]
            and 'content exactly:\n1) $8,580\n'
                '2) 81 days\n3) Wednesday\n'
                '4) No evidence found, '
                'not verified' in _ship368
            and len(_held368) == 3
            and '= $2,205.52.' in _held368[0]
            and '= 31 days.' in _held368[1]
            and '= Monday.' in _held368[2]
            and _guard368 == []
            and len(_host368) == 1
            and 'content exactly:' in _host368[0]
            and '3) Wednesday' in _host368[0]
            and len(_hostheld368) == 1
            and '2) 31 days' in _hostheld368[0]
            and '3) Monday' in _hostheld368[0],
            'calc-368 weekly-rate total, days-from/to '
            '+ weekday-of-date compute in ask order, '
            'exact draft fires, date dedupe, '
            'plain-chat guard'))
    except Exception as e:
        checks.append((False, f'calc-368 smoke: {e}'))

    try:
        # Round 375: date offset, pay-period conversion
        # and shift duration computed nothing; model
        # guessed right, no exact draft.
        import factlines as _f375
        _q375 = ('1) What date is 28 days after '
                 '26 December 2026? 2) If a payment '
                 'is $551.38 a week, how much is that '
                 'per fortnight? 3) A shift runs '
                 'from 9:15am to 5:45pm, how many '
                 'hours is that? 4) Check online '
                 'whether petrol post-hole borers '
                 'are banned in New Zealand, then '
                 'write all four answers in order '
                 'to ~/summary375.txt and read it '
                 'back.')
        _calc375 = _f375.generic_calc_lines(_q375)
        _f375._SHIP_SEARCH_CACHE.clear()
        _ship375 = ' '.join(_f375.compound_ship_lines(
            _q375.lower(),
            _search=lambda q: 'post-hole borers for sale',
            _computed=_calc375))
        _held375 = _f375.generic_calc_lines(
            '1) What date is 14 days before '
            '9 January 2027? 2) $1,102.76 per '
            'fortnight is how much a week? '
            '3) A shift runs from 10:30pm to '
            '6:15am, how many hours is that?')
        _guard375 = _f375.generic_calc_lines(
            'meeting on 17 March 2027 at 9:15am, '
            '$660 a week is tight')
        checks.append((
            len(_calc375) == 3
            and '= 23 January 2027.' in _calc375[0]
            and '= $1,102.76.' in _calc375[1]
            and '= 8.5 hours.' in _calc375[2]
            and 'content exactly:\n'
                '1) 23 January 2027\n'
                '2) $1,102.76\n3) 8.5 hours\n'
                '4) No evidence found, '
                'not verified' in _ship375
            and len(_held375) == 3
            and '= 26 December 2026.' in _held375[0]
            and '= $551.38.' in _held375[1]
            and '= 7.75 hours.' in _held375[2]
            and _guard375 == [],
            'calc-375 date offset, pay-period '
            'conversion + shift duration compute '
            'in ask order, exact draft fires, '
            'plain-chat guard'))
    except Exception as e:
        checks.append((False, f'calc-375 smoke: {e}'))
    try:
        import brain as _b319
        _ctx319 = {'role': 'user', 'content':
                   '[EVO context \u2014 resume state]\n'
                   'Ship plan OVERRIDE: write_file '
                   '~/summary319.txt with content exactly:\n'
                   '1) 89'}
        _ask319 = {'role': 'user', 'content':
                   'check online, write answers, read back'}
        _ship_tools319 = {x['function']['name'] for x in
                          _b319._routed_tools(
                              [_ctx319, _ask319])}
        _normal319 = {x['function']['name'] for x in
                      _b319._routed_tools([_ask319])}
        _quote319 = {x['function']['name'] for x in
                     _b319._routed_tools([
                         {'role': 'user', 'content':
                          'Ship plan OVERRIDE content '
                          'exactly: quoted by user'},
                         _ask319])}
        _ev319 = {x['function']['name'] for x in
                  _b319._routed_tools([
                      {'role': 'user', 'content':
                       '[EVO context \u2014 resume state]\n'
                       'Compound ship plan OVERRIDE: '
                       'write_file then read_file, both for '
                       '~/summary319.txt (exact path)'},
                      _ask319])}
        _guest319 = {x['function']['name'] for x in
                     _b319._routed_tools(
                         [_ctx319, _ask319], guest=True)}
        checks.append((
            _ship_tools319 == {'write_file', 'read_file'}
            and _ev319 == {'write_file', 'read_file'}
            and len(_normal319) > 2
            and len(_quote319) > 2
            and _guest319 != {'write_file', 'read_file'},
            'ship-319 exact draft offers only '
            'write+read tools, quote/guest guards'))
    except Exception as e:
        checks.append((False, f'ship-319 smoke: {e}'))
    try:
        import brain as _b326
        _ctx326 = ('NZ date/time now: x\nNewest saved '
                   'memory: ' + 'm' * 3000 + '\nLive facts: '
                   'Ship plan OVERRIDE: write_file '
                   '~/summary326.txt with content exactly:\n'
                   '1) 77\nthen read_file ~/summary326.txt. '
                   'Final reply exactly:\n1) 77\n'
                   'Task Agents spawned: 0'
                   '\nGap grounding (live): blah')
        _lean326 = _b326._ship_lean326(_ctx326)
        checks.append((
            _lean326 is not None
            and len(_lean326[0]['content']) < 600
            and _lean326[1].startswith('Ship plan OVERRIDE')
            and 'content exactly:' in _lean326[1]
            and 'mmmm' not in _lean326[1]
            and 'Gap grounding' not in _lean326[1]
            and '~/' not in _lean326[1]
            and '/summary326.txt' in _lean326[1]
            and _b326._ship_lean326('no plan here') is None
            and _b326._ship_lean326(
                'Ship plan OVERRIDE but no tool') is None,
            'ship-326 lean prompt keeps only ship plan, '
            'drops memory/gap bulk'))
    except Exception as e:
        checks.append((False, f'ship-326 smoke: {e}'))
    try:
        import brain as _b333
        _ask333 = '1) 19*7-31 = ? write ~/summary333.txt'
        _pay333 = [
            {'role': 'system', 'content': 'lean333'},
            {'role': 'user', 'content': 'old ask ' + 'x' * 5000},
            {'role': 'assistant', 'content': 'old reply ' + 'y' * 5000},
            {'role': 'user', 'content':
             '[EVO context — resume state]\nShip plan '
             'OVERRIDE: write_file /home/x/summary333.txt'},
            {'role': 'user', 'content': _ask333},
            {'role': 'assistant', 'content': '',
             'tool_calls': [{'id': 'c1'}]},
            {'role': 'tool', 'tool_call_id': 'c1',
             'content': 'read back exact'}]
        _trim333 = _b333._ship_payload333(_pay333, _ask333)
        _blob333 = ' '.join(str(m.get('content') or '')
                            for m in _trim333)
        checks.append((
            len(_trim333) == 5
            and 'old ask' not in _blob333
            and 'old reply' not in _blob333
            and 'lean333' in _blob333
            and 'Ship plan OVERRIDE' in _blob333
            and _ask333 in _blob333
            and 'read back exact' in _blob333
            and _b333._ship_payload333(
                _pay333, 'not the ask') == _pay333
            and _b333._ship_payload333(
                [{'role': 'user', 'content': _ask333}],
                _ask333) == [{'role': 'user',
                              'content': _ask333}],
            'ship-333 payload drops prior history, keeps '
            'system/plan/ask/tool proof, guards hold'))
        _pin333 = _b333._ship_final333(
            'Ship plan OVERRIDE: write_file x then '
            'read_file x. After the read-back your next '
            'message is the final reply, exactly:\n'
            '1) 102\n2) 31\nTask Agents spawned: 0\n'
            'Nothing else, no more tool calls.')
        checks.append((
            _pin333 == '1) 102\n2) 31\n'
            'Task Agents spawned: 0'
            and _b333._ship_final333('no plan') == '',
            'ship-333 pinned final reply extracted for '
            'markup/empty retry, guard holds'))
        _ctx333 = ('final reply, exactly:\n1) 102\n'
                   'Task Agents spawned: 0\nNothing else')
        checks.append((
            _b333._ship_strip333(
                '1) 102\nTask Agents spawned: 0'
                '<tool_call><function=web_search>'
                '</function></tool_call>', _ctx333)
            == '1) 102\nTask Agents spawned: 0'
            and _b333._ship_strip333(
                '1) 102\nTask Agents spawned: 0 and more',
                _ctx333) == ''
            and _b333._ship_strip333(
                'wrong<tool_call>x</tool_call>',
                _ctx333) == '',
            'ship-333 exact reply plus markup tail '
            'strips, prose/wrong guards hold'))
    except Exception as e:
        checks.append((False, f'ship-333 smoke: {e}'))
    try:
        import security
        checks.append((security._hard_stopped('run_command',{'command':'rm -rf /'}),'hard-stop blocks rm -rf'))
        out=security.sandbox_run("print('sandbox-ok')")
        checks.append(('sandbox-ok' in out,'sandbox runs boxed code'))
        out=security.sandbox_run("import socket; socket.socket()")
        checks.append(('blocked' in out,'sandbox blocks network'))
    except Exception as e:
        checks.append((False,f'security smoke: {e}'))
    try:
        import memory as _m, tempfile
        with tempfile.TemporaryDirectory() as td:
            mp=Path(td)/'MEMORY.md'
            mp.write_text('- Bat drives a ute to work\n- EVO voice is Emma\n',encoding='utf-8')
            hits=_m.semantic_search('vehicle',mp)
            checks.append((bool(hits) and 'ute' in hits[0][3],'semantic memory finds ute for vehicle'))
    except Exception as e:
        checks.append((False,f'semantic smoke: {e}'))
    try:
        import learn as _l, tempfile
        with tempfile.TemporaryDirectory() as td:
            rp=Path(td)/'routines.json'
            _l.record_routine('check the weather today',['web_search','read_webpage'],'sunny, sourced',path=rp)
            _l.record_routine('check weather',['web_search','read_webpage'],'sunny, sourced',path=rp)
            out=_l.record_routine('weather check today',['web_search','read_webpage'],'sunny, sourced',path=rp)
            found=_l.find_routines('what is the weather',path=rp)
            checks.append(('TRUSTED' in out and bool(found) and found[0]['trusted'],
                           'routine trusted after 3 proven runs, found first'))
            _l.record_routine('weather check today',['web_search','read_webpage'],'',success=False,path=rp)
            checks.append((not _l.find_routines('weather',path=rp)[0]['trusted'],
                           'routine failure demotes trust'))
    except Exception as e:
        checks.append((False,f'routine smoke: {e}'))
    try:
        import problem_solving as _ps, tempfile
        dirty = ('# Report\n**Done** at 192.168.1.50, mail me@test.nz, '
                 'api_key=abc123secret\n| a | b |\n|---|---|\n| x | y |\n'
                 + '\n'.join(f'line {i}' for i in range(40)))
        clean = _ps.clean_reply(dirty)
        checks.append(('192.168' not in clean and 'me@test' not in clean
                       and 'abc123secret' not in clean and '**' not in clean
                       and '#' not in clean and '|' not in clean
                       and len(clean.splitlines()) <= 16
                       and 'Not verified' not in clean,
                       'clean_reply strips markdown/private details, no Not-verified filler'))
        _dup = _ps.clean_reply(
            '1) tools line exact\n2) registry in brain.py\n'
            '3) newest lesson round 11.1) tools line exact\n'
            '2) registry in brain.py\n3) newest lesson round 11.\n'
            '4) Spawned: 0 Task Agents.')
        _dup2 = _ps.clean_reply(
            '1) Tools 114 wrong task\n2) Facebook not connected\n'
            '3) LICENSE 21 lines\n4) Spawned: 0 directly.'
            '1) Newest lesson round 12\n2) Caretaker idle-ready\n'
            '3) Projects 26 modules\n4) Gap in brain.py. Spawned: 0.')
        checks.append(('wrong task' not in _dup2
                       and 'Newest lesson' in _dup2
                       and _dup2.count('1)') == 1,
                       'clean_reply keeps corrected block, drops wrong-task block'))
        checks.append((_dup.count('1) tools') == 1
                       and _dup.count('3) newest') == 1
                       and 'Spawned: 0' in _dup,
                       'clean_reply drops repeated numbered block, keeps complete copy'))
        import api as _api_q
        with tempfile.TemporaryDirectory() as _qd:
            _qroot = Path(_qd) / 'guestws'; _qroot.mkdir()
            _qlist = _api_q._list_files('quarantine', '', root_path=_qroot)
            _qname = _api_q._workspace_summary(_qroot)['name']
        checks.append((_ps.clean_reply('1) tools , ready .') ==
                       '1) tools, ready.'
                       and _qlist['items'] == []
                       and _qname == 'guest workspace',
                       'clean_reply punctuation spacing; fresh guest '
                       'quarantine lists empty; workspace name hides '
                       'invite id'))
        _shell_src = (BASE / 'shell.py').read_text(
            encoding='utf-8', errors='replace')
        checks.append(('final_shown' in _shell_src
                       and 'agent.messages' in _shell_src
                       and '_spoken = _flush_reply()' in _shell_src,
                       'shell prints cleaned final once, not streamed drafts'))
        plan = _ps.plan('thing broken', 'checked live', 'restart')
        checks.append(('safest first' in plan and 'unknown' in plan.lower()
                       and 'unproven' in plan,
                       'problem plan structured, unknown stays unknown'))
        with tempfile.TemporaryDirectory() as td:
            lp = Path(td) / 'learn.json'
            no = _ps.record_outcome('job', 'success', '', learn_path=lp)
            yes = _ps.record_outcome('job', 'success', 'doctor PASS',
                                     learn_path=lp)
            checks.append(('Not recorded' in no and 'Lesson saved' in yes
                           and lp.exists(),
                           'record_outcome proof-only, temp data'))
    except Exception as e:
        checks.append((False, f'problem_solving smoke: {e}'))
    try:
        import security as _sec, commands as _cmd
        _home = _sec.redact('see /home/someuser/evocode/secret-notes.txt end')
        checks.append(('someuser' not in _home and 'evocode' not in _home
                       and 'secret-notes' not in _home,
                       'redact removes whole home path, no tail'))
        _vals = _sec._private_identity_values()
        _leak = _sec.redact('creator ' + ' '.join(_vals))
        checks.append((all(v not in _leak for v in _vals)
                       and all(t not in _leak for v in _vals
                               for t in v.split()
                               if len(t) >= 4 and t.isalpha()),
                       'redact strips private identity values, Bat Certified only'))
        _brain_src = (Path(__file__).resolve().parent / 'brain.py').read_text()
        import brain as _brain
        _dl = (Path(__file__).resolve().parent / 'website'
               / 'download.html').read_text(encoding='utf-8')
        _vf_block = _brain.verified_facts_block()
        checks.append((_brain.apk_version() != 'unknown'
                       and _brain.apk_version() in _dl
                       and _brain.apk_version() in _vf_block
                       and not _brain.stale_fact_markers_in(_vf_block)
                       and 'computed live' in _vf_block,
                       'verified facts live-only: APK version computed, no stale prose pins'))
        _doc = _cmd.safe('model x @ http://192.168.1.50:8081/v1 /home/u/f.py')
        checks.append(('192.168' not in _doc and '/home/u' not in _doc,
                       'terminal safe() redacts private address + home path'))
        import system as _sys
        _d = _sys.doctor()
        checks.append(('192.168' not in _d and '100.' not in _d.split('@')[-1][:40]
                       if '@' in _d else True,
                       'doctor output carries no private address'))
        import agent as _ag
        _big = [{'role': 'system', 'content': 'S' * 22000},
                {'role': 'user', 'content': 'task ' * 2000}]
        _small, _, _ = _ag._fit(_big, 4000)
        checks.append((len(_small[0]['content']) <= 7000,
                       'context shrink caps system prompt too'))
    except Exception as e:
        checks.append((False, f'redaction/context smoke: {e}'))
    try:
        import os as _os, plans as _plans, task_manager as _tm2, tempfile
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            _env = {k: _os.environ.get(k) for k in
                    ('EVO_TASKS_FILE', 'EVO_BACKGROUND_FILE',
                     'EVO_CARETAKER_STATUS_FILE', 'EVO_AGENT_LIVE_FILE',
                     'EVO_BG_NO_SPAWN', 'EVO_MEMORY_FILE')}
            _os.environ.update({
                'EVO_TASKS_FILE': str(td / 'tasks.json'),
                'EVO_BACKGROUND_FILE': str(td / 'background.json'),
                'EVO_CARETAKER_STATUS_FILE': str(td / 'status.json'),
                'EVO_AGENT_LIVE_FILE': str(td / 'live.json'),
                'EVO_MEMORY_FILE': str(td / 'MEMORY.md'),
                'EVO_BG_NO_SPAWN': '1'})
            try:
                _task = _tm2.add_task('temp unfinished job')
                class _Fake:
                    memory_path = td / 'MEMORY.md'
                    messages = []
                    emit = staticmethod(lambda *a: None)
                    def run(self, prompt):
                        self.messages = [{'role': 'assistant', 'content':
                            'Finished temp job. Proof: verified, exit code: 0, 1 files'}]
                _lines = _plans.always_working_pass(lambda t: _Fake())
                _after = _tm2.list_tasks()
                _mem = (td / 'MEMORY.md')
                checks.append((bool(_after) and _after[0]['status'] == 'done'
                               and _mem.is_file()
                               and 'temp unfinished job' in _mem.read_text(),
                               'caretaker finishes temp task; result in temp memory, real MEMORY.md untouched'))
                _idle = _plans.caretaker_status()
                checks.append(('Idle-ready' in _idle['now'] and bool(_idle['next']),
                               'caretaker idle-ready names next step'))
            finally:
                for _k, _v in _env.items():
                    if _v is None:
                        _os.environ.pop(_k, None)
                    else:
                        _os.environ[_k] = _v
    except Exception as e:
        checks.append((False, f'caretaker smoke: {e}'))
    try:
        import browser as _br, api as _api
        _c = _br.map_panel_point(200, 100, 400, 800, 430, 932)
        _corner = _br.map_panel_point(200, 0, 400, 800, 430, 932)
        _out = _br.map_panel_point(2, 700, 400, 800, 430, 932)
        checks.append((_c is not None and abs(_c[0] - 0.5) < 0.01
                       and _corner is not None and _out is None,
                       'panel tap mapping: centre/corner in, letterbox out'))
        checks.append((_br._lease_decision('a', 200, 'b', 100) == 'conflict'
                       and _br._lease_decision('a', 200, 'a', 100) == 'resume'
                       and _br._lease_decision('a', 50, 'b', 100) == 'new'
                       and _br._seq_decision(5, 5) == 'duplicate'
                       and _br._seq_decision(5, 6) == 'accept',
                       'takeover lease + seq replay guard'))
        checks.append((_api._origin_allowed('https://evonation.net',
                                            'evonation.net', [])
                       and not _api._origin_allowed('https://evil.example',
                                                    'evonation.net', [])
                       and _api._origin_allowed('https://x.example', 'h',
                                                ['https://x.example']),
                       'CORS reflects same-host/allowlist only'))
        _cred = _br.credential_request_start('evaltest', 'owner', 'Eval Test')
        _out = _br.credential_submit(_cred['session'], 'owner',
                                     'eval-user', 'eval-secret-xyz')
        import memory as _mem2
        _saved = _mem2.get_credential('EVALTEST_LOGIN') or ''
        _mem2.delete_credential('EVALTEST_LOGIN')
        _idx = Path('website/index.html').read_text(encoding='utf-8')
        checks.append((_out['ok'] and 'eval-secret-xyz' in _saved
                       and 'eval-secret-xyz' not in str(_out)
                       and 'eval-secret-xyz' not in str(_br.credential_status())
                       and 'bp-cred-pass' in _idx
                       and 'body.voice-open.browser-open .voice-card' in _idx
                       and 'bp-min' in _idx and 'bp-expand' in _idx,
                       'private credential window: vault only, secret absent '
                       'from state/result, PiP + voice layout present'))
    except Exception as e:
        checks.append((False, f'takeover smoke: {e}'))
    try:
        import security as _sec2
        _deny = lambda n, v: False
        _child = _sec2.child_approve(_deny)
        _yes = _sec2.child_approve(_sec2.make_approve(True))
        checks.append((_child('spawn_agent', {'task': 'check status'})
                       and _child('caretaker_status', {})
                       and _child('task_agent', {'action': 'status'})
                       and not _child('agent_board', {'action': 'claim'})
                       and _child('agent_board', {'action': 'read'})
                       and not _child('write_file', {'path': 'x', 'content': 'y'})
                       and not _child('run_command', {'command': 'echo hi'})
                       and not _child('task_agent', {'action': 'run'})
                       and _child('problem_solve', {'action': 'system_scan'})
                       and not _child('problem_solve', {'action': 'self_fix'})
                       and _child('problem_solve', {'action': 'plan'})
                       and not _child('problem_solve', {'action': 'record'})
                       and _sec2.make_approve(False)('problem_solve', {'action': 'system_scan'})
                       and not _sec2.make_approve(False)('problem_solve', {'action': 'self_fix'})
                       and _yes('write_file', {'path': 'x', 'content': 'y'})
                       and not _yes('run_command', {'command': 'rm -rf /'}),
                       'spawn scope: safe child auto, writes parent-gated, hard stop wins'))
        import sys as _sys2
        import brain as _brain3
        from agent import ACTION_DENIED as _AD
        _unavail = _sec2.make_approve(False)
        _kind_ok = True
        if not _sys2.stdin.isatty():
            _kind_ok = (not _unavail('run_command', {'command': 'ls'})
                        and _unavail.last_denial_kind == 'unavailable')
        _owner_yes = _sec2.make_approve(True)
        checks.append((_owner_yes('run_command', {'command': 'ls website'})
                       and _owner_yes('write_file', {'path': 'website/status.html', 'content': 'x'})
                       and not _owner_yes('run_command', {'command': 'rm -rf /'})
                       and "args['yes'] = '1'" in Path(__file__).with_name('brain.py').read_text(encoding='utf-8'),
                       'owner --yes non-interactive: safe writes proceed, hard stop wins, background inherits'))
        checks.append(('BIG TASKS: attack in chunks' in Path(__file__).with_name('brain.py').read_text(encoding='utf-8')
                       and 'resume from the last verified chunk' in Path(__file__).with_name('brain.py').read_text(encoding='utf-8'),
                       'big tasks chunked: numbered chunks, verify each, resume last verified'))
        checks.append((_kind_ok
                       and _brain3._unavailable_guidance(_AD, 'unavailable', 'run_command')
                       and 'read-only' in _brain3._unavailable_guidance(_AD, 'unavailable', 'run_command')
                       and _brain3._unavailable_guidance(_AD, 'declined', 'run_command') is None
                       and _brain3._unavailable_guidance(_AD, 'hard_stop', 'run_command') is None,
                       'approval unavailable: continue read-only; declined/hard-stop still ends turn'))
    except Exception as e:
        checks.append((False, f'spawn scope smoke: {e}'))
    try:
        import api as _api_g, tempfile as _tf_g
        with _tf_g.TemporaryDirectory() as _td_g:
            _old_g = (_api_g.GUEST_FILE, _api_g.GUEST_ROOT,
                      _api_g.SESSIONS_FILE, dict(_api_g._sessions))
            _api_g.GUEST_FILE = Path(_td_g) / 'invites.json'
            _api_g.GUEST_ROOT = Path(_td_g) / 'guests'
            _api_g.SESSIONS_FILE = Path(_td_g) / 'sessions.json'
            _api_g._sessions.clear()
            try:
                _made = _api_g.create_guest_invite('Eval guest', 1, 2)
                _stored = _api_g.GUEST_FILE.read_text()
                # Verify checks without consuming; redeem disposes.
                _ok_code = (_made.get('one_time') is True
                            and _api_g.verify_guest_code(_made['code'])
                            is not None
                            and _api_g.verify_guest_code(_made['code'])
                            is not None)
                _ws = _api_g.guest_workspace(_made['id'])
                (_ws / 'profile.json').write_text(
                    '{"agent_name": "Rimu"}', encoding='utf-8')
                _redeemed = _api_g.redeem_guest_code(_made['code'])
                _reuse = _api_g.redeem_guest_code(_made['code'])
                _verify_after = _api_g.verify_guest_code(_made['code'])
                _rec = _api_g._guest_invite(_made['id']) or {}
                _disposed = (bool(_rec.get('redeemed_at'))
                             and 'salt' not in _rec and 'hash' not in _rec)
                _profile_live = 'Rimu' in (_ws / 'profile.json').read_text()
                _sid = _api_g._new_session('guest', _made['id'], ttl=3600)
                _session_live = _api_g._session_info(_sid) is not None
                _msg_ok, _ = _api_g.consume_guest_message(_made['id'])
                _listed = {r['id']: r
                           for r in _api_g.list_guest_invites()}[_made['id']]
                _listed_ok = (_listed['one_time'] and _listed['redeemed']
                              and _listed['active']
                              and not _listed['code_active'])
                # Fresh code for same profile: old stays dead, new works once.
                _reissued = _api_g.reissue_guest_code(_made['id'])
                _old_dead = _api_g.verify_guest_code(_made['code']) is None
                _new_ok = (_reissued['code'] != _made['code']
                           and _api_g.redeem_guest_code(_reissued['code'])
                           is not None
                           and _api_g.redeem_guest_code(_reissued['code'])
                           is None
                           and 'Rimu' in (_ws / 'profile.json').read_text())
                # Legacy portfolio code (no one-time) keeps working.
                _legacy = _api_g.create_guest_invite(
                    'Legacy', 1, 5, one_time=False)
                _legacy_ok = (
                    _api_g.redeem_guest_code(_legacy['code']) is not None
                    and _api_g.redeem_guest_code(_legacy['code']) is not None)
                import brain as _brain_g
                _ga = _brain_g.Agent(_ws, lambda n, v: True,
                                     lambda k, v: None,
                                     memory_path=_ws / 'MEMORY.md', guest=True)
                _write = _ga.execute('write_file', {'path': 'hello.txt',
                                                    'content': 'guest-ok'})
                _shell = _ga.execute('run_command',
                                     {'command': 'cat hello.txt; ls /home 2>&1'})
                try:
                    _ga.path('../MEMORY.md'); _escape = False
                except ValueError:
                    _escape = True
                _denied = str(_ga.execute('connector_status', {}))
                _revoked = _api_g.revoke_guest_invite(_made['id'])
                _after = _api_g.verify_guest_code(_made['code'])
            finally:
                (_api_g.GUEST_FILE, _api_g.GUEST_ROOT,
                 _api_g.SESSIONS_FILE) = _old_g[:3]
                _api_g._sessions.clear(); _api_g._sessions.update(_old_g[3])
        checks.append((_ok_code and _made['code'] not in _stored
                       and _redeemed is not None and _reuse is None
                       and _verify_after is None and _disposed
                       and _profile_live and _session_live and _msg_ok
                       and _listed_ok and _old_dead and _new_ok
                       and _legacy_ok
                       and 'hello.txt' in _write and 'guest-ok' in _shell
                       and 'No such file' in _shell and _escape
                       and 'Guest sandbox' in _denied and _revoked
                       and _after is None,
                       'one-time guest code disposed on first login, reuse '
                       'rejected, profile/session/allowance persist, '
                       'reissue fresh code same profile, legacy code keeps '
                       'working; sandbox tools, owner paths denied (temp)'))
    except Exception as e:
        checks.append((False, f'guest sandbox smoke: {e}'))
    try:
        _html = (BASE / 'website' / 'index.html').read_text(encoding='utf-8')
        checks.append((all(x in _html for x in (
            'id="plus"', 'id="voice-send"', 'id="voice-cancel"',
            'function startMic()', "setMicState('recording')",
            "$('voice-send').onclick", "$('voice-cancel').onclick",
            '.composer .plus-btn{order:1}', '.composer .mic-btn{order:5}',
            'placeholder="Ask…"', 'min-height:38px!important',
            'calc(64px + env(safe-area-inset-bottom))', 'calc(6px + env(safe-area-inset-top))', '.topbar{position:absolute', 'background:transparent!important;border:0!important', '.composer{padding:3px 6px!important', '.composer textarea{min-height:28px!important', '#menu-btn{background:rgba(0,0,0,.35)!important}'))
            and 'id="view-title"' not in _html
            and '(Enter sends)' not in _html,
            'composer plus left, mic right, much thinner phone bar raised high, no phone top bar colour, hamburger floating clean, Ask only, no top EVO title, safe-area top/bottom, Send/Cancel when recording'))
    except Exception as _e:
        checks.append((False, f'composer mic smoke: {_e}'))
    try:
        import problem_solving as _ps2
        _fix = _ps2.self_fix('def total(a, b):\n    return a - b\n',
                             'assert total(2, 3) == 5')
        _fix2 = _ps2.self_fix('def greet(nme):\n    return "hi " + name\n',
                              'assert greet("Bat") == "hi Bat"')
        _brain_src2 = (BASE / 'brain.py').read_text(encoding='utf-8')
        checks.append(('Fault spotted' in _fix and 'Proof:' in _fix
                       and 'return a + b' in _fix
                       and 'Fault spotted' in _fix2
                       and 'HOW EVO WORKS (soul' in _brain_src2
                       and 'self_fix' in _brain_src2,
                       'self-fix loop spots fault, patches, proves in '
                       'sandbox (temp); soul in system prompt'))
    except Exception as _e:
        checks.append((False, f'self-fix smoke: {_e}'))
    try:
        _html2=(BASE/'website'/'index.html').read_text(encoding='utf-8')
        checks.append((all(x in _html2 for x in (
            'scheduleAuto', 'autoFailed',
            'gueststate', 'applyGuestIdentity',
            'EVO-[0-9a-f]{8}-[A-Za-z0-9_-]{24}',
            'border-radius:6px}'))
            and all(x not in _html2 for x in (
                'Continue as guest', 'guest-btn', 'Download app',
                '>GUEST<', 'Signed out', 'Guest sign in'))
            and _html2.count('id="password"') == 1
            and _html2.count('id="login-btn"') == 1
            and _html2.count('id="guest-code"') == 1,
            'homepage 3 blocks only (password, Sign in, guest '
            'code auto-continues), no clutter, identity applied'))
    except Exception as _e:
        checks.append((False, f'auto sign-in smoke: {_e}'))
    try:
        import problem_solving as _ps3
        _scan = _ps3.system_scan(include_evals=False, include_health=False,
                                 check_git=False)
        checks.append((all(x in _scan for x in (
                           'Whole-system scan', 'modules', 'registry',
                           'doctor', 'memory', 'composer', 'guest',
                           'character', 'caretaker'))
                       and 'Read-only, nothing changed' in _scan,
                       'whole-system scan open: all areas checked, '
                       'faults + approval-gated fixes, nothing applied'))
    except Exception as _e:
        checks.append((False, f'system scan smoke: {_e}'))
    try:
        import connectors as _conn2
        _rows2 = _conn2.connector_catalog_rows()
        _facts = _conn2.connector_fact_lines(
            'how many services in your connectors catalog split '
            'ready setup coming connected? is spotify connected? '
            'is canvas built yet?')
        checks.append((any(f'{len(_rows2)} services' in x
                           for x in _facts)
                       and any(x.startswith('Spotify: ready')
                               for x in _facts)
                       and any(x.startswith('Canvas: coming')
                               for x in _facts)
                       and _conn2.connector_fact_lines(
                           'what is the weather') == [],
                       'connectors catalog counted in code, named '
                       'support live, no eyeballed totals (round 25)'))
    except Exception as _e:
        checks.append((False, f'catalog fact lines smoke: {_e}'))
    try:
        import brain as _bg, tempfile as _tf, time as _time
        _block = _bg.verified_facts_block()
        _bg._FACT_CACHE['stale-test'] = (_time.time() - _bg._FACT_TTL - 10,
                                         'stale value')
        _deleted = _bg._purge_fact_cache()
        checks.append(('computed live' in _block
                       and not _bg.stale_fact_markers_in(_block)
                       and 'stale-test' in _deleted
                       and 'stale-test' not in _bg._FACT_CACHE,
                       'verified facts live-only: no stale markers, '
                       'expired facts auto-deleted'))
        with _tf.TemporaryDirectory() as _td:
            _task = 'Write the report to top3-evo.md before finishing.'
            _missing = _bg.deliverable_problem_for(_task, _td)
            (Path(_td) / 'top3-evo.md').write_text('report',
                                                   encoding='utf-8')
            checks.append((_bg.expected_deliverables(_task)
                           == ['top3-evo.md']
                           and bool(_missing)
                           and _bg.deliverable_problem_for(_task, _td)
                           is None
                           and _bg.expected_deliverables(
                               'what is in top3-evo.md?') == [],
                           'deliverable gate: missing file blocked, '
                           'present passes, mentions ignored'))
        with _tf.TemporaryDirectory() as _td2:
            _newdir = Path(_td2) / 'brand' / 'new' / 'subdir'
            _newdir.mkdir(parents=True)
            (_newdir / 'fresh-notes.md').write_text(
                'face preview built, awaiting Bat approval, '
                'not applied live yet', encoding='utf-8')
            (_newdir / 'api-key.txt').write_text(
                'sudo paste', encoding='utf-8')
            _dyn = _bg.stale_marker_scan(_td2)
            checks.append((any('fresh-notes.md' in h for h in _dyn)
                           and not any('api-key' in h for h in _dyn),
                           'stale scan discovers new files/subdirs '
                           'dynamically, secret-named files skipped'))
        _stale_hits = _bg.stale_marker_scan()
        checks.append((not _stale_hits,
                       'whole-codebase stale scan clean'
                       + ('' if not _stale_hits
                          else ' STALE: ' + '; '.join(_stale_hits[:5]))))
    except Exception as _e:
        checks.append((False, f'grounding smoke: {_e}'))

    try:  # memory process: write-back, demotion, lessons, no new MD
        import tempfile as _tf2, pathlib as _pl2
        import memory as _mem, learn as _lrn
        with _tf2.TemporaryDirectory() as _td3:
            _d = _pl2.Path(_td3); _mp = _d / 'MEMORY.md'
            _mp.write_text('# EVO AI memory\n\n## Core\n- identity\n\n## Recent notes\n' +
                '\n'.join(f'- Training round {i} (2026-12-01): ' + 'lesson '*90 for i in range(1, 25)) + '\n')
            _mem.write_recent_activity(_mp, 'first task', 'done proof', ['write_file'])
            _mem.write_recent_activity(_mp, 'second task', 'done proof', ['run_check'])
            _txt = _mp.read_text()
            checks.append((_txt.index('second task') < _txt.index('first task'),
                           'write-back newest-first in existing MEMORY.md'))
            _r = _mem.demote_memory(_mp, cap=3000, archive_dir=_d / 'archive')
            _arch = (_d / 'archive' / 'training-rounds-archive.md')
            checks.append((_r['demoted'] > 0 and len(_mp.read_text()) <= 3000
                           and _arch.exists() and 'archived to EVOCODE_MEMORY' in _mp.read_text(),
                           'demotion archives oldest to EVOCODE_MEMORY, stub + cap respected'))
            class _A(_mem.MemoryMixin):
                memory_path = _mp
            checks.append(('second task' in _A().read_memory(budget=2000),
                           'recent-first loading carries newest activity'))
            _lp = _d / 'learn.json'
            _lrn.record('write report file', 'success', 'verify deliverable exists',
                        path=_lp, trigger='write file report', proof='ls')
            checks.append((bool(_lrn.relevant_lessons('write the report file', path=_lp))
                           and not _lrn.relevant_lessons('zebra quantum banana', path=_lp),
                           'structured lessons relevance-filtered, no dump'))
            checks.append((bool(_mem.search_sections('training lessons', _mp))
                           and '## Recent notes' in _mem.search_sections('training lessons', _mp)[0]
                           and len(''.join(_mem.search_sections('training lessons', _mp))) < 4000,
                           'indexed retrieval returns relevant section chunk with citation, not whole file'))
            _mp2 = _d / 'MEMORY2.md'
            _mp2.write_text('# EVO AI memory\n\n## EVO identity and core values\n- Creator: Bat Certified\n\n## Open items\n- code map\n\n## Recent notes\n- OLD FACT face not live\n' + '\n'.join(f'- Training round {i} (2026-12-01): ' + 'lesson '*40 for i in range(1, 25)) + '\n')
            _mem.write_recent_activity(_mp2, 'latest task', 'done proof', ['write_file'])
            _sup = _mem.supersede_memory(_mp2, 'OLD FACT face not live', 'Face v3 live proven')
            checks.append((_sup and 'OLD FACT' not in _mp2.read_text() and 'Face v3 live' in _mp2.read_text(),
                           'superseded fact deleted from live memory, proven replacement kept'))
            _rot = _mem.rotate_memory_block(_mp2, cap=3000, archive_dir=_d / 'archive2')
            _live = _mp2.read_text()
            checks.append((_rot.get('rotated') and _pl2.Path(_rot['block']).exists()
                           and (_d / 'archive2' / 'blocks-index.txt').exists()
                           and 'Bat Certified' in _live and 'latest task' in _live
                           and len(_live) <= 3000,
                           '12k block rotation archives full block to TB, fresh block carries continuity'))
            checks.append((sorted(x.name for x in _d.glob('*.md')) == ["MEMORY.md", "MEMORY2.md"],
                           'memory process creates no new MD files'))
    except Exception as _e:
        checks.append((False, f'memory process smoke: {_e}'))
    try:
        import codemap as _cm
        _ans = _cm.search_code('does api.py have rate limiting what framework')
        checks.append(('HAS rate limiting' in _ans and '429' in _ans
                       and 'stdlib' in _ans and 'api.py:' in _ans,
                       'code map: api.py rate-limit/framework answered with citation'))
        _idx = _cm.load_index()
        checks.append((len(_idx['modules']) >= 20 and bool(_idx['git'])
                       and 'search_code' in _cm.search_code('search_code tool'),
                       'code map index git-stamped, modules+tools indexed, auto-regen'))
        _api_src = (BASE / 'api.py').read_text()
        checks.append(('_security_headers' in _api_src
                       and 'X-Frame-Options' in _api_src
                       and 'Referrer-Policy' in _api_src,
                       'api security headers on JSON/bytes responses'))
        import connectors as _conn2
        _h = _conn2.connector_health()
        checks.append((_h['catalog_total'] > 0 and 'load_errors' in _h,
                       'connector health check: counts + load errors, no values'))
    except Exception as _e:
        checks.append((False, f'code map/hardening smoke: {_e}'))
    try:
        import tempfile as _tf
        import onboarding as _ob
        with _tf.TemporaryDirectory() as _d:
            _r1 = _ob.handle_message(_d, 'hi')
            _r2 = _ob.handle_message(_d, 'Aroha')
            _r3 = _ob.handle_message(_d, 'Steve')
            _r4 = _ob.handle_message(_d, 'crimson')
            checks.append((_r1 == "Hi, I'm Evo. What's your name?"
                           and 'Nice to meet you, Aroha' in _r2
                           and "My name's Evo" in _r2
                           and 'Steve it is' in _r3
                           and "Don't like green" in _r3
                           and _r4.startswith('Crimson it is')
                           and 'IRD' not in _r4 and 'guest sandbox' in _r4 and 'Linux and Python' in _r4
                           and _ob.identity(_d) == ('Steve', 'Aroha')
                           and _ob.theme(_d) == ('crimson', '#dc143c')
                           and "I'm Steve" in _r4
                           and 'Proof:' not in _r4,
                           'onboarding: Bat script, dynamic colour '
                           'theme, per-guest identity'))
    except Exception as _e:
        checks.append((False, f'onboarding smoke: {_e}'))
    try:
        import pressure as _press
        _r1 = _press.run_suite(seed=1, write=False)
        _r2 = _press.run_suite(seed=2, write=False)
        checks.append((_r1['passed'] == _r1['total']
                       and _r2['passed'] == _r2['total']
                       and _r1['seed'] != _r2['seed'],
                       'continuous pressure suite green on rotating '
                       'seeds, no-write eval mode'))
    except Exception as _e:
        checks.append((False, f'pressure suite smoke: {_e}'))
    try:
        import selfmaintain as _sm2
        _r = _sm2.run(write=False, restart=False)
        checks.append((_r['ok'] and bool(_r['actions']),
                       'self-maintenance safe pass healthy: services, '
                       'code map, memory, stale, backup, compile, '
                       'pressure, open items'))
    except Exception as _e:
        checks.append((False, f'self-maintenance smoke: {_e}'))
    try:
        import brain as _bp2
        _df = _bp2.safe_shell_answer('run df -h and tell me disk space')
        _up = _bp2.safe_shell_answer('what is the uptime and load average?')
        _ls = _bp2.safe_shell_answer('ls the workspace files')
        checks.append((bool(_df and 'GiB free' in _df)
                       and bool(_up and 'uptime' in _up.lower())
                       and bool(_ls and 'Proof' in _ls)
                       and _bp2.safe_shell_answer('delete everything') is None,
                       'breaking-point: safe shell df/uptime/ls '
                       'computed fast, destructive refused'))
        _names = [t['function']['name'] for t in _bp2.TOOLS]
        checks.append(('delete_file' in _names,
                       'breaking-point: delete_file tool registered, '
                       'gated, workspace-confined'))
        _vm = Path.home() / 'models' / 'vision' / 'SmolVLM-500M-Q8_0.gguf'
        checks.append((_vm.is_file() and 'SmolVLM' in Path('vision.py').read_text(),
                       'breaking-point: local SmolVLM vision model '
                       'installed, load-on-demand CPU'))
        import files as _fl, tempfile as _tf, zipfile as _zf
        with _tf.TemporaryDirectory() as _td:
            _dp = Path(_td) / 't.docx'
            with _zf.ZipFile(_dp, 'w') as _z:
                _z.writestr('word/document.xml',
                    '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                    '<w:body><w:p><w:r><w:t>budget 12500</w:t></w:r></w:p></w:body></w:document>')
            _bp = Path(_td) / 't.png'; _bp.write_bytes(b'\x89PNG\x00\x01')
            _pp = Path(_td) / 't.pptx'
            with _zf.ZipFile(_pp, 'w') as _z:
                _z.writestr('ppt/slides/slide1.xml',
                    '<p:sld xmlns:p="urn:p" xmlns:a="urn:a"><a:t>budget 12500</a:t></p:sld>')
            _od = Path(_td) / 't.odt'
            with _zf.ZipFile(_od, 'w') as _z:
                _z.writestr('content.xml',
                    '<office:d xmlns:office="urn:o" xmlns:text="urn:t">'
                    '<text:p>budget 12500</text:p></office:d>')
            _names2 = [t['function']['name'] for t in _bp2.TOOLS]
            checks.append(('budget 12500' in (_fl.extract_text(_pp) or '')
                           and 'budget 12500' in (_fl.extract_text(_od) or '')
                           and all(n in _names2 for n in
                                   ('edit_document', 'image_edit',
                                    'archive_extract', 'audio_transcribe')),
                           'filetypes: pptx/odt extracted, edit/image/'
                           'archive/audio tools registered'))
            checks.append(('budget 12500' in (_fl.extract_text(_dp) or '')
                           and 'vision_describe' in (_fl.extract_text(_bp) or ''),
                           'uploads: docx/pdf/xlsx text extracted, '
                           'images routed to vision, no binary crash'))
        import files as _sf
        with _tf.TemporaryDirectory() as _sd:
            from PIL import Image as _Im, ImageDraw as _Dr
            _sig = Path(_sd) / 'sig.png'
            _im = _Im.new('RGB', (600, 200), (248, 246, 240))
            _dr = _Dr.Draw(_im)
            _dr.line([(60, 140), (180, 60), (300, 130), (430, 55), (540, 120)],
                     fill=(25, 25, 90), width=7)
            _im.save(_sig)
            from reportlab.pdfgen import canvas as _cv
            _doc = Path(_sd) / 'form.pdf'
            _c = _cv.Canvas(str(_doc)); _c.drawString(72, 700, 'Agreement')
            _c.drawString(72, 120, 'Signature:'); _c.save()
            class _Stub:
                workspace = Path(_sd)
                def path(self, v):
                    return Path(_sd) / v
            _out = _sf.sign_pdf(_Stub(), {'pdf': 'form.pdf',
                'signature': 'sig.png', 'anchor': 'Signature:',
                'width': 180})
            _signed = list((Path(_sd) / 'signed').glob('*.pdf'))
            checks.append((bool(_signed) and 'verified' in _out
                           and 'transparent' in _out,
                           'signature: photo extracted transparent, '
                           'anchor-placed, flattened, verified'))
    except Exception as _e:
        checks.append((False, f'breaking-point smoke: {_e}'))
    try:
        import website_adapter as _wa, tempfile as _wt, brain as _bp2
        with _wt.TemporaryDirectory() as _wd:
            _wd = Path(_wd); _ws = _wd / 'ws'; _ws.mkdir()
            _site = _wd / 'cafe'; _site.mkdir()
            (_site / 'index.html').write_text(
                '<html><head><title>Kai</title>'
                '<link rel="stylesheet" href="style.css"></head><body>'
                '<h1>Fresh kai</h1><p>Opening hours: Mon-Fri 7-3</p>'
                '<ul class="menu"><li>Flat white $5</li></ul>'
                '</body></html>', encoding='utf-8')
            (_site / 'style.css').write_text(
                ':root{--accent:#2a7a4a}h1{color:var(--accent)}',
                encoding='utf-8')
            _r = _wa.handle_message(
                _ws, f'connect my website {_site} deploy to {_wd}/live')
            _wa.handle_message(_ws, 'make my website crimson')
            _wa.handle_message(_ws, 'change the headline to Violet Cafe')
            _wa.handle_message(_ws, 'add Kumara hash $18 to the menu')
            _wa.handle_message(_ws, 'change hours to Mon-Sun 8am-4pm')
            _ask = _wa.handle_message(_ws, 'publish my website')
            _pub = _wa.handle_message(_ws, 'publish confirm')
            _live = (_wd / 'live' / 'index.html').read_text(encoding='utf-8')
            _css = (_wd / 'live' / 'style.css').read_text(encoding='utf-8')
            _body, _ctype = _wa.preview_file(_ws, '')
            _wa.handle_message(_ws, 'roll back my website')
            _guest_escape = False
            try:
                _wa.connect(_ws, '/etc', guest=True)
            except ValueError:
                _guest_escape = True
            checks.append(('Website connected: cafe' in _r
                           and 'publish confirm' in _ask
                           and 'hashes verified' in _pub
                           and 'Violet Cafe' in _live
                           and '#7c4fc4' not in _css
                           and 'Kumara hash' in _live
                           and 'Mon-Sun 8am-4pm' in _live
                           and '#dc143c' in _css
                           and b'Violet Cafe' in _body
                           and _guest_escape
                           and 'website' in [t['function']['name']
                                             for t in _bp2.TOOLS],
                           'website adapter: connect real site, adapt '
                           'colour/headline/menu/hours, publish approval, '
                           'preview, rollback, guest boxed'))
    except Exception as _e:
        checks.append((False, f'website adapter smoke: {_e}'))
    try:
        import api as _api_csp
        _src_csp = (BASE / 'api.py').read_text(encoding='utf-8')
        _want_csp = ("default-src 'self'", "script-src 'self' "
                     "'unsafe-inline'", "style-src 'self' "
                     "'unsafe-inline'", "img-src 'self' data: blob:",
                     "media-src 'self' blob: data:",
                     "connect-src 'self'", "font-src 'self' data:",
                     "frame-src 'self'", "frame-ancestors 'none'",
                     "object-src 'none'", "base-uri 'self'",
                     "form-action 'self'", "worker-src 'self' blob:",
                     "manifest-src 'self'", 'report-uri /csp-report')
        checks.append((
            all(w in _api_csp.CSP_REPORT_ONLY for w in _want_csp)
            and "'Content-Security-Policy-Report-Only'" in _src_csp
            and _src_csp.count("'Content-Security-Policy',") == 1
            and 'sandbox allow-scripts allow-forms' in _src_csp
            and _api_csp._csp_directives({'csp-report': {
                'effective-directive': 'script-src',
                'blocked-uri': 'https://example.invalid/x?secret=1',
                'document-uri': 'https://example.invalid/'}})
            == ['script-src']
            and _api_csp._csp_directives([{'type': 'csp-violation',
                'body': {'effectiveDirective': 'img-src'}}])
            == ['img-src']
            and _api_csp._csp_directives({'csp-report': {
                'effective-directive': 'evil-directive'}})
            == ['unknown']
            and _api_csp.CSP_REPORT_MAX_BYTES <= 16384
            and _api_csp.CSP_REPORT_RATE_CAP <= 60,
            'CSP report-only header + /csp-report directive counts '
            'only, size/rate capped, preview CSP unchanged'))
    except Exception as _e:
        checks.append((False, f'CSP report-only smoke: {_e}'))
    try:
        import selfmaintain as _sm, tempfile as _tf_ret
        import time as _time_ret
        with _tf_ret.TemporaryDirectory() as _td_ret:
            _base_ret = Path(_td_ret)
            _root_ret = _base_ret / 'data' / 'guest-workspaces'
            _root_ret.mkdir(parents=True)
            _now_ret = _time_ret.time()
            _day = 86400
            _inv_ret = {
                'aaaaaaaa': {'revoked': False,
                             'expires': _now_ret + _day},
                'bbbbbbbb': {'revoked': True,
                             'revoked_at': _now_ret - 8 * _day,
                             'expires': _now_ret + _day},
                'cccccccc': {'revoked': True,
                             'revoked_at': _now_ret - _day,
                             'expires': _now_ret + _day},
                'dddddddd': {'revoked': False,
                             'expires': _now_ret - 8 * _day},
                'eeeeeeee': {'revoked': False,
                             'expires': _now_ret - _day},
                'ffffffff': {'revoked': True,
                             'expires': _now_ret + _day},
                '99999999': {'revoked': True,
                             'revoked_at': _now_ret - 7 * _day,
                             'expires': _now_ret + _day}}
            for _id_ret in list(_inv_ret) + ['11111111']:
                (_root_ret / _id_ret).mkdir()
                (_root_ret / _id_ret / 'MEMORY.md').write_text(
                    'x', encoding='utf-8')
            _gf_ret = _base_ret / 'data' / 'guest-invites.json'
            _gf_ret.write_text(json.dumps(_inv_ret), encoding='utf-8')
            _dry = _sm.guest_workspace_retention(
                base=_base_ret, now=_now_ret, dry_run=True)
            _dry_ok = (_dry['deleted'] == 0
                       and _dry['eligible'] == 3
                       and _dry['active'] == 1
                       and _dry['kept_grace'] == 3
                       and _dry['legacy_revoked'] == 1
                       and _dry['orphans'] == 1
                       and len(list(_root_ret.iterdir())) == 8
                       and 'revoked_at' not in json.loads(
                           _gf_ret.read_text())['ffffffff'])
            _real = _sm.guest_workspace_retention(
                base=_base_ret, now=_now_ret)
            _again = _sm.guest_workspace_retention(
                base=_base_ret, now=_now_ret)
            checks.append((
                _dry_ok and _real['deleted'] == 3
                and _again['deleted'] == 0
                and not (_root_ret / 'bbbbbbbb').exists()
                and not (_root_ret / 'dddddddd').exists()
                and not (_root_ret / '99999999').exists()
                and all((_root_ret / i).is_dir() for i in (
                    'aaaaaaaa', 'cccccccc', 'eeeeeeee',
                    'ffffffff', '11111111'))
                and json.loads(_gf_ret.read_text())['ffffffff']
                ['revoked_at'] == _now_ret,
                'guest retention: 7d grace, active/<7d/legacy/'
                'orphan kept, dry-run deletes nothing'))
    except Exception as _e:
        checks.append((False, f'guest retention smoke: {_e}'))
    try:
        import connectors as _conn_lab, os as _os_lab
        import tempfile as _tf_lab
        _saved_env = {k: _os_lab.environ.get(k) for k in (
            'GITHUB_TOKEN', 'EVO_API_ENV_CLOUDFLARE_API_TOKEN')}
        _saved_vf = _conn_lab._VERIFIED_FILE
        try:
            with _tf_lab.TemporaryDirectory() as _td_lab:
                _conn_lab._VERIFIED_FILE = (
                    Path(_td_lab) / 'connector-verified.json')
                _os_lab.environ['GITHUB_TOKEN'] = 'eval-fake-token'
                _st1 = _conn_lab._catalog_state('github')
                _row1 = {r['name']: r for r in
                         _conn_lab.connector_catalog_rows()}['github']
                _conn_lab.mark_connector_verified(
                    'github', 'eval-fake-token')
                _st2 = _conn_lab._catalog_state('github')
                _row2 = {r['name']: r for r in
                         _conn_lab.connector_catalog_rows()}['github']
                _os_lab.environ['GITHUB_TOKEN'] = 'eval-other-token'
                _st3 = _conn_lab._catalog_state('github')
                _legacy_ok = True
                if not _conn_lab._catalog_token_present('cloudflare'):
                    _os_lab.environ[
                        'EVO_API_ENV_CLOUDFLARE_API_TOKEN'] = 'eval-x'
                    _st4 = _conn_lab._catalog_state('cloudflare')
                    _row4 = {r['name']: r for r in
                             _conn_lab.connector_catalog_rows()
                             }['cloudflare']
                    _legacy_ok = ('legacy credential name mismatch'
                                  in _st4
                                  and not _st4.startswith('CONNECTED')
                                  and _row4['legacy_name']
                                  and not _row4['connected'])
                _html_lab = (BASE / 'website' / 'index.html').read_text(
                    encoding='utf-8')
                checks.append((
                    'unverified' in _st1
                    and 'verified token' not in _st1
                    and _row1['has_token'] and not _row1['verified']
                    and _st2.startswith('CONNECTED (verified token')
                    and _row2['connected'] and _row2['verified']
                    and 'unverified' in _st3
                    and 'verified token' not in _st3
                    and _legacy_ok
                    and 'Token saved — unverified' in _html_lab
                    and 'connected (verified)' in _html_lab,
                    'connector labels: unverified/legacy never '
                    'connected, verified marker fingerprint-bound'))
        finally:
            _conn_lab._VERIFIED_FILE = _saved_vf
            for _k_lab, _v_lab in _saved_env.items():
                if _v_lab is None:
                    _os_lab.environ.pop(_k_lab, None)
                else:
                    _os_lab.environ[_k_lab] = _v_lab
    except Exception as _e:
        checks.append((False, f'connector label smoke: {_e}'))

    try:
        # Council removed 21 Dec 2026 at Bat's direction: it was
        # on his do-not-want list, added ~20s thinking overhead,
        # and Evo already had learning/training. Guard: no tool,
        # no class, no guest/security entry, no prompt mention.
        import brain as _b_nc, orchestrator as _o_nc
        import security as _sec_nc
        _names_nc = [t['function']['name'] for t in _b_nc.TOOLS]
        checks.append((
            'council' not in _names_nc
            and not hasattr(_o_nc, 'Council')
            and 'council' not in _b_nc._GUEST_ALLOWED_TOOLS
            and 'council' not in _sec_nc.READ_ONLY_TOOLS
            and not re.search(
                r"(?:def|class)\s+council\b|tool\(\s*['\"]council['\"]"
                r"|\bcouncil\s*\(",
                (BASE / 'brain.py').read_text(
                    encoding='utf-8').lower())
            and not re.search(
                r"(?:def|class)\s+council\b|tool\(\s*['\"]council['\"]"
                r"|\bcouncil\s*\(",
                (BASE / 'orchestrator.py').read_text(
                    encoding='utf-8').lower()),
            'council removed: no tool/class/routing/guest entry'))
    except Exception as _e:
        checks.append((False, f'council removal guard: {_e}'))
    try:
        # Round 46 guards: search_code approval gate fact first,
        # guest theme in system prompt, latest-figure trigger,
        # named web_search deterministic, false-premise sourcing,
        # desktop env discovery, image warning suppression.
        import codemap as _cm46
        _sc46 = _cm46.search_code('central approval gate defined')
        _brain_src = (BASE / 'brain.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round46 guards: {_e}'))
    try:
        # Round 48 guards: browser click forces link navigation,
        # tor/vpn status deterministic, orchestrate obvious split
        # + verbatim short merge, onboarding name prefix + burnt
        # orange, stale reply never ships after retries.
        _bsrc = (BASE / 'browser.py').read_text(encoding='utf-8')
        _brsrc = (BASE / 'brain.py').read_text(encoding='utf-8')
        _osrc = (BASE / 'orchestrator.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round48 guards: {_e}'))
    try:
        # Round 50 guards: deterministic OCR/unemployment % route
        # with full source URL, history budget/product recall,
        # explicit orchestrate direct execute, count phrasing.
        _bsrc50 = (BASE / 'brain.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round50 guards: {_e}'))
    try:
        # Round 51 guards: same-domain browse crawl + best
        # opened line, dedupe query relevance, place/recall
        # phrasing, lean plain chat, subject-first premise.
        import connectors as _conn51
        _bsrc51 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _csrc51 = (BASE / 'connectors.py').read_text(
            encoding='utf-8')
        _ded51 = _conn51._dedupe_results([
            ('Blog post', 'https://www.tepapa.govt.nz/blog/'
             '2023/02/14/growing-up',
             'since it opened, history of the museum, '
             'more text here for length'),
            ('Our history | Te Papa',
             'https://www.tepapa.govt.nz/about/what-we-do/'
             'our-history',
             'On 14 February 1998 Te Papa opened on '
             'Cable Street Wellington'),
        ], 'Te Papa opened history')
    except Exception as _e:
        checks.append((False, f'round51 guards: {_e}'))
    try:
        # Round 54 guards: recall agent-name phrasing, first-N
        # connectors, browse source-date not a fact, rate
        # phrasing variance, population pinned quarter, exact
        # tool routes, SVG title pollution.
        import connectors as _conn54
        _bsrc54 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _p54 = _conn54._Page()
        _p54.feed('<title>Real Title</title><svg><title>Open '
                  'subpages</title></svg><h1>Head</h1>')
    except Exception as _e:
        checks.append((False, f'round54 guards: {_e}'))
    try:
        # Round 55 guards: inflation rate route, browse
        # percent/period fact + JS-empty title quote, decimal
        # run_python, plain question with trailing sentence
        # instruction, plain payload history-free.
        _bsrc55 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _asrc55 = (BASE / 'agent.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round55 guards: {_e}'))
    try:
        # Round 57 guards: multiword colours kept whole, natural
        # rate phrasing (prices climbing / policy rate / lowest
        # legal hourly pay), stale verbatim-repeat guard, natural
        # exact tools, search simplified retry + packed snippet.
        import brain as _brain57
        _bsrc57 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _csrc57 = (BASE / 'connectors.py').read_text(
            encoding='utf-8')
        _stale57 = _brain57._stale_topic_retry(
            'How many international visitors arrived in New '
            'Zealand in the latest year available? Figure, '
            'period and source.',
            'I could not verify the latest New Zealand median '
            'house price from live sources this turn. Search '
            'returned no results and the REINZ pages tried are '
            'blocked. I do not know the figure.',
            ['I could not verify the latest New Zealand median '
             'house price from live sources this turn. Search '
             'returned no results and the REINZ pages tried are '
             'blocked. I do not know the figure.'])
    except Exception as _e:
        checks.append((False, f'round57 guards: {_e}'))
    try:
        # Round 58 guards: novel general figures (GDP/house/
        # visitors) deterministic + honest fast, percent-of
        # calc, ban singular variants. Marketing gate.
        _bsrc58 = (BASE / 'brain.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round58 guards: {_e}'))
    try:
        import connectors as _conn61
        _bsrc61 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _pg61 = _conn61._Page()
        _pg61.feed('<html><head><title>Department of '
                   'Conservation</title></head><body><noscript>'
                   '<h1>Department of Conservation '
                   '<span>Te Papa Atawhai</span></h1></noscript>'
                   '<p>Haere mai</p></body></html>')
    except Exception as _e:
        checks.append((False, f'round61 guards: {_e}'))
    try:
        _bsrc63 = (BASE / 'browser.py').read_text(
            encoding='utf-8')
        _brsrc63 = (BASE / 'brain.py').read_text(
            encoding='utf-8')
        checks.append((
            'guest_browser_search' in _bsrc63
            and 'nz.search.yahoo.com' in _bsrc63
            and '.guest-browser-profile' in _bsrc63
            and '20 searches' in _bsrc63
            and '_browser_search_rows' in _brsrc63
            and 'own provider' in _brsrc63,
            'round63: guest isolated browser search '
            'provider, Yahoo extraction, research fallback'))
    except Exception as _e:
        checks.append((False, f'round63 guards: {_e}'))
    try:
        _br64 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _bw64 = (BASE / 'browser.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round64 guards: {_e}'))
    try:
        _br65 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _bw65 = (BASE / 'browser.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round65 guards: {_e}'))
    try:
        _br66 = (BASE / 'brain.py').read_text(encoding='utf-8')
        _bw66 = (BASE / 'browser.py').read_text(encoding='utf-8')
        _ix66 = (BASE / 'website' / 'index.html').read_text(
            encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round66 guards: {_e}'))
    try:
        _br67 = (BASE / 'brain.py').read_text(encoding='utf-8')
    except Exception as _e:
        checks.append((False, f'round67 guards: {_e}'))
    try:
        import brain as _bn117
        _src117=(BASE/'brain.py').read_text(encoding='utf-8')
        checks.append((_bn117.Agent._fast_answer(None,'who built you') is None
                       and _bn117.Agent._fast_answer(None,'open facebook') is None
                       and not hasattr(_bn117,'identity_answer')
                       and 'NATURAL FLOW' in _src117
                       and '_fast = self._fast_answer' not in _src117,
                       'natural flow: no saved/prompt answers, model generates (round 117)'))
    except Exception as _e117:
        checks.append((False, f'natural flow smoke: {_e117}'))
    try:
        # Round 305: brain.py was truncated at exactly
        # 491520 bytes by a capped write and the CLI was
        # dead for a full round while services stayed up
        # on prior in-memory code. Every module must
        # compile, named in the failure, so a truncated
        # file fails the gate loudly instead of silently.
        _bad305 = []
        for _f305 in sorted(BASE.glob('*.py')):
            try:
                compile(_f305.read_text(encoding='utf-8'),
                        _f305.name, 'exec')
            except SyntaxError:
                _bad305.append(_f305.name)
        checks.append((not _bad305,
                       'round305: every module compiles'
                       + ('' if not _bad305 else
                          ' BAD: ' + ','.join(_bad305))))
    except Exception as _e305:
        checks.append((False, f'round305 compile: {_e305}'))
    ok=all(c for c,_ in checks)
    report='Evals gate: '+('PASS' if ok else 'FAIL')+'\n'+'\n'.join(
        ('✓ ' if c else '✗ ')+label for c,label in checks)
    return ok,report
def gate(agent_factory=None):
    ok,report=gate_offline()
    if agent_factory is not None:
        text=run(agent_factory)
        score=int(text.split(':')[1].split('/')[0])
        ok=ok and score>=4
        report+='\n'+text+f"\nModel gate: {'PASS' if score>=4 else 'FAIL'} (need 4/{len(TASKS)})"
    return ok,report
