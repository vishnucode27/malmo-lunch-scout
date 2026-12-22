"""Conservative menu collector: publish excerpts only when source explicitly matches current ISO week."""
import json, re, datetime, urllib.request, html
from pathlib import Path
from zoneinfo import ZoneInfo
from html.parser import HTMLParser

ROOT=Path(__file__).resolve().parent
SOURCES={
 'Ubåtshallen':'https://www.ubatshallen.se/',
 'P2':'https://restaurangp2.se/',
 'MiaMarias':'https://miamarias.nu/lunch/',
 'Lokal 17':'https://lokal17.se/',
 'Varv':'https://www.varvmalmo.com/menus',
}
class Text(HTMLParser):
 def __init__(self): super().__init__(); self.items=[]; self.skip=0
 def handle_starttag(self,tag,attrs):
  if tag in ('script','style','nav','footer'): self.skip+=1
  if tag in ('p','div','h1','h2','h3','li','br','tr'): self.items.append('\n')
 def handle_endtag(self,tag):
  if tag in ('script','style','nav','footer'): self.skip=max(0,self.skip-1)
  if tag in ('p','div','h1','h2','h3','li','tr'): self.items.append('\n')
 def handle_data(self,data):
  if not self.skip: self.items.append(data)

def fetch(url):
 req=urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; LunchScout/1.0)'})
 with urllib.request.urlopen(req,timeout=18) as res:
  if 'text/html' not in res.headers.get('Content-Type','text/html'): raise ValueError('Not HTML')
  return res.read(700000).decode('utf-8','replace')

def extract(page):
 parser=Text(); parser.feed(page)
 lines=[re.sub(r'\s+',' ',html.unescape(x)).strip() for x in ''.join(parser.items).splitlines()]
 return [x for x in lines if len(x)>3]

def current_week(lines,week):
 text=' '.join(lines[:350])
 return bool(re.search(r'(?i)\b(?:vecka|week|v\.)\s*0?'+str(week)+r'\b',text))

def main():
 now=datetime.datetime.now(ZoneInfo('Europe/Stockholm')); week=now.isocalendar().week
 oldpath=ROOT/'menus.json'
 old=json.loads(oldpath.read_text()) if oldpath.exists() else {}
 result={'checked_at':now.isoformat(timespec='minutes'),'week':week,'restaurants':[]}
 for name,url in SOURCES.items():
  item={'name':name,'url':url,'status':'unavailable','week':None,'checked_at':now.isoformat(timespec='minutes'),'excerpt':[]}
  try:
   lines=extract(fetch(url))
   if current_week(lines,week):
    # A clearly labelled current-week page, but no claim that the excerpt is a structured daily menu.
    starts=[i for i,s in enumerate(lines) if re.search(r'(?i)\b(?:vecka|week|v\.)\s*0?'+str(week)+r'\b',s)]
    start=starts[0] if starts else 0
    selected=[s[:250] for s in lines[start:start+85] if len(s)>9 and not re.search(r'(?i)cookie|integritet|privacy|copyright|bokningsförfrågan',s)]
    item.update(status='current-week-source',week=week,excerpt=selected[:28])
   else: item['status']='week-not-confirmed'
  except Exception as exc: item['status']='fetch-failed'; print(name,repr(exc))
  result['restaurants'].append(item)
 oldpath.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
 print('Updated',now,'current-week sources:',sum(x['status']=='current-week-source' for x in result['restaurants']))
if __name__=='__main__': main()
