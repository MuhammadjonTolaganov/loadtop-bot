# -*- coding: utf-8 -*-
"""
LoadTop yuk qidiruvchi.
- @LoadTop_Bot (Bot API) orqali boshqariladi va xabar yuboradi - faqat bot token kerak.
- Ochiq kanallarni (jimi_USPS, ben_usps ...) har 60 soniyada t.me/s/ sahifasidan o'qiydi.
- LOGIN_hamma_kanallar.bat orqali Telegram akkauntingizga kirsangiz, siz a'zo bo'lgan
  BARCHA kanal/guruhlarni ham real vaqtda o'qiydi (Telethon userbot).
Buyruqlar: /add, /list, /del N, /scan, /test, /help, /cancel
"""
import asyncio
import contextvars
import html
import json
import os
import re
import sys
import time
import traceback
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import loadparse as lp

BASE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.path.join(BASE, "config.json")
SEARCHES = os.path.join(BASE, "searches.json")
SEEN = os.path.join(BASE, "seen.json")
GEOCACHE = os.path.join(BASE, "geocache.json")
LOGFILE = os.path.join(BASE, "load_bot.log")
USER_SESSION = os.path.join(BASE, "user")
MEDIA_DIR = os.path.join(BASE, "media_tmp")
MEDIA_DONE = os.path.join(BASE, "media_done.json")
MEDIA_MAX = 20 * 1024 * 1024
MEDIA_KIND = {".png": "rasm", ".jpg": "rasm", ".jpeg": "rasm", ".webp": "rasm", ".bmp": "rasm",
              ".pdf": "PDF", ".xlsx": "Excel", ".xlsm": "Excel", ".csv": "Excel"}

BACKSCAN_HOURS = 3
POLL_SECONDS = 15
DEFAULT_PUBLIC = ["jimi_USPS", "ben_usps"]
UA = "LoadFinderBot/1.0 (personal dispatch tool)"

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:
    ET = None


def now_et():
    if ET:
        return datetime.now(ET).replace(tzinfo=None)
    return datetime.utcnow() - timedelta(hours=5)


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def log(msg):
    line = f"[{datetime.now():%H:%M:%S}] {msg}"
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        print(line.encode("ascii", "replace").decode(), flush=True)
    try:
        with open(LOGFILE, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d} {line}\n")
    except OSError:
        pass


def load_json(path, default):
    try:
        with open(path, encoding="utf-8-sig") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def http_get(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


# ------------------------------------------------------------------ Bot API
class BotAPI:
    def __init__(self, token):
        self.url = f"https://api.telegram.org/bot{token}/"

    def _call(self, method, params, timeout=30):
        data = json.dumps(params).encode("utf-8")
        req = urllib.request.Request(self.url + method, data=data,
                                     headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode("utf-8"))
            except Exception:
                return {"ok": False, "description": str(e)}

    async def call(self, method, http_timeout=30, **params):
        params = {k: v for k, v in params.items() if v is not None}
        try:
            return await asyncio.to_thread(self._call, method, params, http_timeout)
        except Exception as e:
            return {"ok": False, "description": f"{type(e).__name__}: {e}"}


    def send_photo(self, chat_id, png, caption=""):
        boundary = "----LoadTopBoundary7MA4YWxkTrZu0gW"
        CRLF = "\r\n"
        parts = []
        for k, v in (("chat_id", str(chat_id)), ("caption", caption)):
            parts.append((f'--{boundary}{CRLF}Content-Disposition: form-data; name="{k}"{CRLF}{CRLF}'
                          f'{v}{CRLF}').encode("utf-8"))
        parts.append((f'--{boundary}{CRLF}Content-Disposition: form-data; name="photo"; filename="qr.png"{CRLF}'
                      f'Content-Type: image/png{CRLF}{CRLF}').encode("utf-8") + png + CRLF.encode())
        parts.append(f"--{boundary}--{CRLF}".encode("utf-8"))
        req = urllib.request.Request(self.url + "sendPhoto", data=b"".join(parts),
                                     headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                return json.loads(e.read().decode("utf-8"))
            except Exception:
                return {"ok": False, "description": str(e)}
        except Exception as e:
            return {"ok": False, "description": str(e)}


# Haydovchi guruhlari (sarlavha "O/O ..." yoki "L/O ..." bilan boshlanadi) - avtomatik o'chirilgan
DRIVER_RE = re.compile(r"^\s*(O/O|L/O)\b", re.I)


def xlsx_rows(path):
    """Excel (.xlsx) ni kutubxonasiz o'qiydi: har bir satr -> 'a | b | c'."""
    import zipfile
    import xml.etree.ElementTree as ET
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    out = []
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter("{%s}t" % ns["m"])))
        sheets = sorted(n for n in z.namelist() if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
        for sh in sheets[:10]:
            for row in ET.fromstring(z.read(sh)).iter("{%s}row" % ns["m"]):
                cells = []
                for c in row.findall("m:c", ns):
                    v = c.find("m:v", ns)
                    t = c.get("t")
                    if t == "s" and v is not None:
                        val = shared[int(v.text)]
                    elif t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter("{%s}t" % ns["m"]))
                    else:
                        val = v.text if v is not None else ""
                        if val and re.fullmatch(r"4\d{4}(\.\d+)?", val):      # Excel sana raqami
                            try:
                                d = datetime(1899, 12, 30) + timedelta(days=float(val))
                                val = d.strftime("%m/%d/%Y %H:%M" if float(val) % 1 else "%m/%d/%Y")
                            except Exception:
                                pass
                    cells.append(str(val).strip())
                line = " | ".join(x for x in cells if x)
                if line:
                    out.append(line)
                if len(out) > 3000:
                    return out
    return out


def csv_rows(path):
    import csv
    with open(path, encoding="utf-8-sig", errors="replace", newline="") as f:
        return [" | ".join(c.strip() for c in r if c.strip()) for r in csv.reader(f)][:3000]


def ocr_rows(path):
    """Rasm/PDF -> matn qatorlari. Windows: o'rnatilgan Windows OCR (ocr.ps1).
    Linux: tesseract (+ PDF uchun pdftoppm). Ular bo'lmasa OCR o'tkazib yuboriladi."""
    import subprocess
    if os.name == "nt":
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                            os.path.join(BASE, "ocr.ps1"), path],
                           capture_output=True, timeout=180, creationflags=0x08000000)
        return [l.strip() for l in r.stdout.decode("utf-8", "replace").splitlines() if l.strip()]
    import shutil, glob, tempfile
    if not shutil.which("tesseract"):
        return []
    imgs, tmp = [path], None
    if path.lower().endswith(".pdf"):
        if not shutil.which("pdftoppm"):
            return []
        tmp = tempfile.mkdtemp(dir=MEDIA_DIR)
        subprocess.run(["pdftoppm", "-r", "200", "-l", "10", "-png", path, os.path.join(tmp, "p")],
                       capture_output=True, timeout=180)
        imgs = sorted(glob.glob(os.path.join(tmp, "p*.png")))
    out = []
    try:
        for img in imgs:
            r = subprocess.run(["tesseract", img, "stdout", "--psm", "6"], capture_output=True, timeout=180)
            out += [re.sub(r"\s{3,}", " | ", l.strip()) for l in r.stdout.decode("utf-8", "replace").splitlines()
                    if l.strip()]
    finally:
        if tmp:
            shutil.rmtree(tmp, ignore_errors=True)
    return out


_CELL_CITY = re.compile(r"^([A-Za-z][A-Za-z .'-]+?)\s+([A-Za-z]{2})(\s+\d{5})?$")


def _fix_cells(row):
    # "Commerce City CO" -> "Commerce City, CO" (jadval kataklarida vergul bo'lmasa)
    out = []
    for c in row.split(" | "):
        m = _CELL_CITY.match(c.strip())
        out.append(f"{m.group(1)}, {m.group(2).upper()}{m.group(3) or ''}" if m and "," not in c else c)
    return " | ".join(out)


def file_rows(path, kind):
    ext = os.path.splitext(path)[1].lower()
    if ext in (".xlsx", ".xlsm"):
        return [_fix_cells(r) for r in xlsx_rows(path)]
    if ext == ".csv":
        return [_fix_cells(r) for r in csv_rows(path)]
    return [_fix_ocr(r) for r in ocr_rows(path)]


def _fix_ocr(r):
    r = re.sub(r"(\d{1,2})[,.]'?(\d{1,2}/\d{2,4})", r"\1/\2", r)                 # 12,'10/26 -> 12/10/26
    r = re.sub(r"\b(\d{1,2}/\d{1,2}/\d{2})(\d{1,2})[:.]?(\d{2})\b", r"\1 \2:\3", r)  # 12/10/2614:00
    r = re.sub(r"\b(\d{1,2}:?\d{2})\.(\d{2})\b", r"\1:\2", r)
    r = re.sub(r"\b(\d{1,2})\.(\d{2})\b(?!\d)", r"\1:\2", r)                     # 14.00 -> 14:00
    r = re.sub(r"([A-Za-z][A-Za-z .]+) \| ([A-Z]{2})\b", r"\1, \2", r)             # CITY | ST
    return _fix_cells(r)


