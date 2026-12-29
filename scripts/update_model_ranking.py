"""Build the local four-tab model ranking snapshot from saved Artificial Analysis tables.

Requires beautifulsoup4. Pass the Chinese leaderboard HTML for each board and its
observation date. Only the resulting public snapshot and its display logos ship.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
import json
import math
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import parse_qs, urljoin, urlsplit
from xml.etree import ElementTree

from bs4 import BeautifulSoup

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / 'static/tools'
ORIGIN = 'https://artificialanalysis.ai'
LIMIT = 50
SOURCES = {
    'language': '/zh/leaderboards/models',
    'image': '/zh/image/leaderboard/text-to-image',
    'video': '/zh/video/leaderboard/text-to-video',
    'speech': '/zh/text-to-speech/leaderboard/provider-voice',
}


def number(text):
    if text.strip() in {'--', '—', '-', ''}:
        return None
    return float(text.strip().removeprefix('$').replace(',', ''))


def tokens(text):
    if number_or_missing := re.fullmatch(r'([\d,.]+)([KMB]?)', text.upper()):
        scale = {'': 1, 'K': 1000, 'M': 10**6, 'B': 10**9}
        return int(number(number_or_missing[1]) * scale[number_or_missing[2]])
    if text in {'--','—','-',''}:
        return None
    raise ValueError(f'Unknown context window: {text}')


def logo_from(cell):
    img = cell.select_one('img[src]')
    if img is None:
        return '', ''
    loc = urlsplit(img['src'])
    path = parse_qs(loc.query).get('url', [loc.path])[0] if loc.path == '/_next/image' else loc.path
    if not re.fullmatch(r'/img/logos/[\w.-]+\.(svg|png|jpe?g|webp)', path):
        raise ValueError(f'Unexpected logo location {path!r}')
    return img.get('alt','').removesuffix(' logo'), path


LANGUAGE_HEADERS = {
    'model': '模型', 'context': '上下文窗口', 'provider': '开发商',
    'score': 'Artificial Analysis Intelligence Index', 'cost': '每任务成本',
    'duration': '每任务耗时', 'latency': '首个答案', 'links': '进一步分析',
}


def language_columns(headers):
    # The source moved context and merged the developer into the model cell.
    # Match semantic headers so both layouts work without guessing cell offsets.
    columns = {}
    for key, label in LANGUAGE_HEADERS.items():
        matches = [i for i, header in enumerate(headers) if header.get_text(' ', strip=True).startswith(label)]
        if len(matches) > 1:
            return None
        if matches:
            columns[key] = matches[0]
    return columns if set(LANGUAGE_HEADERS) - {'provider'} <= columns.keys() else None


def language_row(cells, columns):
    text = {key: cells[i].get_text(' ', strip=True) for key, i in columns.items()}
    model = text['model']
    provider = text.get('provider') or logo_from(cells[columns['model']])[0]
    link = cells[columns['links']].select_one('a[href^="/zh/models/"]')
    if not link or not re.fullmatch(r'/zh/models/[\w-]+', link['href']):
        raise ValueError(f'Invalid model link for {model}')
    if not provider:
        raise ValueError(f'Missing developer for {model}')
    return dict(model=model, url=urljoin(ORIGIN,link['href']), provider=provider, score=number(text['score']),
                contextTokens=tokens(text['context']), costUSD=number(text['cost']), durationMinutes=number(text['duration']),
                firstAnswerSeconds=number(text['latency']))


def media_row(cells, mode):
    text = [td.get_text(' ',strip=True) for td in cells]
    provider, _ = logo_from(cells[2])
    model = cells[2].select_one('span.font-medium').get_text(' ',strip=True)
    elo = re.match(r'^([\d,]+)\b', text[3])
    if not elo or not provider:
        raise ValueError(f'Missing Elo or developer for {model}')
    # Speech dates use English month names; the image and video views use Chinese.
    released = text[-2]
    match = re.fullmatch(r'(\d{4})年(\d{1,2})月', released)
    if match:
        released = f'{match[1]}-{int(match[2]):02}'
    elif released not in {'-','--','—','暂无'}:
        released = datetime.strptime(released.replace('Sept ', 'Sep '), '%b %Y').strftime('%Y-%m')
    else:
        released = None
    price = re.match(r'^(?:US)?\$([\d,.]+)',text[-1])
    row = dict(model=model,provider=provider,score=number(elo[1]), votes=int(number(text[4])),
               range=text[1], released=released, price=number(price[1]) if price else None)
    if mode=='speech':
        count=re.search(r'\d+',text[5])
        row['voices']=int(count[0]) if count else None
    return row


def extract(html, mode, logos):
    expected = ['', '范围', '模型', 'Elo', '样本数'] + (['Arena 语音','发布'] if mode=='speech' else ['发布日期']) + ['价格']
    soup = BeautifulSoup(html, 'html.parser')
    columns = None
    for table in soup.select('table'):
        headers = table.select('thead tr:last-child th')
        if mode == 'language':
            columns = language_columns(headers)
            if columns:
                break
        elif len(headers)==len(expected) and all(h.get_text(' ',strip=True).startswith(t) for h,t in zip(headers, expected)):
            break
    else:
        raise ValueError(f'{mode}: Unexpected source columns')
    rows=[]
    unranked = False
    for i,tr in enumerate(table.select('tbody tr'),1):
        if len(rows) == LIMIT:
            break
        cells = tr.find_all('td',recursive=False)
        if len(cells) != len(headers):
            raise ValueError(f'{mode}: Row {i} does not match source columns')
        if mode == 'language':
            # The current-model list ends with models outside the scored ranking.
            # Check the whole tail so a missing score inside the ranking still fails.
            score = cells[columns['score']].get_text(' ', strip=True)
            if score in {'--', '—', '-'}:
                unranked = True
                continue
            if unranked:
                raise ValueError(f'{mode}: Row {i} follows an unranked model')
        elif cells[0].get_text(strip=True)!=str(i):
            raise ValueError(f'{mode}: Source is not ordered by published rank')
        row = language_row(cells, columns) if mode=='language' else media_row(cells,mode)
        if row['score'] is None or not math.isfinite(row['score']) or row['score'] < 0:
            raise ValueError(f'{mode}: Invalid score at row {i}')
        logo_cell = columns.get('provider', columns['model']) if mode == 'language' else 2
        _, logo = logo_from(cells[logo_cell])
        if logo:
            logos[row['provider']] = logo
        rows.append(row)
    if len(rows)<30 or len({r['model'] for r in rows})!=len(rows):
        raise ValueError(f'{mode}: Incomplete or duplicate entries')
    if any(a['score']<b['score'] for a,b in zip(rows,rows[1:])):
        raise ValueError(f'{mode}: Scores do not follow source order')
    return rows


def cache_logo(path):
    directory=STATIC/'ranking-logos/providers'
    directory.mkdir(parents=True,exist_ok=True)
    name=Path(path).name
    target=directory/name
    if not target.exists():
        raw=subprocess.check_output(['curl','-fsSL','--compressed','--retry','2','--max-time','15','--max-filesize','1800000',urljoin(ORIGIN,path)])
        if name.endswith('.svg'):
            if not ElementTree.fromstring(raw).tag.endswith('svg'):
                raise ValueError(f'Invalid SVG: {name}')
        else:
            from PIL import Image
            from io import BytesIO
            Image.open(BytesIO(raw)).verify()
        target.write_bytes(raw)
    return 'providers/'+name


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    for mode in SOURCES:
        ap.add_argument('--'+mode,required=True,type=Path)
    ap.add_argument('--as-of',type=date.fromisoformat,required=True)
    args=ap.parse_args()
    boards={}
    logos={}
    for mode, source in SOURCES.items():
        rows=extract(getattr(args,mode).read_bytes(),mode,logos)
        boards[mode]={'source':urljoin(ORIGIN,source),'rows':rows}
    # Use the standalone infinity symbol, not the horizontal Meta wordmark.
    symbols = {'Meta': 'meta-color.svg'}
    paths=sorted({p for name,p in logos.items() if name not in symbols})
    with ThreadPoolExecutor(max_workers=6) as pool:
        filenames=dict(zip(paths,pool.map(cache_logo,paths)))
    data={'date':args.as_of.isoformat(),'providerLogos':{name:(symbols[name] if name in symbols else filenames[path]) for name,path in sorted(logos.items())},'boards':boards}
    output=STATIC/'model-rankings.json'
    temp=output.with_suffix('.tmp')
    temp.write_text(json.dumps(data,ensure_ascii=False,indent=1)+'\n')
    os.replace(temp,output)
    print({name:len(board['rows']) for name,board in boards.items()})


if __name__=='__main__':
    main()
