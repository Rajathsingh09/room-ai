"""Local-calendar whole-day study scheduling, independent of Pi OS timezone."""
from datetime import datetime, time as daytime, timedelta
from zoneinfo import ZoneInfo

TZ=ZoneInfo('Asia/Kolkata')

def historical_hours(trial,day,opening,closing):
    if day.isoformat()<trial.get('hours_effective_date',''):
        return tuple(trial.get('previous_opening_hours',[opening,closing]))
    return opening,closing


def daily_context(trial,wall,opening=8,closing=20,closed_weekdays=()):
    if not trial.get('active'): return None
    if wall < trial['start']: return None
    now=datetime.fromtimestamp(wall,TZ)
    opening,closing=historical_hours(trial,now.date(),opening,closing)
    if now.weekday() in closed_weekdays or not opening<=now.hour<closing: return None
    first=datetime.fromtimestamp(trial['start'],TZ).date()
    offset=max(0,(now.date()-first).days)
    schedule=trial.get('schedule',['A','B'])
    return trial['id'],offset,schedule[offset%len(schedule)]

def daily_expected(trial,end,opening,closing,closed_weekdays):
    start=trial['start'];first=datetime.fromtimestamp(start,TZ).date();last=datetime.fromtimestamp(end,TZ).date()
    out={};day=first
    while day<=last:
        block=(day-first).days
        if day.weekday() not in closed_weekdays:
            open_hour,close_hour=historical_hours(trial,day,opening,closing)
            a=datetime.combine(day,daytime(open_hour),TZ).timestamp()
            b=datetime.combine(day+timedelta(days=1) if close_hour==24 else day,daytime(close_hour%24),TZ).timestamp()
            seconds=max(0,min(end,b)-max(start,a))
            if seconds: out[block]=(day.isoformat(),trial['schedule'][block%len(trial['schedule'])],seconds)
        day+=timedelta(days=1)
    return out