GROUP_MIN = 500          # shundan katta guruhlar = yuk e'lonlari guruhi (haydovchi chatlari ~60-150 kishi)
_ST = r"(?:A[LKZR]|C[AOT]|D[EC]|FL|GA|HI|I[DLNA]|K[SY]|LA|M[EDAINSOT]|N[EVHJMYCD]|O[HKR]|PA|RI|S[CD]|T[NX]|UT|V[TA]|W[AVIY])"
_ROUTE = re.compile(r"^\s*([A-Za-z][A-Za-z .'-]*?),?\s+(" + _ST + r")\b\.?\s*(?:\d{5})?\s*"
                    r"(?:to|>|->|=>|→|–|—|-)\s*([A-Za-z][A-Za-z .'-]*?),?\s+(" + _ST + r")\b", re.I)


def normalize_post(text, ref):
    """'Irving TX to Oklahoma City OK' -> PU/DEL qatorlari; 'PU: 0800 TODAY' -> aniq sana."""
    lines = text.splitlines()
    for i, l in enumerate(lines[:4]):
        m = _ROUTE.match(l)
        if m and m.group(2).upper() == m.group(2) or (m and m.group(2).isupper()):
            lines[i] = (f"PU: {m.group(1).strip()}, {m.group(2).upper()}\n"
                        f"DEL: {m.group(3).strip()}, {m.group(4).upper()}")
            break
    t = "\n".join(lines)
    t = re.sub(r"[ \t]+(DEL|DROP|DELIVERY|D/O)\s*:", r"\n\1:", t, flags=re.I)   # PU ... DEL ... bitta qatorda
    # "12.10 1700" / "12.11 0001" -> "12/10 17:00"
    t = re.sub(r"\b(1[0-2]|0?[1-9])\. ?([0-3]?\d)\s+([01]\d|2[0-3]):?([0-5]\d)\b", r"\1/\2 \3:\4", t)
    day = {"today": ref, "tonight": ref, "tomorrow": ref + timedelta(days=1), "tmrw": ref + timedelta(days=1)}

    def hhmm(x):
        x = x.replace(":", "")
        return f"{int(x[:-2]):02d}:{x[-2:]}" if len(x) in (3, 4) and int(x[:-2]) < 24 and int(x[-2:]) < 60 else None

    def sub_tw(m):
        d = day[m.group("w").lower()]
        h = hhmm(m.group("t"))
        return d.strftime("%m/%d/%Y") + (f" {h}" if h else "")
    t = re.sub(r"\b(?P<t>\d{1,2}:?\d{2})\s*(?P<w>today|tonight|tomorrow|tmrw)\b", sub_tw, t, flags=re.I)
    t = re.sub(r"\b(?P<w>today|tonight|tomorrow|tmrw)\s*(?:@|at)?\s*(?P<t>\d{1,2}:?\d{2})\b", sub_tw, t, flags=re.I)
    if not re.search(r"\d{1,2}/\d{1,2}", t):
        m = re.search(r"\b(today|tonight|tomorrow|tmrw)\b", t, re.I)
        if m:
            t += "\nPU date: " + day[m.group(1).lower()].strftime("%m/%d/%Y")
        elif re.search(r"\bready\s*(now|to go)\b", t, re.I):
            t += "\nPU date: " + ref.strftime("%m/%d/%Y")
    return t


def kb(rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for t, d in row] for row in rows]}


# ------------------------------------------------------------------ geocode
class Geo:
    def __init__(self):
        self.cache = load_json(GEOCACHE, {})
        self.lock = asyncio.Lock()
        self.last_nom = 0.0

    def _get(self, url):
        try:
            return json.loads(http_get(url, 15))
        except Exception:
            return None

    def _zippo_zip(self, z):
        d = self._get(f"https://api.zippopotam.us/us/{z}")
        if d and d.get("places"):
            p = d["places"][0]
            return float(p["latitude"]), float(p["longitude"])

    def _zippo_city(self, city, st):
        d = self._get("https://api.zippopotam.us/us/%s/%s" % (
            st.lower(), urllib.parse.quote(city.lower())))
        if d and d.get("places"):
            ps = d["places"]
            return (sum(float(p["latitude"]) for p in ps) / len(ps),
                    sum(float(p["longitude"]) for p in ps) / len(ps))

    def _nominatim(self, q):
        wait = 1.1 - (time.time() - self.last_nom)
        if wait > 0:
            time.sleep(wait)
        self.last_nom = time.time()
        d = self._get("https://nominatim.openstreetmap.org/search?" + urllib.parse.urlencode(
            {"q": q, "format": "json", "limit": 1, "countrycodes": "us"}))
        if d:
            return float(d[0]["lat"]), float(d[0]["lon"])

    def _lookup(self, city, st, z):
        r = None
        if z:
            r = self._zippo_zip(z)
        if not r and city and st:
            r = self._zippo_city(city, st) or self._nominatim(f"{city}, {st}, USA")
        if not r and z:
            r = self._nominatim(f"{z}, USA")
        return r

    async def locate(self, city, st, z=None):
        key = z or f"{(city or '').lower()},{(st or '').lower()}"
        if key in self.cache:
            v = self.cache[key]
            return tuple(v) if v else None
        async with self.lock:
            if key in self.cache:
                v = self.cache[key]
                return tuple(v) if v else None
            r = await asyncio.to_thread(self._lookup, city, st, z)
            self.cache[key] = list(r) if r else None
            save_json(GEOCACHE, self.cache)
            return r


# ------------------------------------------------------------------ state
def seed_searches():
    return {"next_id": 2, "items": [{
        "id": 1, "label": "Palmetto, GA", "lat": 33.5179, "lon": -84.6694, "radius": 300,
        "start": "2026-12-09T15:00", "end": "2026-12-10T12:00", "type": "ALL",
        "created": datetime.now().isoformat(timespec="seconds"),
    }]}


class State:
    def __init__(self):
        if not os.path.exists(SEARCHES):
            save_json(SEARCHES, seed_searches())
        self.s = load_json(SEARCHES, seed_searches())
        self.seen = load_json(SEEN, {})

    def save(self):
        save_json(SEARCHES, self.s)

    def save_seen(self):
        for k, v in self.seen.items():
            if len(v) > 5000:
                self.seen[k] = v[-4000:]
        save_json(SEEN, self.seen)

    @property
    def items(self):
        return self.s["items"]

    def add(self, item):
        item["id"] = self.s["next_id"]
        self.s["next_id"] += 1
        self.items.append(item)
        self.save()
        return item

    def remove(self, sid):
        before = len(self.items)
        self.s["items"] = [x for x in self.items if x["id"] != sid]
        self.seen.pop(str(sid), None)
        self.save()
        return len(self.items) < before


def tag(s):
    return f"#{s['id']} {s['label']} {s['radius']}mi"


def window_str(s):
    if not s.get("start"):
        return "istalgan vaqt"
    a = datetime.fromisoformat(s["start"])
    b = datetime.fromisoformat(s["end"])
    return f"{a:%m/%d %H:%M} → {b:%m/%d %H:%M}"


_TIME_ONLY = re.compile(r"^\s*(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?\s*$", re.I)


def _time_only(s):
    m = _TIME_ONLY.match(s)
    if not m:
        return None
    h, mi = int(m.group(1)), int(m.group(2) or 0)
    ap = (m.group(3) or "").lower().replace(".", "")
    if ap == "pm" and h < 12:
        h += 12
    elif ap == "am" and h == 12:
        h = 0
    if h > 23 or mi > 59:
        return None
    return h, mi


def parse_custom_window(text, now):
    """'15:00 - 12:00', 'bugun 18:00 - ertaga 10:00', '12/10 15:00 - 12/11 12:00'."""
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    t = text.strip().lower()
    t = re.sub(r"\b(soat|at|from|kechqurun|tonight|this evening|kech|ertalab|morning)\b", lambda m:
               " today pmflag " if m.group(1) in ("kechqurun", "tonight", "this evening", "kech") else " ", t)
    t = re.sub(r"\bgacha\b", " ", t)
    parts = re.split(r"\s*(?:\s-\s|-|–|—|\bto\b|\bdan\b|\buntil\b|\btill\b)\s*", t, maxsplit=1)
    if len(parts) != 2:
        return None
    DAY = re.compile(r"\b(today|bugun|bugungi|tomorrow|ertaga|ertangi)\b")

    def piece(p):
        day = None
        m = DAY.search(p)
        if m:
            day = 1 if m.group(1) in ("tomorrow", "ertaga", "ertangi") else 0
            p = DAY.sub(" ", p)
        pm = "pmflag" in p
        p = re.sub(r"\s+", " ", p.replace("pmflag", " ")).strip(" ,")
        tm = _time_only(p)
        if tm:
            if pm and tm[0] < 12 and not re.search(r"[ap]\.?m", p):
                tm = (tm[0] + 12, tm[1])
            return day, None, tm
        dts = lp.find_datetimes(p, now)
        if dts and dts[0][1]:
            return day, dts[0][0], None
        return None

    a, b = piece(parts[0]), piece(parts[1])
    if not a or not b:
        return None
    (da, dta, ta), (db, dtb, tb) = a, b
    # boshlanish
    if dta:
        s = dta
    else:
        sday = da if da is not None else (db if db == 0 else 0)
        s = today + timedelta(days=sday, hours=ta[0], minutes=ta[1])
    # tugash
    if dtb:
        e = dtb
    else:
        if db is not None and da is not None:
            base = today + timedelta(days=db)
        elif db == 1 and da is None:
            base = today + timedelta(days=1)
        else:
            base = s.replace(hour=0, minute=0)
        e = base + timedelta(hours=tb[0], minutes=tb[1])
    if e <= s:
        e += timedelta(days=1)
    if e <= s:
        return None
    return s, e


