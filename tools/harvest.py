#!/usr/bin/env python3
"""Harvest https://iptv.445569.xyz/live.m3u into the subscription.

Relaxed HD rule (user 2026-12-18): unlabelled channels are probed
stream-by-stream; only confirmed >=720p enters (manifest RESOLUTION,
else BANDWIDTH / segment bitrate). Unconfirmable or low entries are
skipped, timeouts are not judged dead. Ephemeral groups (live
platforms, match replays) never enter. Runs in GitHub Actions where
the egress can reach the CDNs; local VM egress times out on them.
"""
import concurrent.futures, os, re, socket, sys, urllib.request
import urllib.error, urllib.parse
from collections import Counter

SRC = "https://iptv.445569.xyz/live.m3u"
# Wanyuan (DsPlayer 万源归一 fixed13) IPTV upstreams, added 2026-12-18.
WANYUAN = [
    ("https://raw.githubusercontent.com/RaycornM/TVbox-IPTV/main/Tivi.txt", "txt"),
    ("https://iptv-org.github.io/iptv/countries/cn.m3u", "m3u"),
    ("https://raw.githubusercontent.com/dylcyy/migu-iptv/main/IPTV.m3u", "m3u"),
    ("https://raw.githubusercontent.com/suxuang/myIPTV/main/ipv4.m3u", "m3u"),
]
FILES = ["cn.m3u", "overseas.m3u", "adult.m3u"]
HD_RE = re.compile(r"(2160p|1440p|1080p|1080i|720p|\b4k\b|uhd|fhd|full ?hd|\bhd\b|高清)", re.I)
LOW_RE = re.compile(r"(180p|240p|270p|360p|480p|576p|\bsd\b)", re.I)
EPHEMERAL = {'NBA','NCAA','赛事回放','抖音直播','快手直播','虎牙直播','斗鱼直播',
 '酷狗直播','YY直播','Twitch直播','TikTok直播','✈️ TG频道@stymei','✅收藏'}
OVERSEAS_GROUPS = {'Twitch直播','TikTok直播','NBA','NCAA','赛事回放','🇯🇵日本频道',
 '🇰🇷韩国频道','🇺🇸美国频道','🌍国际频道','👧🏻少儿频道','⚽体育频道','🎞️影视频道'}
GROUP_ORDER = ['抖音直播','快手直播','虎牙直播','斗鱼直播','酷狗直播','YY直播',
 'Twitch直播','TikTok直播','NBA','NCAA','赛事回放','🇨🇳央视频道','🇨🇳卫视频道','🇨🇳央卫视频道❶','🇨🇳央卫视频道❷',
 '🇨🇳央卫视频道❸','🇨🇳广东频道','🇨🇳湖南频道','🇨🇳浙江频道','🇨🇳江苏频道','🇨🇳北京频道',
 '🇨🇳上海频道','🇨🇳安徽频道','🇨🇳江西频道','🇨🇳湖北频道','🇨🇳河南频道','🇨🇳重庆频道',
 '🇨🇳四川频道','🇨🇳山东频道','🇨🇳福建频道','🇨🇳广西频道','🇨🇳贵州频道','🇨🇳云南频道',
 '🇨🇳甘肃频道','🇨🇳西藏频道','🇨🇳新疆频道','🇨🇳天津频道','🇨🇳山西频道','🇨🇳陕西频道',
 '🇨🇳青海频道','🇨🇳宁夏频道','🇨🇳河北频道','🇨🇳海南频道','🇨🇳辽宁频道','🇨🇳吉林频道',
 '🇨🇳黑龙江频道','🇨🇳内蒙古频道','🔥港澳台频道❶','🔥港澳台频道❷','🇭🇰香港频道[挂梯]',
 '🇲🇴澳门频道[挂梯]','🇯🇵日本频道','🇰🇷韩国频道','🇺🇸美国频道','🌍国际频道','👧🏻少儿频道','⚽体育频道',
 '🎞️影视频道','🎧音乐频道','🍿动漫频道','🍟咪视界[移动]','🍟内网[移动]','🍟ITV[移动]',
 '🍟BestTV[移动]','🍟NewTV[移动]','✅收藏','🔞成人频道','其他','♻️待复活']
UA = {"User-Agent": "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36 Chrome/120 Mobile Safari/537.36"}

def parse(text):
    entries, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("#EXTINF"):
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("http"):
                j += 1
            if j < len(lines):
                entries.append((line, lines[j].strip())); i = j
        i += 1
    return entries

def key(url):
    return url.split("?")[0].rstrip("/").lower()

def group_of(ext):
    m = re.search(r'group-title="([^"]*)"', ext)
    return m.group(1) if m else ''

