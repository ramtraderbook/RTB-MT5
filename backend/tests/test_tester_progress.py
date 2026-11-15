"""Synthetic examples of the observed Agent journal format, not native proof."""

from datetime import date

from rtb.tester.progress import ProgressObserver

START = (
    r'CS\t0\t13:41:26.554\tTester\tXAUUSD,M15: testing of Experts\run.ex5 '
    r'from 2022.01.01 00:00 to 2023.01.01 00:00 started with inputs:'
).replace('\\t', '\t') + '\n'
FINISH = 'CS\t0\t18:56:02.640\tTester\ttest Experts\\run.ex5 on XAUUSD,M15 thread finished\n'


def trade(stamp):
    return f'CS\t0\t13:41:26.605\tTrade\t{stamp}   market sell 0.04 XAUUSD\n'


def make(tmp_path, budget=4096):
    path = tmp_path / 'agent.log'
    path.write_bytes(b'old\n')
    report = tmp_path / 'report.htm'
    observer = ProgressObserver(path, report, expert=r'Experts\run.ex5', symbol='XAUUSD',
                                timeframe='M15', start='2022.01.01 00:00',
                                end='2023.01.01 00:00', read_budget=budget)
    observer.begin()
    return path, report, observer


def append(path, text, encoding='utf-8'):
    with path.open('ab') as stream:
        stream.write(text.encode(encoding))


def test_attribution_monotonic_and_spoofs(tmp_path):
    path, _, obs = make(tmp_path)
    append(path, trade('2022.01.03 15:15:00') + START)
    assert obs.sample().phase == 'unknown'
    append(path, 'CS\t0\t13:00:00.000\trun (XAUUSD,M15)\t2022.01.03 15:16:00 SIGNAL_EVAL\n')
    assert obs.sample().token == 0
    append(path, trade('2022.01.03 15:15:00'))
    first = obs.sample()
    assert first.phase == 'calculation' and first.token == 1
    append(path, trade('2022.01.03 15:15:00') + trade('2022.01.03 15:14:00'))
    assert obs.sample().token == 1
    append(path, trade('2022.01.03 15:16:00'))
    assert obs.sample().token == 2


def test_duplicate_foreign_and_finish_report(tmp_path):
    path, report, obs = make(tmp_path)
    append(path, START + FINISH.replace('run.ex5', 'other.ex5'))
    assert obs.sample().phase == 'unknown'
    append(path, FINISH)
    assert obs.sample().phase == 'finalization'
    report.write_bytes(b'abc')
    assert obs.sample().token == 1
    assert obs.sample().token == 1
    append(path, START)
    assert obs.sample().phase == 'unknown'


def test_partial_bounded_and_truncation(tmp_path):
    path, _, obs = make(tmp_path, 32)
    append(path, START + trade('2022.01.03 15:15:00'))
    sample = obs.sample()
    assert sample.backlog and sample.phase == 'unknown'
    while sample.backlog:
        sample = obs.sample()
    assert sample.phase == 'calculation' and sample.token == 1
    path.write_bytes(b'')
    assert obs.sample().phase == 'unknown'


def test_prefinish_report_growth_is_not_progress(tmp_path):
    path, report, obs = make(tmp_path)
    append(path, START)
    report.write_bytes(b'pre-finish')
    append(path, FINISH)
    sample = obs.sample()
    assert sample.phase == 'finalization' and sample.token == 0
    assert sample.inactivity_authority
    report.write_bytes(b'pre-finish-more')
    assert obs.sample().token == 1


def test_missing_report_after_finish_is_known_finalization(tmp_path):
    path, _, obs = make(tmp_path)
    append(path, START + FINISH)
    sample = obs.sample()
    assert sample.phase == 'finalization' and sample.inactivity_authority
    assert sample.report_present is False


def test_same_size_rewrite_and_foreign_start_fail_closed(tmp_path):
    path, _, obs = make(tmp_path)
    append(path, START + trade('2022.01.03 15:15:00'))
    assert obs.sample().phase == 'calculation'
    raw = path.read_bytes()
    path.write_bytes(raw[:-1] + b'X')
    assert obs.sample().phase == 'unknown'