_PO_RE = re.compile(r"(?:^|[\s\-/(])(?:p/?o|power\s*only)(?=$|[\s,.;:)/-])|bring\s+(?:an?\s+)?empty|empty\s+(?:hjbt\S*|trailer\s+)?in(?:to)?\b"
                    r"|bobtail|trailer\s+(?:provided|on\s+site)|drop\s*(?:/|&|and)\s*hook\s+trailer\s+provided", re.I | re.M)
_VAN_RE = re.compile(r"dry\s*van|reefer|\bown\s+(?:53|trailer)|53\s*(?:ft|'|’|foot)?\s*(?:dry\s*)?van|\bvan\b", re.I)


def detect_equip(text):
    po, van = bool(_PO_RE.search(text)), bool(_VAN_RE.search(text))
    if po and not van:
        return "PO"
    if van and not po:
        return "VAN"
    if po and van:   # "53 dry van ... PO - bring empty" -> PO kuchliroq belgi
        return "PO" if re.search(r"power\s*only|bring\s+(?:an?\s+)?empty|(?:^|[\s\-])p/?o(?=$|[\s,.;:-])", text, re.I | re.M) else "VAN"
    return None


def equip_str(e):
    return {"ALL": "hammasi", "VAN": "VAN", "PO": "PO (Power Only)", None: "hammasi"}.get(e, e)


def type_str(t):
    return {"ALL": "hammasi", "SOLO": "SOLO", "TEAM": "TEAM"}.get(t, t)


# ------------------------------------------------------------------ public t.me/s scraper
POST_RE = re.compile(r'<div class="tgme_widget_message_wrap.*?data-post="([^"/]+)/(\d+)"(.*?)(?=<div class="tgme_widget_message_wrap|\Z)', re.S)
TEXT_RE = re.compile(r'<div class="tgme_widget_message_text[^"]*"[^>]*>(.*?)</div>', re.S)
TIME_RE = re.compile(r'<time datetime="([^"]+)"')
TITLE_RE = re.compile(r'<meta property="og:title" content="([^"]*)"')


def html_to_text(s):
    s = re.sub(r"<br\s*/?>", "\n", s)
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s)


def scrape_channel(ch):
    page = http_get(f"https://t.me/s/{ch}")
    tm = TITLE_RE.search(page)
    title = html.unescape(tm.group(1)) if tm else ch
    posts = []
    for m in POST_RE.finditer(page):
        body = m.group(3)
        t = TEXT_RE.search(body)
        if not t:
            continue
        dm = TIME_RE.search(body)
        dt = None
        if dm:
            try:
                dt = datetime.fromisoformat(dm.group(1)).astimezone(timezone.utc).replace(tzinfo=None)
            except ValueError:
                pass
        posts.append((int(m.group(2)), html_to_text(t.group(1)), dt))
    return title, posts


# ------------------------------------------------------------------ app
CUR = contextvars.ContextVar("cur", default=None)   # hozir kim bilan gaplashilyapti


