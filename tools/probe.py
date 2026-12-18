#!/usr/bin/env python3
"""Probe every stream; dead -> revival group, alive -> restored.
Nothing is deleted. Safeguard: if <5% probe alive, assume probe
environment is blocked and change nothing."""
import concurrent.futures, os, re, sys, urllib.request, urllib.error
REVIVAL = "♻️待复活"
FILES = ["cn.m3u", "overseas.m3u", "adult.m3u"]

def parse(text):
    entries, lines, i = [], text.splitlines(), 0
    while i < len(lines):
        if lines[i].strip().startswith("#EXTINF"):
            j = i + 1
            while j < len(lines) and not lines[j].strip().startswith("http"):
                j += 1
            if j < len(lines):
                entries.append((lines[i].strip(), lines[j].strip())); i = j
        i += 1
    return entries

def group_of(ext):
    m = re.search(r'group-title="([^"]*)"', ext)
    return m.group(1) if m else ""

def set_attr(ext, name, value):
    if f'{name}="' in ext:
        return re.sub(rf'{name}="[^"]*"', f'{name}="{value}"', ext, count=1)
    return re.sub(r'(#EXTINF:\S+)', rf'\1 {name}="{value}"', ext, count=1)

def probe(url):
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": "Mozilla/5.0 (Linux; Android 15) AppleWebKit/537.36",
                "Range": "bytes=0-32767"})
            with urllib.request.urlopen(req, timeout=8) as r:
                data = r.read(32768)
                if r.status in (200, 206) and data:
                    head = data[:4096].decode("utf-8", "ignore")
                    ctype = r.headers.get_content_type() or ""
                    if ("#EXTM3U" in head or "EXT-X" in head or "video" in ctype
                            or "mpegurl" in ctype or "octet" in ctype
                            or data[:1] == b"\x47"):
                        return True
                    return False
        except urllib.error.HTTPError as e:
            if e.code in (403, 405, 429) and attempt == 0:
                continue
            return False
        except Exception:
            if attempt == 0:
                continue
            return False
    return False

def main():
    # Harvest 445569 confirmed-HD channels first (same 8h workflow;
    # workflow file itself cannot be pushed by the GitHub App).
    try:
        import harvest
        harvest.main()
    except Exception as e:
        print(f"harvest failed, probing anyway: {e}")
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    per_file = {}
    all_entries = []
    for name in FILES:
        p = os.path.join(root, name)
        entries = parse(open(p, encoding="utf-8", errors="ignore").read()) if os.path.exists(p) else []
        per_file[name] = entries
        all_entries += [(name, e, u) for e, u in entries]
    urls = [u for _, _, u in all_entries]
    with concurrent.futures.ThreadPoolExecutor(32) as ex:
        alive = list(ex.map(probe, urls))
    n_alive = sum(alive)
    print(f"probed={len(urls)} alive={n_alive} dead={len(urls)-n_alive}")
    if len(urls) and n_alive / len(urls) < 0.05:
        print("alive rate <5%: probe environment blocked, changing nothing")
        return 0
    idx, moved, revived, kept = 0, 0, 0, 0
    combined = []
    for name in FILES:
        out = []
        for ext, url in per_file[name]:
            ok = alive[idx]; idx += 1
            g = group_of(ext)
            if ok:
                kept += 1
                if g == REVIVAL:
                    m = re.search(r'x-orig-group="([^"]*)"', ext)
                    ext = set_attr(ext, "group-title", m.group(1) if m and m.group(1) else "其他")
                    revived += 1
            else:
                if g != REVIVAL:
                    ext = set_attr(ext, "x-orig-group", g)
                    ext = set_attr(ext, "group-title", REVIVAL)
                    moved += 1
            out.append((ext, url, ok))
        # revival last; within a channel alive lines first; order otherwise kept
        order = {}
        for e, u, _ in out:
            order.setdefault((group_of(e) if group_of(e) != REVIVAL else
                              (re.search(r'x-orig-group="([^"]*)"', e).group(1)
                               if 'x-orig-group="' in e else ''), e.rsplit(',',1)[-1].strip().lower()),
                             len(order))
        def chan_key(x):
            g = group_of(x[0])
            if g == REVIVAL:
                m = re.search(r'x-orig-group="([^"]*)"', x[0])
                g = m.group(1) if m else ''
            return (g, x[0].rsplit(',',1)[-1].strip().lower())
        out.sort(key=lambda x: (group_of(x[0]) == REVIVAL, order.get(chan_key(x), 0), not x[2]))
        lines = ["#EXTM3U"]
        for e, u, _ in out:
            lines += [e, u]
        open(os.path.join(root, name), "w", encoding="utf-8").write("\n".join(lines) + "\n")
        combined += out
        print(name, len(out), "revival", sum(1 for e, _, _ in out if group_of(e) == REVIVAL))
    seen, deduped = set(), []
    for e, u, ok in combined:
        k = u.split("?")[0].rstrip("/").lower()
        if k not in seen:
            seen.add(k); deduped.append((e, u, ok))
    deduped.sort(key=lambda x: group_of(x[0]) == REVIVAL)
    lines = ["#EXTM3U"]
    for e, u, _ in deduped:
        lines += [e, u]
    open(os.path.join(root, "all.m3u"), "w", encoding="utf-8").write("\n".join(lines) + "\n")
    print(f"all={len(deduped)} kept_alive={kept} moved_to_revival={moved} revived={revived} deleted=0")
    return 0

if __name__ == "__main__":
    sys.exit(main())