def test_foreign_start_before_expected_fails_closed(tmp_path):
    path, _, obs = make(tmp_path)
    append(path, START.replace('run.ex5', 'other.ex5') + START + trade('2022.01.03 15:15:00'))
    assert obs.sample().phase == 'unknown'


def test_unrecognized_trade_and_ea_spoof_are_not_evidence(tmp_path):
    path, _, obs = make(tmp_path)
    append(path, START + 'CS\t0\t13:00\tTrade\t2022.01.03 15:15:00 SIGNAL_EVAL\n')
    append(path, 'CS\t0\t13:00\trun (XAUUSD,M15)\t2022.01.03 15:16:00 market sell\n')
    sample = obs.sample()
    assert sample.phase == 'unknown' and sample.token == 0
    assert not sample.inactivity_authority


def test_date_rotation_refuses_even_with_original_file(tmp_path):
    path = tmp_path / 'agent.log'
    path.write_bytes(b'')
    today = [date(2026, 1, 1)]
    obs = ProgressObserver(path, tmp_path / 'report.htm', expert=r'Experts\run.ex5',
                           symbol='XAUUSD', timeframe='M15', start='2022.01.01 00:00',
                           end='2023.01.01 00:00', current_date=lambda: today[0])
    obs.begin()
    append(path, START)
    today[0] = date(2026, 1, 2)
    assert obs.sample().phase == 'unknown'
    today[0] = date(2026, 1, 1)
    assert obs.sample().phase == 'unknown'


def test_first_written_utf16_bom_preserves_finish_authority(tmp_path):
    path = tmp_path / 'agent.log'
    observer = ProgressObserver(path, tmp_path / 'report.htm',
        expert=chr(92).join(('Experts', 'run.ex5')), symbol='XAUUSD', timeframe='M15',
        start='2022.01.01 00:00', end='2023.01.01 00:00')
    observer.begin()
    path.write_bytes(bytes((255, 254)) + (START + FINISH).encode('utf-16-le'))
    sample = observer.sample()
    assert sample.phase == 'finalization'
    assert sample.inactivity_authority


def test_split_boms_and_odd_chunks_preserve_fencing(tmp_path):
    for encoding, bom in (('utf-16-le', bytes((255, 254))),
                          ('utf-8', bytes((239, 187, 191)))):
        path = tmp_path / f'{encoding}.log'
        obs = ProgressObserver(path, tmp_path / 'report.htm',
            expert=chr(92).join(('Experts', 'run.ex5')), symbol='XAUUSD', timeframe='M15',
            start='2022.01.01 00:00', end='2023.01.01 00:00', read_budget=3)
        obs.begin()
        path.write_bytes(bom + (START + FINISH).encode(encoding))
        sample = obs.sample()
        while sample.backlog:
            sample = obs.sample()
        assert sample.phase == 'finalization' and sample.inactivity_authority


def test_initial_replace_is_allowed_only_before_start(tmp_path):
    path = tmp_path / 'agent.log'
    path.write_bytes(b'old journal')
    obs = ProgressObserver(path, tmp_path / 'report.htm', expert=r'Experts\run.ex5',
                           symbol='XAUUSD', timeframe='M15', start='2022.01.01 00:00',
                           end='2023.01.01 00:00', allow_initial_replacement=True)
    obs.begin()
    path.write_bytes((START + trade('2022.01.03 15:15:00')).encode())
    assert obs.sample().phase == 'calculation'
    path.write_bytes(b'foreign rewrite')
    assert obs.sample().phase == 'unknown'


def test_utf16_and_incomplete_lines(tmp_path):
    path, _, obs = make(tmp_path)
    append(path, START + trade('2022.01.03 15:15:00')[:-1], 'utf-16-le')
    assert obs.sample().phase == 'unknown'
    append(path, '\n', 'utf-16-le')
    assert obs.sample().token == 1