class App:
    def __init__(self, cfg):
        self.cfg = cfg
        self.api = BotAPI(cfg["bot_token"])
        self.geo = Geo()
        self.st = State()
        self.owner = cfg.get("owner_id")
        self.convs = {}              # foydalanuvchi -> suhbat holati
        self.login = None
        self.pending = []
        self.user = None             # Telethon userbot (ixtiyoriy)
        self.pub_cache = {}          # ch -> {id: (text, dt)}
        self.pub_titles = {}
        self.titles = {}             # chat key -> title
        self.groups = {}             # katta yuk guruhlari -> adminlar
        self.media_done = load_json(MEDIA_DONE, {})   # o'qilgan fayllar

    # ---------- foydalanuvchilar
    @property
    def me(self):
        return CUR.get() or self.owner

    @property
    def conv(self):
        return self.convs.get(self.me)

    @conv.setter
    def conv(self, v):
        if v is None:
            self.convs.pop(self.me, None)
        else:
            self.convs[self.me] = v

    def users(self):
        return load_json(CONFIG, {}).get("users", {})

    def is_owner(self):
        return self.me == self.owner

    def my_items(self, uid=None):
        uid = uid or self.me
        return [x for x in self.st.items if x.get("uid", self.owner) == uid]

    # ---------- yuborish
    async def send(self, text, markup=None, to=None):
        chat = to or self.me
        if not chat:
            if len(self.pending) < 100:
                self.pending.append((text, markup))
            return False
        r = await self.api.call("sendMessage", chat_id=chat, text=text, parse_mode="HTML",
                                disable_web_page_preview=True, reply_markup=markup)
        if not r.get("ok"):
            log(f"!! Xabar yuborilmadi ({chat}): {r.get('description')}")
            if "parse" in str(r.get("description", "")).lower():
                await self.api.call("sendMessage", chat_id=chat, text=re.sub(r"<[^>]+>", "", text),
                                    disable_web_page_preview=True)
            return False
        return True

    # ---------- moslik
    def match(self, s, info, pu_ll):
        d = lp.haversine_mi(s["lat"], s["lon"], pu_ll[0], pu_ll[1])
        if d > s["radius"]:
            return None
        if s["type"] != "ALL" and info["type"] and info["type"] != s["type"]:
            return None
        eq = s.get("equip", "ALL")
        if eq == "PO" and info.get("equip") != "PO":
            return None             # PO qidiruvi: faqat aniq Power Only yuklar
        if eq == "VAN" and info.get("equip") == "PO":
            return None
        if s.get("start") and info["pu_dt"]:
            a = datetime.fromisoformat(s["start"])
            b = datetime.fromisoformat(s["end"])
            if info["pu_has_time"]:
                if not (a <= info["pu_dt"] <= b):
                    return None
            elif not (a.date() <= info["pu_dt"].date() <= b.date()):
                return None
        return d

    # ---------- o'chirilgan chatlar
    def mute_state(self):
        cfg = load_json(CONFIG, {})
        return cfg.get("muted", {}), cfg.get("unmuted", {})

    def is_muted(self, key, title):
        muted, unmuted = self.mute_state()
        if key in muted:
            return True
        if key in unmuted:
            return False
        return bool(DRIVER_RE.match(title or ""))

    def set_mute(self, key, title, on):
        cfg = load_json(CONFIG, {})
        muted, unmuted = cfg.setdefault("muted", {}), cfg.setdefault("unmuted", {})
        if on:
            unmuted.pop(key, None)
            muted[key] = title
        else:
            muted.pop(key, None)
            unmuted[key] = title
        save_json(CONFIG, cfg)
        self.titles[key] = title

    async def process(self, text, title, url, searches, key=None, via=None):
        if not text or len(text) < 15 or not searches:
            return 0
        if key and self.is_muted(key, title):
            return 0
        if key:
            self.titles[key] = title
        info = lp.parse_post(normalize_post(text, now_et()), now_et())
        if not info:
            return 0
        info["equip"] = detect_equip(text)
        cands = [(info["pu_city"], info["pu_state"], info["pu_zip"])] + list(info.get("pu_alts") or [])
        pts = []
        for cty, st, z in cands:
            p = await self.geo.locate(cty, st, z)
            if p:
                pts.append(((cty, st, z), p))
        if not pts:
            return 0
        lkey = info["load_id"] or "h:%s|%s|%s|%s" % (
            info["pu_city"], info["pu_state"], info["pu_str"], info["del_city"])
        n = 0
        for s in searches:
            best = None
            for (cty, st, z), p in pts:
                d = self.match(s, info, p)
                if d is not None and (best is None or d < best[0]):
                    best = (d, cty, st, z)
            if best is None:
                continue
            d = best[0]
            info = dict(info, pu_city=best[1], pu_state=best[2], pu_zip=best[3])
            seen = self.st.seen.setdefault(str(s["id"]), [])
            if lkey in seen:
                continue
            seen.append(lkey)
            self.st.save_seen()
            to = s.get("uid", self.owner)
            rows = []
            if url and url.startswith("https://t.me/"):
                rows.append([{"text": "📢 Postni ochish", "url": url}])
            if key and to == self.owner:
                rows.append([{"text": "🔕 Bu kanalni o'chirish", "callback_data": f"mute:{key}"}])
            await self.send(self.render(s, info, d, title, url, text, via),
                            {"inline_keyboard": rows} if rows else None, to=to)
            log(f"Yuk yuborildi: {tag(s)} | {lkey} | {info['pu_city']}, {info['pu_state']} | {title}")
            n += 1
        return n

    def render(self, s, info, dist, title, url, text, via=None):
        e = html.escape
        def place(c, st, z):
            return (f"{(c or '').upper()}, {st}" + (f" {z}" if z else "")) if c else (z or "?")
        lines = []
        lines.append(f"<b>New Load Bid: {e(info['load_id'])}</b>" if info["load_id"] else "<b>New Load</b>")
        if info["miles"]:
            lines.append(f"Distance: {info['miles']:,.1f} miles")
        def dt(d, has_time, fallback):
            if not d:
                return fallback or "?"
            return d.strftime("%m/%d/%Y %I:%M %p") if has_time else d.strftime("%m/%d/%Y")
        lines.append(f"Pickup: {e(dt(info['pu_dt'], info['pu_has_time'], info['pu_str']))}")
        if info["del_str"]:
            lines.append(f"Delivery: {e(info['del_str'])}")
        lines.append("🚛Stops:")
        lines.append(f"Stop 1: {e(place(info['pu_city'], info['pu_state'], info['pu_zip']))}")
        if info["del_city"] or info.get("del_zip"):
            lines.append(f"Stop 2: {e(place(info['del_city'], info['del_state'], info.get('del_zip')))}")
        lines.append("🚚 Uskuna: " + (info.get("equip") or "aniqlanmadi"))
        tags = [t for t in (info["pu_state"], info["type"], info.get("equip")) if t]
        if tags:
            lines.append(" ".join("#" + e(t) for t in tags))
        src = f"📢 {e(title or '?')}" + (f" <i>({e(via)}dan o'qildi)</i>" if via else "")
        if url:
            src += f' · <a href="{e(url)}">postni ochish</a>'
        lines += ["", f"🔎 {e(tag(s))} · {dist:.0f} mi uzoqlikda", src]
        if not info["load_id"] or "New Load Bid" not in text:
            body = text if len(text) < 1500 else text[:1500] + "…"
            lines.append(f"<blockquote expandable>{e(body)}</blockquote>")
        return "\n".join(lines)

    # ---------- ochiq kanallar
    async def poll_public(self, searches=None):
        chans = self.cfg.get("public_channels", DEFAULT_PUBLIC)
        cutoff = utcnow() - timedelta(hours=BACKSCAN_HOURS)
        hits = 0
        for ch in chans:
            try:
                title, posts = await asyncio.to_thread(scrape_channel, ch)
            except Exception as ex:
                log(f"  {ch}: o'qib bo'lmadi ({type(ex).__name__})")
                continue
            self.pub_titles[ch] = title
            cache = self.pub_cache.setdefault(ch, {})
            for pid, text, dt in posts:
                if dt and dt < cutoff:
                    continue
                new = pid not in cache
                cache[pid] = (text, dt)
                if new or searches is not None:
                    hits += await self.process(text, title, f"https://t.me/{ch}/{pid}",
                                               searches if searches is not None else list(self.st.items),
                                               key=f"p:{ch.lower()}")
            for pid in [p for p, (_, dt) in cache.items() if dt and dt < cutoff]:
                cache.pop(pid, None)
        return hits

    async def public_loop(self):
        polls, last_beat = 0, time.time()
        while True:
            try:
                await self.poll_public()
                polls += 1
            except Exception:
                log("Ochiq kanal xatosi:\n" + traceback.format_exc())
            if time.time() - last_beat >= 600:
                log(f"Ishlayapti: oxirgi 10 daqiqada {polls} marta tekshirildi, "
                    f"{len(self.st.items)} ta faol qidiruv.")
                polls, last_beat = 0, time.time()
            await asyncio.sleep(POLL_SECONDS)

    # ---------- userbot (ixtiyoriy, hamma kanallar)
    async def try_userbot(self):
        if self.user or not (self.cfg.get("api_id") and self.cfg.get("api_hash")):
            return False
        if not os.path.exists(USER_SESSION + ".session"):
            return False
        try:
            from telethon import TelegramClient, events
        except ImportError:
            return False
        try:
            c = TelegramClient(USER_SESSION, int(self.cfg["api_id"]), self.cfg["api_hash"])
            await c.connect()
            if not await c.is_user_authorized():
                await c.disconnect()
                return False
            me = await c.get_me()
        except Exception as ex:
            log(f"Userbot ulanmadi: {ex}")
            return False
        self.user = c
        c.add_event_handler(self.on_user_post, events.NewMessage(incoming=True))
        log(f"Barcha yuk kanallari rejimi YOQILDI: {me.first_name} (id {me.id})")
        await self.send(f"🟢 Obuna bo'lgan barcha yuk kanallari kuzatilmoqda, guruhlar emas ({html.escape(me.first_name or '')} akkaunti).")
        await self.refresh_groups()
        asyncio.create_task(self.user_backscan(list(self.st.items)))
        return True

    async def refresh_groups(self):
        """Katta yuk guruhlari va ularning adminlari (faqat adminlar e'loni o'qiladi)."""
        if not self.user:
            return
        groups = {}
        try:
            async for dlg in self.user.iter_dialogs():
                e = dlg.entity
                if not (dlg.is_group and getattr(e, "megagroup", False)):
                    continue
                if (getattr(e, "participants_count", 0) or 0) < GROUP_MIN or DRIVER_RE.match(dlg.name or ""):
                    continue
                groups[dlg.id] = None      # katta yuk guruhida hamma e'loni o'qiladi
                self.titles[str(dlg.id)] = dlg.name
        except Exception:
            log("Guruhlar ro'yxati xatosi:\n" + traceback.format_exc())
            return
        self.groups = groups
        log("Yuk guruhlari: " + (", ".join(self.titles.get(str(k), str(k)) for k in groups) or "yo'q"))

    def group_ok(self, chat_id, sender_id):
        if chat_id not in self.groups:
            return False
        admins = self.groups[chat_id]
        return admins is None or sender_id in admins

    async def userbot_watch(self):
        n = 0
        while True:
            n += 1
            if self.user and n % 30 == 0:
                await self.refresh_groups()
            if not self.user and not self.login:
                self.cfg.update({k: v for k, v in load_json(CONFIG, {}).items() if k in ("api_id", "api_hash")})
                await self.try_userbot()
            await asyncio.sleep(60)

    def tg_link(self, chat, msg_id):
        un = getattr(chat, "username", None)
        if un:
            return f"https://t.me/{un}/{msg_id}"
        if getattr(chat, "megagroup", False) or getattr(chat, "broadcast", False):
            return f"https://t.me/c/{chat.id}/{msg_id}"
        return None

    async def process_media(self, m, title, url, searches, key):
        """Postdagi rasm / PDF / Excel ichidagi yuk ro'yxatini o'qib, har bir satrni tekshiradi."""
        if not m or not m.media or not searches or self.is_muted(key, title):
            return 0
        f = m.file
        if not f:
            return 0
        ext = (f.ext or "").lower()
        if m.photo:
            ext = ".jpg"
        kind = MEDIA_KIND.get(ext)
        if not kind or (f.size or 0) > MEDIA_MAX:
            return 0
        if getattr(m, "sticker", None) or getattr(m, "gif", None) or getattr(m, "video", None):
            return 0
        mid = f"{key}:{m.id}"
        done = self.media_done
        if mid in done:
            return 0
        done[mid] = int(time.time())
        if len(done) > 5000:
            for k in sorted(done, key=done.get)[:1000]:
                done.pop(k, None)
        save_json(MEDIA_DONE, done)
        os.makedirs(MEDIA_DIR, exist_ok=True)
        path = os.path.join(MEDIA_DIR, f"m{abs(hash(mid))}{ext}")
        hits = 0
        try:
            await self.user.download_media(m, file=path)
            rows = await asyncio.to_thread(file_rows, path, kind)
            log(f"{kind} o'qildi: {title} #{m.id} - {len(rows)} qator")
            header = ""
            for i, row in enumerate(rows):
                if i == 0 and not re.search(r"\d", row):
                    header = row
                    continue
                txt = row.upper() if kind == "rasm" or kind == "PDF" else row
                if header and len(txt) >= 15:
                    txt = txt + "\n(" + header + ")"
                hits += await self.process(txt, title, url, searches, key=key, via=kind)
        except Exception as ex:
            log(f"{kind} o'qib bo'lmadi ({title} #{m.id}): {type(ex).__name__}: {ex}")
        finally:
            try:
                os.remove(path)
            except OSError:
                pass
        return hits

    async def on_user_post(self, event):
        try:
            if not event.is_channel:
                return
            chat = await event.get_chat()
            if not getattr(chat, "broadcast", False) and not self.group_ok(event.chat_id, event.sender_id):
                return          # kichik guruhlar (haydovchi/kompaniya chatlari) kuzatilmaydi
            title, url = getattr(chat, "title", "?"), self.tg_link(chat, event.message.id)
            await self.process(event.message.message or "", title, url, list(self.st.items),
                               key=str(event.chat_id))
            await self.process_media(event.message, title, url, list(self.st.items), str(event.chat_id))
        except Exception:
            log("Post xatosi:\n" + traceback.format_exc())

    async def user_backscan(self, searches):
        if not self.user or not searches:
            return 0
        from telethon.errors import RPCError
        cutoff = utcnow() - timedelta(hours=BACKSCAN_HOURS)
        chats = posts = hits = 0
        try:
            async for dlg in self.user.iter_dialogs():
                is_grp = dlg.id in self.groups
                if not (dlg.is_channel and getattr(dlg.entity, "broadcast", False)) and not is_grp:
                    continue
                if dlg.date and dlg.date.replace(tzinfo=None) < cutoff:
                    continue
                if self.is_muted(str(dlg.id), dlg.name):
                    continue
                chats += 1
                try:
                    async for m in self.user.iter_messages(dlg.entity, limit=400):
                        if m.date.replace(tzinfo=None) < cutoff:
                            break
                        if is_grp and not self.group_ok(dlg.id, m.sender_id):
                            continue
                        posts += 1
                        url = self.tg_link(dlg.entity, m.id)
                        hits += await self.process(m.message or "", dlg.name, url, searches,
                                                   key=str(dlg.id))
                        hits += await self.process_media(m, dlg.name, url, searches, str(dlg.id))
                except RPCError as ex:
                    log(f"  {dlg.name}: o'qib bo'lmadi ({type(ex).__name__})")
        except Exception:
            log("Skan xatosi:\n" + traceback.format_exc())
        log(f"Akkaunt skani: {chats} kanal, {posts} post, {hits} mos.")
        await self.send(f"✅ Kanallar skani ({BACKSCAN_HOURS} soat): {chats} ta yuk kanali, "
                        f"{posts} post, {hits} ta mos yuk.")
        return hits

    async def backscan(self, searches):
        h = await self.poll_public(searches)
        chans = ", ".join(self.cfg.get("public_channels", DEFAULT_PUBLIC))
        await self.send(f"✅ Ochiq kanallar skani ({chans}, oxirgi {BACKSCAN_HOURS} soat): {h} ta mos yuk.")
        if self.user:
            await self.user_backscan(searches)

    async def expiry_loop(self):
        while True:
            now = now_et()
            for s in list(self.st.items):
                if s.get("end") and datetime.fromisoformat(s["end"]) < now:
                    self.st.remove(s["id"])
                    log(f"Muddati tugadi: {tag(s)}")
                    await self.send(f"⌛ Qidiruv muddati tugadi va o'chirildi: <b>{html.escape(tag(s))}</b>",
                                    to=s.get("uid", self.owner))
            await asyncio.sleep(300)

    # ---------- bot buyruqlari
    HELP = ("<b>LoadTop yuk qidiruvchi</b>\n\n"
            "/add — yangi qidiruv qo'shish\n"
            "/list — qidiruvlar ro'yxati\n"
            "/edit N — N-qidiruvni o'zgartirish (vaqt, radius, joy, turi)\n"
            "/del N — N-raqamli qidiruvni o'chirish\n"
            "/scan — oxirgi 3 soatni qayta tekshirish\n"
            "/chats — o'chirilgan kanallar (qayta yoqish)\n"
            "/users — foydalanuvchilar (qo'shish/o'chirish)\n"
            "/login — obuna bo'lgan barcha yuk kanallarini ulash (Telegram akkauntga kirish)\n"
            "/test — sinov xabari\n"
            "/cancel — joriy amalni bekor qilish\n\n"
            "Har bir qidiruv bo'yicha yuklar alohida xabar bo'lib keladi (#raqam bilan).\n"
            "Vaqt postdagi PU vaqti (yuk olinadigan joy mahalliy vaqti) bilan solishtiriladi.")

    def list_text(self):
        if not self.my_items():
            return "Hozircha qidiruv yo'q. /add bilan qo'shing."
        out = ["<b>Qidiruvlar:</b>"]
        for s in self.my_items():
            out.append(f"<b>#{s['id']}</b> {html.escape(s['label'])} — {s['radius']} mi — "
                       f"{window_str(s)} — {type_str(s['type'])} — {equip_str(s.get('equip', 'ALL'))}")
        out.append("\nO'chirish: /del N")
        return "\n".join(out)

    def mode_text(self):
        chans = ", ".join(self.cfg.get("public_channels", DEFAULT_PUBLIC))
        if self.user:
            return f"Kuzatuv: siz obuna bo'lgan BARCHA yuk kanallari + katta yuk guruhlari (Spot Loads kabi) + {chans}"
        return (f"Kuzatuv: {chans} (har {POLL_SECONDS} s).\n"
                "Barcha yuk kanallari uchun botga /login yozing.")

    async def bot_loop(self):
        await self.api.call("deleteWebhook")
        me = await self.api.call("getMe")
        if not me.get("ok"):
            log(f"!! Bot token ishlamadi: {me.get('description')}. config.json dagi bot_token ni tekshiring.")
            raise SystemExit(1)
        log(f"Bot: @{me['result']['username']}")
        if not self.owner:
            log(f"==> Telegramda @{me['result']['username']} ni oching va START bosing.")
        offset = None
        while True:
            r = await self.api.call("getUpdates", http_timeout=65, offset=offset, timeout=50)
            if not r.get("ok"):
                await asyncio.sleep(5)
                continue
            for u in r["result"]:
                offset = u["update_id"] + 1
                try:
                    if "message" in u:
                        await self.on_message(u["message"])
                    elif "callback_query" in u:
                        await self.on_callback(u["callback_query"])
                except Exception:
                    log("Buyruq xatosi:\n" + traceback.format_exc())

    async def on_message(self, m):
        if m.get("chat", {}).get("type") != "private":
            return
        uid = m["from"]["id"]
        if not self.owner:
            self.owner = uid
            cfg = load_json(CONFIG, {})
            cfg["owner_id"] = uid
            save_json(CONFIG, cfg)
            log(f"Egasi saqlandi: {m['from'].get('first_name')} (id {uid})")
            await self.send("✅ Siz bot egasi sifatida saqlandingiz.\n\n" + self.mode_text())
            for t, mk in self.pending:
                await self.send(t, mk)
            self.pending = []
        CUR.set(uid)
        text = (m.get("text") or "").strip()
        low = text.lower()
        cmd = low.split()[0].split("@")[0] if low.startswith("/") else None
        if uid != self.owner:
            if str(uid) not in self.users():
                await self.access_request(m["from"])
                return
            if cmd in ("/login", "/chats", "/unmute", "/users"):
                await self.send("Bu buyruq faqat bot egasi uchun.")
                return
        elif cmd == "/users":
            await self.send_users()
            return

        if cmd == "/cancel" and self.login:
            await self.login_abort("Login bekor qilindi.")
            return
        if cmd == "/login":
            await self.login_start()
            return
        if self.login and not cmd:
            await self.login_step(m, text)
            return

        if cmd in ("/start", "/help"):
            self.conv = None
            if self.is_owner():
                await self.send(self.HELP + "\n\n" + self.mode_text() + "\n\n" + self.list_text())
            else:
                await self.send(self.HELP_USER + "\n\n" + self.list_text())
        elif cmd == "/cancel":
            self.conv = None
            await self.send("Bekor qilindi.")
        elif cmd in ("/chats", "/unmute"):
            await self.send_chats()
        elif cmd == "/list":
            await self.send(self.list_text())
        elif cmd == "/del":
            parts = text.split()
            if len(parts) < 2 or not parts[1].lstrip("#").isdigit():
                await self.send("Masalan: /del 1\n\n" + self.list_text())
                return
            sid = int(parts[1].lstrip("#"))
            ok = any(x["id"] == sid for x in self.my_items()) and self.st.remove(sid)
            await self.send(f"#{sid} o'chirildi." if ok else f"#{sid} topilmadi.")
        elif cmd == "/scan":
            await self.send("Tekshiryapman…")
            asyncio.create_task(self.backscan(self.my_items()))
        elif cmd == "/test":
            await self.send(
                "🔎 <b>#TEST Palmetto, GA 300mi</b>\n📢 Manba: <b>USPS Live Bids by ( Jimi )</b> · postni ochish\n"
                "🚚 <b>SOLO · 134000000</b>\n"
                "📍 PU: <b>Atlanta, GA</b> — 26 mi uzoqlikda\n⏰ PU vaqti: Dec 9, 4:00 PM ET\n"
                "🏁 DEL: Dallas, TX\n📢 Sinov\n\n<blockquote>Bu sinov xabari — bot ishlayapti ✅</blockquote>")
        elif cmd == "/edit":
            parts = text.split()
            sid = int(parts[1].lstrip("#")) if len(parts) > 1 and parts[1].lstrip("#").isdigit() else None
            if sid is None and len(self.my_items()) == 1:
                sid = self.my_items()[0]["id"]
            item = next((x for x in self.my_items() if x["id"] == sid), None)
            if not item:
                await self.send("Qaysi qidiruv? Masalan: /edit 1\n\n" + self.list_text())
                return
            self.conv = dict(item, step="edit_menu", edit=True)
            await self.send(f"✏️ <b>{html.escape(tag(item))}</b>\nVaqt: {window_str(item)} · "
                            f"Turi: {type_str(item['type'])} · Uskuna: {equip_str(item.get('equip', 'ALL'))}"
                            "\n\nNimani o'zgartiramiz?",
                            kb([[("⏰ Vaqt oralig'i", "e:window"), ("📏 Radius", "e:radius")],
                                [("📍 Joy", "e:loc"), ("👥 SOLO/TEAM", "e:type")],
                                [("🚛 VAN / PO", "e:equip")]]))
        elif cmd == "/add":
            self.conv = {"step": "loc"}
            await self.send("📍 Yuk olinadigan joy (pickup) qayer?\n"
                            "Masalan: <code>Palmetto, GA</code> yoki ZIP <code>30268</code>")
        elif self.conv:
            await self.conv_text(text)
        elif cmd:
            await self.send("Noma'lum buyruq. /help")
        else:
            await self.send("Yangi qidiruv: /add · Ro'yxat: /list · Yordam: /help")

    async def conv_text(self, text):
        c = self.conv
        if c["step"] == "loc":
            p = lp.parse_location_input(text)
            if not p:
                await self.send("Tushunmadim. <code>Shahar, ST</code> yoki 5 xonali ZIP yozing.")
                return
            ll = await self.geo.locate(p["city"], p["state"], p["zip"])
            if not ll:
                await self.send("Bu joyni xaritada topolmadim. Boshqacha yozib ko'ring.")
                return
            c["lat"], c["lon"] = ll
            c["label"] = f"{p['city']}, {p['state']}" if p["city"] else p["zip"]
            if c.get("edit"):
                await self.finish_edit()
                return
            c["step"] = "radius"
            await self.send(f"✅ {html.escape(c['label'])}\n\n📏 Radius necha mil? (raqam yozing yoki tanlang)",
                            kb([[(f"{r} mi", f"r:{r}") for r in (100, 200, 300)],
                                [(f"{r} mi", f"r:{r}") for r in (400, 500, 750)]]))
        elif c["step"] == "radius":
            t = re.sub(r"[^\d]", "", text)
            if not t or not 1 <= int(t) <= 3000:
                await self.send("Radiusni raqamda yozing, masalan 300.")
                return
            await self.set_radius(int(t))
        elif c["step"] in ("custom", "window"):
            w = parse_custom_window(text, now_et())
            if not w:
                await self.send("Tushunmadim. Masalan:\n<code>15:00 - 12:00</code>\n"
                                "<code>bugun 18:00 - ertaga 10:00</code>\n<code>12/10 15:00 - 12/11 12:00</code>")
                return
            await self.set_window(w[0], w[1])
        else:
            await self.send("Tugmalardan birini bosing yoki /cancel.")

    async def set_radius(self, r):
        self.conv["radius"] = r
        if self.conv.get("edit"):
            await self.finish_edit()
            return
        await self.ask_window(f"📏 {r} mi\n\n")

    async def ask_window(self, prefix=""):
        self.conv["step"] = "window"
        await self.send(prefix + "⏰ PU vaqt oralig'i? Tugmani bosing yoki o'zingiz yozing, masalan:\n"
                        "<code>7 pm to 7 am today</code> · <code>15:00 - 12:00</code> · "
                        "<code>bugun 18:00 - ertaga 10:00</code>",
                        kb([[("Bugun kechqurun + ertaga ertalab", "w:eve")],
                            [("Bugun", "w:today"), ("Ertaga", "w:tom")],
                            [("Istalgan vaqt", "w:any"), ("Boshqa (yozaman)", "w:custom")]]))

    async def set_window(self, a, b):
        c = self.conv
        c["start"] = a.isoformat(timespec="minutes") if a else None
        c["end"] = b.isoformat(timespec="minutes") if b else None
        if c.get("edit"):
            await self.finish_edit()
            return
        await self.ask_type(f"⏰ {window_str(c)}\n\n")

    async def ask_type(self, prefix=""):
        c = self.conv
        c["step"] = "type"
        await self.send(prefix + "🚚 Qaysi turdagi yuk?",
                        kb([[("SOLO", "t:SOLO"), ("TEAM", "t:TEAM"), ("Hammasi", "t:ALL")]]))

    async def ask_equip(self, prefix=""):
        c = self.conv
        c.setdefault("equip", "ALL")
        c["step"] = "equip"
        await self.send(prefix + "🚛 Uskuna turi?\n<b>VAN</b> — o'z treyleringiz bilan (dry van)\n"
                        "<b>PO</b> — Power Only (treyler beriladi / bring empty)",
                        kb([[("VAN", "q:VAN"), ("PO", "q:PO"), ("Hammasi", "q:ALL")]]))

    async def on_callback(self, q):
        await self.api.call("answerCallbackQuery", callback_query_id=q["id"])
        uid = q["from"]["id"]
        if uid != self.owner and str(uid) not in self.users():
            return
        CUR.set(uid)
        data = q.get("data", "")
        admin = data.split(":", 1)[0] in ("mute", "um", "ua", "ur", "ud")
        if admin and uid != self.owner:
            return
        if data[:3] in ("ua:", "ur:", "ud:"):
            await self.user_action(data[:2], int(data[3:]))
            return
        if data.startswith("mute:") or data.startswith("um:"):
            on = data.startswith("mute:")
            key = data.split(":", 1)[1]
            title = self.titles.get(key) or self.mute_state()[0].get(key) or key
            self.set_mute(key, title, on)
            log(("Chat o'chirildi: " if on else "Chat yoqildi: ") + title)
            if on:
                await self.send(f"🔕 <b>{html.escape(title)}</b> o'chirildi, undan endi yuk kelmaydi.\n"
                                "Qayta yoqish: /chats",
                                kb([[("↩️ Bekor qilish", f"um:{key}")]]))
            else:
                await self.send(f"🔔 <b>{html.escape(title)}</b> yana kuzatilmoqda.")
            return
        c = self.conv
        if not c:
            await self.send("Bu suhbat tugagan. Yangi qidiruv: /add")
            return
        if data.startswith("e:") and c["step"] == "edit_menu":
            k = data[2:]
            if k == "window":
                await self.ask_window()
            elif k == "radius":
                c["step"] = "radius"
                await self.send(f"Hozir: {c['radius']} mi. Yangi radius?",
                                kb([[(f"{r} mi", f"r:{r}") for r in (100, 200, 300)],
                                    [(f"{r} mi", f"r:{r}") for r in (400, 500, 750)]]))
            elif k == "loc":
                c["step"] = "loc"
                await self.send("📍 Yangi joy? Masalan <code>Palmetto, GA</code> yoki <code>30268</code>")
            elif k == "type":
                await self.ask_type()
            elif k == "equip":
                await self.ask_equip()
        elif data.startswith("t:") and c["step"] == "type" and c.get("edit"):
            c["type"] = data[2:]
            await self.finish_edit()
        elif data.startswith("r:") and c["step"] == "radius":
            await self.set_radius(int(data[2:]))
        elif data.startswith("w:") and c["step"] == "window":
            today = now_et().replace(hour=0, minute=0, second=0, microsecond=0)
            k = data[2:]
            if k == "eve":
                await self.set_window(today.replace(hour=15), today + timedelta(days=1, hours=12))
            elif k == "today":
                await self.set_window(today, today.replace(hour=23, minute=59))
            elif k == "tom":
                t = today + timedelta(days=1)
                await self.set_window(t, t.replace(hour=23, minute=59))
            elif k == "any":
                await self.set_window(None, None)
            elif k == "custom":
                c["step"] = "custom"
                await self.send("⏰ Vaqt oralig'ini yozing (24 soatlik, PU joyining mahalliy vaqti). Masalan:\n"
                                "<code>15:00 - 12:00</code>  (bugun 15:00 dan ertaga 12:00 gacha)\n"
                                "<code>bugun 18:00 - ertaga 10:00</code>\n"
                                "<code>12/10 15:00 - 12/11 12:00</code>")
        elif data.startswith("t:") and c["step"] == "type":
            c["type"] = data[2:]
            await self.ask_equip(f"👥 {type_str(c['type'])}\n\n")
        elif data.startswith("q:") and c["step"] == "equip" and c.get("edit"):
            c["equip"] = data[2:]
            await self.finish_edit()
        elif data.startswith("q:") and c["step"] == "equip":
            item = {k: c[k] for k in ("label", "lat", "lon", "radius", "start", "end", "type")}
            item["equip"] = data[2:]
            item["uid"] = self.me
            item["created"] = datetime.now().isoformat(timespec="seconds")
            item = self.st.add(item)
            self.conv = None
            await self.send(f"✅ Qidiruv qo'shildi: <b>{html.escape(tag(item))}</b>\n"
                            f"Vaqt: {window_str(item)} · Turi: {type_str(item['type'])} · "
                            f"Uskuna: {equip_str(item['equip'])}\n\n"
                            f"Oxirgi {BACKSCAN_HOURS} soatdagi postlarni tekshiryapman…")
            asyncio.create_task(self.backscan([item]))

    # ---------- /login: Telegram akkauntga bot chati orqali kirish
    async def delete_msg(self, m):
        r = await self.api.call("deleteMessage", chat_id=m["chat"]["id"], message_id=m["message_id"])
        return bool(r.get("ok"))

    async def login_abort(self, text):
        lg, self.login = self.login, None
        c = (lg or {}).get("client")
        t = (lg or {}).get("task")
        if t and t is not asyncio.current_task():
            t.cancel()
        if c:
            try:
                await c.disconnect()
            except Exception:
                pass
        await self.send(text)

    async def login_start(self):
        if self.user:
            await self.send("✅ Akkaunt allaqachon ulangan, barcha yuk kanallari kuzatilmoqda.")
            return
        if self.login:
            await self.login_abort("Oldingi login bekor qilindi.")
        cfg = load_json(CONFIG, {})
        self.login = {"step": "api_id"}
        if str(cfg.get("api_id", "")).isdigit() and len(cfg.get("api_hash", "")) >= 20:
            self.login.update(api_id=int(cfg["api_id"]), api_hash=cfg["api_hash"])
            await self.send("🔐 <b>Telegram akkauntga kirish (QR-kod orqali)</b>\napi_id/api_hash saqlangan.")
            await self.login_qr_begin()
            return
        await self.send("🔐 <b>Telegram akkauntga kirish</b> (hamma kanal va guruhlarni o'qish uchun)\n\n"
                        "my.telegram.org → Development Tools sahifasidagi qiymatlar kerak.\n\n"
                        "1/3 · <b>api_id</b> ni yozing (faqat raqam):\n(bekor qilish: /cancel)")

    async def login_step(self, m, text):
        from telethon import errors
        lg = self.login
        step = lg["step"]
        if step == "api_id":
            v = re.sub(r"\D", "", text)
            if not v:
                await self.send("api_id faqat raqamlardan iborat. Qaytadan yozing:")
                return
            lg["api_id"] = int(v)
            lg["step"] = "api_hash"
            await self.send("2/3 · <b>api_hash</b> ni yozing (32 ta harf/raqam).\n"
                            "Xabaringizni men darhol chatdan o'chirib qo'yaman.")
        elif step == "api_hash":
            ok = await self.delete_msg(m)
            v = re.sub(r"[^0-9a-fA-F]", "", text)
            if len(v) != 32:
                await self.send("api_hash 32 belgidan iborat bo'lishi kerak. Qaytadan yozing:")
                return
            lg["api_hash"] = v.lower()
            cfg = load_json(CONFIG, {})       # qayta so'ramaslik uchun saqlab qo'yamiz
            cfg["api_id"], cfg["api_hash"] = lg["api_id"], lg["api_hash"]
            save_json(CONFIG, cfg)
            if ok:
                await self.send("🗑 api_hash chatdan o'chirildi.")
            await self.login_qr_begin()
        elif step == "qr":
            await self.send("QR-kodni telefoningizdagi Telegram bilan skanerlang (yuqoridagi rasm). "
                            "Bekor qilish: /cancel")
        elif step == "password":
            ok = await self.delete_msg(m)
            try:
                await lg["client"].sign_in(password=text)
            except errors.PasswordHashInvalidError:
                await self.send(("🗑 O'chirildi. " if ok else "") + "❌ Parol noto'g'ri. Qaytadan yozing:")
                return
            except errors.FloodWaitError as e:
                await self.login_abort(f"⏳ Juda ko'p urinish. {e.seconds // 60 + 1} daqiqadan keyin /login qiling.")
                return
            await self.login_done(("🗑 Parol chatdan o'chirildi.\n" if ok else ""))

    async def login_qr_begin(self):
        from telethon import TelegramClient, errors
        lg = self.login
        lg["step"] = "qr"
        try:
            c = TelegramClient(USER_SESSION, lg["api_id"], lg["api_hash"])
            await c.connect()
            if await c.is_user_authorized():
                lg["client"] = c
                await self.login_done()
                return
            qr = await c.qr_login()
        except errors.ApiIdInvalidError:
            cfg = load_json(CONFIG, {})
            cfg.pop("api_id", None)
            cfg.pop("api_hash", None)
            save_json(CONFIG, cfg)
            await self.login_abort("❌ api_id yoki api_hash noto'g'ri. Tekshirib, qaytadan /login qiling.")
            return
        except errors.FloodWaitError as e:
            await self.login_abort(f"⏳ Telegram juda ko'p urinish deyapti. {e.seconds // 60 + 1} daqiqadan keyin /login qiling.")
            return
        except Exception as e:
            await self.login_abort(f"❌ Xato: {html.escape(str(e))}. Keyinroq /login qiling.")
            return
        lg["client"] = c
        await self.send("📲 <b>3/3 · QR-kodni telefon bilan skanerlang</b>\n\n"
                        "1) Telefoningizda Telegram'ni oching\n"
                        "2) <b>Settings (Sozlamalar) → Devices (Qurilmalar) → Link Desktop Device</b> "
                        "(Подключить устройство) ni bosing\n"
                        "3) Telefon kamerasini shu ekrandagi QR-kodga qarating\n\n"
                        "QR har ~30 soniyada yangilanadi, yangisi avtomatik keladi. Bekor qilish: /cancel")
        lg["task"] = asyncio.create_task(self.login_qr_loop(lg, qr))

    async def login_qr_loop(self, lg, qr):
        from telethon import errors
        for attempt in range(8):
            if self.login is not lg:
                return
            mid = await self.send_qr(qr.url, f"QR-kod ({attempt + 1}/8). Telefon: Settings → Devices → Link Desktop Device")
            try:
                await qr.wait(timeout=max(10, (qr.expires.replace(tzinfo=None) - utcnow()).total_seconds()))
            except asyncio.TimeoutError:
                await self.del_bot_msg(mid)
                if self.login is not lg:
                    return
                try:
                    await qr.recreate()
                except Exception as e:
                    await self.login_abort(f"❌ QR yangilanmadi: {html.escape(str(e))}. /login qiling.")
                    return
                continue
            except errors.SessionPasswordNeededError:
                await self.del_bot_msg(mid)
                lg["step"] = "password"
                await self.send("✅ QR skanerlandi.\n🔑 Akkauntingizda 2 bosqichli parol bor. Parolni yozing "
                                "(xabaringizni darhol o'chiraman):")
                return
            except Exception as e:
                await self.del_bot_msg(mid)
                if self.login is lg:
                    await self.login_abort(f"❌ Login xatosi: {html.escape(str(e))}. /login ni qaytadan boshlang.")
                return
            await self.del_bot_msg(mid)
            await self.login_done("✅ QR skanerlandi.\n")
            return
        if self.login is lg:
            await self.login_abort("⌛ QR-kod skanerlanmadi (4 daqiqa). Tayyor bo'lganingizda /login qiling.")

    async def send_qr(self, url, caption):
        import io
        import qrcode
        buf = io.BytesIO()
        qrcode.make(url, box_size=10, border=4).save(buf, format="PNG")
        r = await asyncio.to_thread(self.api.send_photo, self.owner, buf.getvalue(), caption)
        return (r.get("result") or {}).get("message_id")

    async def del_bot_msg(self, mid):
        if mid:
            await self.api.call("deleteMessage", chat_id=self.owner, message_id=mid)

    async def login_done(self, prefix=""):
        lg, self.login = self.login, None
        me = await lg["client"].get_me()
        await lg["client"].disconnect()
        cfg = load_json(CONFIG, {})
        cfg["api_id"], cfg["api_hash"] = lg["api_id"], lg["api_hash"]
        save_json(CONFIG, cfg)
        self.cfg.update(api_id=lg["api_id"], api_hash=lg["api_hash"])
        log(f"/login orqali kirildi: {me.first_name}")
        await self.send(prefix + f"✅ Kirildi: <b>{html.escape(me.first_name or '')}</b>. "
                        "Hamma kanal va guruhlaringizni ulayapman…")
        if not await self.try_userbot():
            await self.send("⚠️ Kirildi, lekin ulanishda muammo bo'ldi. 1 daqiqada qayta urinaman.")

    HELP_USER = ("<b>LoadTop yuk qidiruvchi</b>\n\n"
                 "/add — yangi qidiruv qo'shish\n"
                 "/list — qidiruvlarim\n"
                 "/edit N — N-qidiruvni o'zgartirish\n"
                 "/del N — N-qidiruvni o'chirish\n"
                 "/scan — oxirgi 3 soatni qayta tekshirish\n"
                 "/cancel — bekor qilish\n\n"
                 "Qidiruvingizga mos yuk chiqsa, alohida xabar bo'lib keladi.")

    async def access_request(self, frm):
        uid = frm["id"]
        name = " ".join(x for x in (frm.get("first_name"), frm.get("last_name")) if x) or str(uid)
        un = (frm.get("username") or "").lower()
        cfg = load_json(CONFIG, {})
        label = html.escape(name) + (f" (@{html.escape(un)})" if un else "") + f" · id {uid}"
        if un and un in [x.lower().lstrip("@") for x in cfg.get("preapproved", [])]:
            cfg.setdefault("users", {})[str(uid)] = {"name": name, "username": un}
            cfg["preapproved"] = [x for x in cfg["preapproved"] if x.lower().lstrip("@") != un]
            save_json(CONFIG, cfg)
            log(f"Foydalanuvchi qo'shildi (oldindan ruxsat): {name} @{un}")
            await self.send(self.HELP_USER, to=uid)
            await self.send(f"👤 <b>{label}</b> botga qo'shildi (oldindan ruxsat berilgan edi).\n"
                            "Ro'yxat: /users", kb([[("❌ O'chirish", f"ud:{uid}")]]), to=self.owner)
            return
        if str(uid) in cfg.get("pending_users", {}):
            await self.send("⏳ So'rovingiz bot egasiga yuborilgan. Ruxsat berilishini kuting.", to=uid)
            return
        cfg.setdefault("pending_users", {})[str(uid)] = {"name": name, "username": un}
        save_json(CONFIG, cfg)
        log(f"Ruxsat so'radi: {name} @{un} ({uid})")
        await self.send("⏳ Bu bot shaxsiy. So'rovingiz bot egasiga yuborildi, ruxsat berilsa xabar keladi.", to=uid)
        await self.send(f"👤 <b>{label}</b> botdan foydalanmoqchi. Ruxsat berasizmi?",
                        kb([[("✅ Ruxsat", f"ua:{uid}"), ("❌ Rad", f"ur:{uid}")]]), to=self.owner)

    async def user_action(self, act, uid):
        cfg = load_json(CONFIG, {})
        pend, users = cfg.setdefault("pending_users", {}), cfg.setdefault("users", {})
        info = pend.pop(str(uid), None) or users.get(str(uid)) or {"name": str(uid)}
        name = html.escape(info.get("name") or str(uid))
        if act == "ua":
            users[str(uid)] = info
            save_json(CONFIG, cfg)
            log(f"Foydalanuvchi qo'shildi: {info.get('name')} ({uid})")
            await self.send(f"✅ <b>{name}</b> qo'shildi. Ro'yxat: /users", to=self.owner)
            await self.send("✅ Ruxsat berildi!\n\n" + self.HELP_USER, to=uid)
        elif act == "ur":
            save_json(CONFIG, cfg)
            await self.send(f"❌ <b>{name}</b> rad etildi.", to=self.owner)
            await self.send("Afsus, bot egasi ruxsat bermadi.", to=uid)
        elif act == "ud":
            users.pop(str(uid), None)
            save_json(CONFIG, cfg)
            for x in self.my_items(uid):
                self.st.remove(x["id"])
            self.convs.pop(uid, None)
            log(f"Foydalanuvchi o'chirildi: {info.get('name')} ({uid})")
            await self.send(f"🗑 <b>{name}</b> botdan o'chirildi, qidiruvlari ham o'chdi.", to=self.owner)
            await self.send("Bot egasi sizni botdan o'chirdi.", to=uid)

    async def send_users(self):
        cfg = load_json(CONFIG, {})
        users = cfg.get("users", {})
        lines = ["👥 <b>Foydalanuvchilar</b> (siz — egasi)"]
        rows = []
        for k, v in users.items():
            n = len(self.my_items(int(k)))
            lines.append(f"• {html.escape(v.get('name') or k)}" + (f" @{html.escape(v['username'])}" if v.get("username") else "")
                         + f" — {n} ta qidiruv")
            rows.append([(f"❌ {(v.get('name') or k)[:30]}", f"ud:{k}")])
        if not users:
            lines.append("Hozircha boshqa foydalanuvchi yo'q.")
        pre = cfg.get("preapproved", [])
        if pre:
            lines.append("\n⏳ Kutilmoqda (Start bosishi kerak): " + ", ".join("@" + html.escape(x) for x in pre))
        lines.append("\nYangi odam @LoadTop_Bot ni ochib Start bossa, sizga ruxsat so'rovi keladi.")
        await self.send("\n".join(lines), kb(rows) if rows else None)

    async def send_chats(self):
        muted, unmuted = self.mute_state()
        rows = [[(f"🔔 {t[:40]}", f"um:{k}")] for k, t in muted.items()]
        txt = ("🔕 <b>O'chirilgan kanallar</b>\n"
               "• Guruhlar (haydovchi, kompaniya chatlari) umuman kuzatilmaydi, faqat yuk kanallari.\n")
        if unmuted:
            txt += "• Qayta yoqilganlar: " + ", ".join(html.escape(t) for t in unmuted.values()) + "\n"
        txt += ("\nQo'shimcha o'chirilganlar: yo'q." if not muted else
                "\nQuyidagilarni qayta yoqish uchun bosing:")
        txt += "\n\nBoshqa kanalni o'chirish: undan kelgan yuk ostidagi «🔕 Bu kanalni o'chirish» tugmasi."
        await self.send(txt, kb(rows) if rows else None)

    async def finish_edit(self):
        c = self.conv
        item = next((x for x in self.st.items if x["id"] == c["id"]), None)
        self.conv = None
        if not item:
            await self.send("Bu qidiruv topilmadi (muddati tugagan bo'lishi mumkin). /list")
            return
        for k in ("label", "lat", "lon", "radius", "start", "end", "type", "equip"):
            item[k] = c[k]
        self.st.save()
        await self.send(f"✅ O'zgartirildi: <b>{html.escape(tag(item))}</b>\n"
                        f"Vaqt: {window_str(item)} · Turi: {type_str(item['type'])} · "
                        f"Uskuna: {equip_str(item.get('equip', 'ALL'))}\n\n"
                        f"Oxirgi {BACKSCAN_HOURS} soatdagi postlarni qayta tekshiryapman…")
        asyncio.create_task(self.backscan([item]))

    # ---------- ishga tushirish
    async def run(self):
        bot_task = asyncio.create_task(self.bot_loop())
        await asyncio.sleep(2)
        if bot_task.done():
            await bot_task
            return
        await self.try_userbot()
        if self.owner:
            await self.send("🟢 <b>LoadTop ishga tushdi.</b>\n\n" + self.mode_text() + "\n\n" + self.list_text())
        log(self.mode_text())
        log("Ishlayapti. To'xtatish uchun bu oynani yoping.")
        asyncio.create_task(self.expiry_loop())
        asyncio.create_task(self.public_loop())
        asyncio.create_task(self.userbot_watch())
        await bot_task


