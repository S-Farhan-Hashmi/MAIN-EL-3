"""Parse the NWDP mixed ISO and Indian day-first date conventions explicitly."""
import pandas as pd


def parse_nwdp_dates(values):
    text=values.astype('string').str.strip()
    iso=text.str.match(r'^\d{4}-\d{2}-\d{2}',na=False)
    out=pd.Series(pd.NaT,index=values.index,dtype='datetime64[ns]')
    out.loc[iso]=pd.to_datetime(text.loc[iso],format='mixed',dayfirst=False,errors='coerce')
    out.loc[~iso]=pd.to_datetime(text.loc[~iso],format='mixed',dayfirst=True,errors='coerce')
    return out