def probe(item):
    ext, url = item
    try:
        req = urllib.request.Request(url, headers=UA)
        with urllib.request.urlopen(req, timeout=5) as r:
            final, ctype = r.geturl(), r.headers.get_content_type() or ''
            data = r.read(131072)
    except urllib.error.HTTPError as e:
        return ('http_error', e.code, ext, url)
    except Exception as e:
        s = str(e).lower()
        return ('timeout' if 'timed out' in s or 'timeout' in s else 'error',
                str(e)[:60], ext, url)
    txt = data.decode('utf-8', 'ignore')
    if '#EXTM3U' not in txt[:3000] and 'EXT-X' not in txt[:3000]:
        return ('not_m3u8', ctype, ext, url)
    heights = [int(h) for w, h in re.findall(r'RESOLUTION=(\d+)x(\d+)', txt)]
    if heights:
        h = max(heights)
        return ('hd' if h >= 720 else 'low', h, ext, url)
    bws = [int(b) for b in re.findall(r'(?:AVERAGE-)?BANDWIDTH=(\d+)', txt)]
    if bws:
        bw = max(bws)
        if bw >= 3000000: return ('hd_bw', bw, ext, url)
        if bw < 1200000: return ('low_bw', bw, ext, url)
        return ('unknown_bw', bw, ext, url)
    durs = [float(d) for d in re.findall(r'#EXTINF:([\d.]+)', txt)]
    segs = [l.strip() for l in txt.splitlines()
            if l.strip() and not l.strip().startswith('#')]
    if durs and segs and durs[0] > 0:
        seg = urllib.parse.urljoin(final, segs[0])
        try:
            req = urllib.request.Request(seg, headers={**UA, 'Range': 'bytes=0-1048575'})
            with urllib.request.urlopen(req, timeout=5) as r:
                m = re.search(r'/(\d+)', r.headers.get('Content-Range', ''))
                total = int(m.group(1)) if m else int(r.headers.get('Content-Length') or 0)
                got = len(r.read(1048576))
            size = total if total else got
            if size:
                kbps = size * 8 / durs[0] / 1000
                if kbps >= 3000: return ('hd_seg', round(kbps), ext, url)
                if kbps < 1200: return ('low_seg', round(kbps), ext, url)
                return ('unknown_seg', round(kbps), ext, url)
        except Exception as e:
            return ('unknown_segfail', str(e)[:60], ext, url)
    return ('unknown', None, ext, url)

def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    files, existing = {}, set()
    for name in FILES:
        p = os.path.join(root, name)
        files[name] = parse(open(p, encoding='utf-8', errors='ignore').read()) if os.path.exists(p) else []
        existing |= {key(u) for _, u in files[name]}
    cand = []
    try:
        req = urllib.request.Request(SRC, headers=UA)
        with urllib.request.urlopen(req, timeout=30) as r:
            cand = parse(r.read().decode('utf-8', 'ignore'))
    except Exception as e:
        print(f"harvest source fail: {e}")
    for url, kind in WANYUAN:
        try:
            req = urllib.request.Request(url, headers=UA)
            with urllib.request.urlopen(req, timeout=30) as r:
                text = r.read().decode('utf-8', 'ignore')
            if kind == 'txt':
                group = ''
                for line in text.splitlines():
                    line = line.strip()
                    if line.endswith(',#genre#'):
                        group = line[:-8]
                    elif ',' in line:
                        name, u = line.split(',', 1)
                        if u.strip().startswith('http'):
                            cand.append((f'#EXTINF:-1 group-title="{group}",{name}', u.strip()))
            else:
                cand += parse(text)
            print(f"wanyuan upstream ok {url}")
        except Exception as e:
            print(f"wanyuan upstream fail {url}: {e}")
    if not cand:
        return 0
    stats, seen, todo = Counter(), set(), []
    for ext, url in cand:
        stats['total'] += 1
        if key(url) in seen:
            stats['src_dup'] += 1; continue
        seen.add(key(url))
        if key(url) in existing:
            stats['already'] += 1; continue
        if group_of(ext) in EPHEMERAL:
            stats['ephemeral'] += 1; continue
        if LOW_RE.search(ext):
            stats['low_label'] += 1; continue
        if 'get.php' in url or 'username=' in url:
            stats['xtream'] += 1; continue
        todo.append((ext, url))
    print(f"harvest {dict(stats)} todo={len(todo)}")
    with concurrent.futures.ThreadPoolExecutor(64) as ex:
        results = list(ex.map(probe, todo))
    print("probe", dict(Counter(r[0] for r in results)))
    added = Counter()
    for kind, info, ext, url in results:
        labelled = bool(HD_RE.search(ext))
        if kind.startswith('hd') or (labelled and not kind.startswith('low')):
            alias = {'央视频道':'🇨🇳央视频道','央视高清':'🇨🇳央视频道','卫视频道':'🇨🇳卫视频道',
             '港澳台频道':'🔥港澳台频道❶','港澳台':'🔥港澳台频道❶','港澳代理':'🔥港澳台频道❶',
             '国际频道':'🌍国际频道','体育赛事':'⚽体育频道','体育':'⚽体育频道','动画频道':'🍿动漫频道'}
            g = alias.get(group_of(ext), group_of(ext))
            if g != group_of(ext):
                ext = re.sub(r'group-title="[^"]*"', f'group-title="{g}"', ext, count=1)
            name = 'overseas.m3u' if g in OVERSEAS_GROUPS else 'cn.m3u'
            if 'x-src=' not in ext:
                ext = re.sub(r'(#EXTINF:\S+)', r'\1 x-src="445569"', ext, count=1)
            files[name].append((ext, url)); added[name] += 1
    print("added", dict(added))
    for name in FILES:
        entries = sorted(files[name], key=lambda x:
            GROUP_ORDER.index(group_of(x[0])) if group_of(x[0]) in GROUP_ORDER
            else len(GROUP_ORDER))
        out = ['#EXTM3U']
        for e, u in entries:
            out += [e, u]
        open(os.path.join(root, name), 'w', encoding='utf-8').write('\n'.join(out) + '\n')
        print(name, len(entries))
    return 0

if __name__ == "__main__":
    sys.exit(main())