def get_config():
    cfg = load_json(CONFIG, {})
    if ":" not in cfg.get("bot_token", ""):
        print("@BotFather dan olingan @LoadTop_Bot tokenini qo'ying (o'ng tugma = paste):")
        while ":" not in cfg.get("bot_token", ""):
            cfg["bot_token"] = input("bot token: ").strip()
        save_json(CONFIG, cfg)
    return cfg


_MUTEX = None


def single_instance():
    """Bir vaqtda faqat bitta bot nusxasi ishlaydi (Windows: mutex, Linux: fayl qulfi)."""
    global _MUTEX
    if os.name != "nt":
        import fcntl
        _MUTEX = open(os.path.join(BASE, ".load_bot.lock"), "w")
        try:
            fcntl.flock(_MUTEX, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return True
        except OSError:
            return False
    import ctypes
    k = ctypes.windll.kernel32
    _MUTEX = k.CreateMutexW(None, False, "Local\\LoadTopBotSingleInstance")
    return k.GetLastError() != 183          # ERROR_ALREADY_EXISTS


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if not single_instance():
        print("LoadTop bot allaqachon ishlab turibdi - bu oyna yopiladi.")
        log("Ikkinchi nusxa ishga tushmadi: bot allaqachon ishlayapti.")
        sys.exit(3)
    cfg = get_config()
    try:
        asyncio.run(App(cfg).run())
    except KeyboardInterrupt:
        log("To'xtatildi (Ctrl+C).")
    except BaseException:
        log("Bot kutilmaganda to'xtadi:\n" + traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
