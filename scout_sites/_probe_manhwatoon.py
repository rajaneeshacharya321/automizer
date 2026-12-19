import re, requests
H = {'User-Agent': 'Mozilla/5.0'}
h = requests.get('https://www.manhwatoon.com/manhwa/one-piece/chapter-1201/', headers=H, timeout=40)
print(h.status_code, len(h.text))
imgs = [u for u in re.findall(r'https://cdn\.manhwatoon\.com/[^"\' )]+', h.text)
        if re.search(r'(?i)\.(jpe?g|png|webp|avif)$', u) and '150x150' not in u and '300x300' not in u]
print(len(imgs), imgs[:2])
if imgs:
    r = requests.get(imgs[0], headers={**H, 'Referer': 'https://www.manhwatoon.com/'}, timeout=40)
    print(r.status_code, r.headers.get('content-type'), len(r.content), r.content[:8])
