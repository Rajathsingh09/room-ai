"""Read-only daily estimates, including partial days; no changes to study data."""
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from room_schedule import historical_hours

TZ = ZoneInfo('Asia/Kolkata')


def daily_report(database, trial, now=None):
    now = time.time() if now is None else now
    empty = {'days': [], 'totals': [], 'updated_at': now, 'latest_observation_at': None,
             'timezone': 'Asia/Kolkata', 'refresh_seconds': 5}
    if not trial.get('id'):
        return empty
    with closing(sqlite3.connect(f'{database.as_uri()}?mode=ro', uri=True, timeout=5)) as db:
        db.row_factory = sqlite3.Row
        db.execute('begin')  # Both aggregates use one consistent, read-only snapshot.
        observations = [dict(r) for r in db.execute("""
            select date(at+19800,'unixepoch') day, condition, count(*) samples,
                   sum(observed_seconds) seconds, sum(person_seconds)/60 person_minutes,
                   max(at) latest_at
            from observations where trial=? and id not in
              (select local_id from cloud_event_holds where kind='observations')
            group by day,condition order by day,condition
        """, (trial['id'],))]
        crossings = {(r['day'], r['condition'], r['direction']): r['n'] for r in db.execute("""
            select date(at+19800,'unixepoch') day, condition, direction, count(*) n
            from crossings where trial=? and id not in
              (select local_id from cloud_event_holds where kind='crossings')
            group by day,condition,direction
        """, (trial['id'],))}
    if not observations:
        return empty
    by_day = {}
    for row in observations:
        by_day.setdefault(row['day'], []).append(row)
    first = datetime.fromisoformat(observations[0]['day']).date()
    today = datetime.fromtimestamp(now, TZ).date()
    end = datetime.fromtimestamp(trial.get('stop') or now, TZ).date()
    # Monday is the gallery's declared holiday, even for old runs that recorded then.
    closed = set(trial.get('closed_weekdays', [])) | {0}
    days, totals = [], {}
    day = first
    while day <= end:
        date = day.isoformat()
        opening, closing_hour = historical_hours(trial,day,trial.get('opening_hour',8),trial.get('closing_hour',20))
        expected = (closing_hour-opening)*3600
        for row in by_day.get(date, [{'day': date, 'condition': None, 'samples': 0,
                                      'seconds': 0, 'person_minutes': 0, 'latest_at': None}]):
            row = dict(row)
            condition = row['condition']
            entries = crossings.get((date, condition, 'entry'), 0)
            exits = crossings.get((date, condition, 'exit'), 0)
            holiday = day.weekday() in closed
            row.update(date=date, entries=entries, exits=exits, closed=holiday,
                       today=day == today,
                       estimated_minutes=row['person_minutes']/entries if entries and row['samples'] else None,
                       partial=bool(row['samples']) and (day == today or row['seconds'] < expected-60))
            days.append(row)
            if row['samples'] and not holiday:
                total = totals.setdefault(condition, {'condition': condition, 'days': 0,
                    'seconds': 0, 'person_minutes': 0, 'entries': 0, 'exits': 0})
                total['days'] += 1
                for key in ('seconds', 'person_minutes', 'entries', 'exits'):
                    total[key] += row[key]
        day += timedelta(days=1)
    for total in totals.values():
        total['estimated_minutes'] = total['person_minutes']/total['entries'] if total['entries'] else None
    return {**empty, 'days': days, 'totals': list(totals.values()),
            'trial_id': trial['id'],
            'latest_observation_at': max(r['latest_at'] for r in observations)}
