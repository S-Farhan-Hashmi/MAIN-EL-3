import unittest
import pandas as pd
from build_current_stress import screen


def fixture(depth=30, current_day='2026-11-28', current_sign=1, years=(2023,2024,2025)):
    rows=[]
    days=[]
    for year in years:
        days.extend((d,10+(d.day/10)) for d in pd.date_range(f'{year}-11-01',f'{year}-11-30'))
    days.extend((d,depth*current_sign) for d in pd.date_range(pd.Timestamp(current_day)-pd.Timedelta(days=6),current_day))
    for d,v in days:
        for hour in [0,6,12,18]:
            rows.append(dict(name='test',source='KGWA station code',sensor_key='test',lat=12.9,lon=77.4,watershed_id='test',timestamp=d+pd.Timedelta(hours=hour),raw_value=v))
    return pd.DataFrame(rows)


class CurrentScreenTests(unittest.TestCase):
    def test_elevated_and_no_future_leakage(self):
        asof=pd.Timestamp('2026-11-29')
        elevated,_=screen(fixture(),asof)
        usual,_=screen(fixture(depth=8),asof)
        self.assertEqual(elevated['class'],'elevated')
        self.assertEqual(usual['class'],'within_range')
        self.assertEqual(elevated['p75_m'],usual['p75_m'])
        self.assertEqual(elevated['p90_m'],usual['p90_m'])
        self.assertEqual(elevated['latest_day'],'2026-11-28')
        self.assertEqual(elevated['reference_years'],[2023,2024,2025])

    def test_rejection_gates(self):
        asof=pd.Timestamp('2026-11-29')
        for data,reason in [(fixture(current_day='2026-11-18'),'older than seven days'),(fixture(current_sign=-1),'signs are inconsistent'),(fixture(years=(2025,)),'Insufficient same-calendar-month'),(fixture(years=()),'No valid pre-2026 history')]:
            result,_=screen(data,asof)
            self.assertEqual(result['class'],'unknown')
            self.assertIn(reason,result['reason'])


if __name__=='__main__':
    unittest.main()
