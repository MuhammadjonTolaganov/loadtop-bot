# -*- coding: utf-8 -*-
"""Yuk (load) postlarini tahlil qilish: pickup shahar/shtat/ZIP, PU vaqti,
SOLO/TEAM, load ID, delivery, miles. Telegramga bog'liq emas - alohida sinash mumkin."""
import math
import re
from datetime import datetime

US_STATES = set(
    "AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH "
    "NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY DC".split()
)

MONTHS = {m: i + 1 for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}

_WORD = r"[A-Za-z][A-Za-z.'\-]*"
# "City, ST 12345" (vergul bilan)
CITY_RE = re.compile(
    r"(" + _WORD + r"(?:[ \t]+" + _WORD + r"){0,3})[ \t]*,[ \t]*([A-Za-z]{2})\b\.?(?:[ \t]*,?[ \t]*(\d{5}))?")
# "City ST 12345" (vergulsiz, lekin ZIP bor)
CITY_ZIP_RE = re.compile(
    r"(" + _WORD + r"(?:[ \t]+" + _WORD + r"){0,3})[ \t]+([A-Z]{2})[ \t]+(\d{5})\b")

LABEL_WORDS = re.compile(
    r"^(?:(?:p/?u|pick|up|pickup|origin|shipper|from|stop|del|delivery|deliver|drop|destination|"
    r"dest|consignee|receiver|to|load|loading|at|city|location|address)\s+)+", re.I)

PU_LOC_LABEL = re.compile(
    r"\b(p/?u|pick[\s\-]*up|pickup|origin|shipper|stop\s*#?\s*1|from|load(?:ing)?\s+at)\b", re.I)
DEL_LOC_LABEL = re.compile(
    r"\b(del|delivery|deliver|drop|destination|dest|consignee|receiver|stop\s*#?\s*2)\b", re.I)
PU_TIME_LABEL = re.compile(
    r"\b(p/?u|pick[\s\-]*up|pickup|ready|load\s*date|ship\s*date|stop\s*#?\s*1)\b", re.I)
DEL_TIME_LABEL = re.compile(r"\b(del|delivery|deliver|eta|drop|stop\s*#?\s*2)\b", re.I)
NOT_TIME_LINE = re.compile(r"\b(bid(?:ding)?\s*ends?|posted|expires?|deadline)\b", re.I)

TZ = r"(?:[ \t]*\(?\b([ECMPA][SD]?T|[ECMP]T|EST|EDT|CST|CDT|MST|MDT|PST|PDT|AKST|HST)\b\)?)?"
AMPM = r"[ \t]*([AaPp]\.?[Mm]\.?)?"
MON_RE = re.compile(
    r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\.?[ \t]+(\d{1,2})(?:st|nd|rd|th)?\b"
    r"(?:,?[ \t]*(\d{4})\b)?"
    r"(?:,?[ \t]*(?:at[ \t]*)?(\d{1,2})(?::(\d{2}))?" + AMPM + r")?" + TZ, re.I)
NUM_RE = re.compile(
    r"(?<![\d/])(\d{1,2})/(\d{1,2})(?:/(\d{4}|\d{2}))?(?![\d/])"
    r"(?:,?[ \t]*(?:at[ \t]*)?(\d{1,2}):(\d{2})" + AMPM + r")?" + TZ)
ISO_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})(?:[ T](\d{1,2}):(\d{2}))?" + AMPM + TZ)

SOLO_RE = re.compile(r"\bsolo\b", re.I)
TEAM_RE = re.compile(r"\bteam\b", re.I)
LOADID_LABELED = re.compile(r"(?:load|bid|trip|id|#)\D{0,15}?(?<!\d)(\d{9})(?!\d)", re.I)
LOADID_ANY = re.compile(r"(?<!\d)(\d{9})(?!\d)")
MILES_RE = re.compile(r"(?:miles?|distance|dist|mi)\s*[:\-]?\s*([\d,]+(?:\.\d+)?)|([\d,]+(?:\.\d+)?)\s*(?:miles?|mi)\b", re.I)
ZIP_ONLY = re.compile(r"^\s*(\d{5})\s*$")


def _clean_city(city):
    city = LABEL_WORDS.sub("", city.strip()).strip(" .-")
    return city


def _title(city):
    if city.isupper() or city.islower():
        return " ".join(w.capitalize() for w in city.split())
    return city


def find_cities(line, strict_state=True):
    """Satrdagi barcha 'City, ST [ZIP]' larni qaytaradi: [(city, ST, zip|None, pos)]."""
    out = []
    for rx in (CITY_RE, CITY_ZIP_RE):
        for m in rx.finditer(line):
            st = m.group(2)
            if strict_state and not st.isupper():
                continue
            st = st.upper()
            if st not in US_STATES:
                continue
            city = _clean_city(m.group(1))
            if not city or len(city) < 2:
                continue
            out.append((_title(city), st, m.group(3), m.start()))
    # takrorlarni olib tashlash
    seen, res = set(), []
    for c in sorted(out, key=lambda x: x[3]):
        k = (c[0].lower(), c[1])
        if k in seen:
            continue
        seen.add(k)
        res.append(c)
    return res


def parse_location_input(text):
    """Foydalanuvchi kiritgan joy: '30268' yoki 'Palmetto, GA' yoki 'Palmetto GA'."""
    m = ZIP_ONLY.match(text)
    if m:
        return {"zip": m.group(1), "city": None, "state": None}
    c = find_cities(text, strict_state=False)
    if c:
        return {"city": c[0][0], "state": c[0][1], "zip": c[0][2]}
    m = re.match(r"^\s*(" + _WORD + r"(?:\s+" + _WORD + r"){0,3})\s+([A-Za-z]{2})\s*$", text)
    if m and m.group(2).upper() in US_STATES:
        return {"city": _title(m.group(1)), "state": m.group(2).upper(), "zip": None}
    return None


def _ampm_hour(h, ap):
    if ap:
        ap = ap.lower().replace(".", "")
        if ap == "pm" and h < 12:
            h += 12
        elif ap == "am" and h == 12:
            h = 0
    return h


def _fix_year(mo, d, ref):
    y = ref.year
    try:
        dt = datetime(y, mo, d)
    except ValueError:
        return None
    if (dt - ref).days < -180:
        y += 1
    elif (dt - ref).days > 180:
        y -= 1
    return y


def find_datetimes(line, ref):
    """Satrdagi sanalar: [(datetime, has_time, tz, pos, raw)]."""
    res = []
    for m in MON_RE.finditer(line):
        mo = MONTHS[m.group(1)[:3].lower()]
        d = int(m.group(2))
        y = int(m.group(3)) if m.group(3) else _fix_year(mo, d, ref)
        if not y or not 1 <= d <= 31:
            continue
        h, mi, ap = m.group(4), m.group(5), m.group(6)
        has_time = h is not None and (mi is not None or ap)
        try:
            if has_time:
                dt = datetime(y, mo, d, _ampm_hour(int(h), ap), int(mi or 0))
            else:
                dt = datetime(y, mo, d)
        except ValueError:
            continue
        res.append((dt, bool(has_time), m.group(7), m.start(), m.group(0).strip()))
    for m in NUM_RE.finditer(line):
        mo, d = int(m.group(1)), int(m.group(2))
        if not (1 <= mo <= 12 and 1 <= d <= 31):
            continue
        ys = m.group(3)
        y = (int(ys) + 2000 if len(ys) == 2 else int(ys)) if ys else _fix_year(mo, d, ref)
        if not y:
            continue
        h, mi, ap = m.group(4), m.group(5), m.group(6)
        try:
            dt = datetime(y, mo, d, _ampm_hour(int(h), ap), int(mi)) if h else datetime(y, mo, d)
        except ValueError:
            continue
        res.append((dt, h is not None, m.group(7), m.start(), m.group(0).strip()))
    for m in ISO_RE.finditer(line):
        try:
            if m.group(4):
                dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)),
                              _ampm_hour(int(m.group(4)), m.group(6)), int(m.group(5)))
            else:
                dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            continue
        res.append((dt, m.group(4) is not None, m.group(7), m.start(), m.group(0).strip()))
    res.sort(key=lambda x: x[3])
    return res


def parse_post(text, ref=None):
    """Post matnidan yuk ma'lumotini ajratadi. Pickup topilmasa None qaytaradi."""
    if not text:
        return None
    ref = ref or datetime.now()
    lines = [l.strip() for l in text.splitlines() if l.strip()]

    # --- pickup / delivery joylari
    pu = de = None
    pu_list = []
    section = None  # "PU:" alohida qatorda, shaharlar keyingi qatorlarda bo'lsa
    for l in lines:
        is_pu_lbl = bool(PU_LOC_LABEL.search(l)) and not DEL_LOC_LABEL.search(l.split(":")[0])
        is_del_lbl = bool(DEL_LOC_LABEL.search(l)) and not is_pu_lbl
        c = find_cities(l, strict_state=not (is_pu_lbl or is_del_lbl or section))
        if is_pu_lbl:
            section = "pu"
            if c:
                pu_list.append(c[0])
                if len(c) > 1 and de is None:
                    de = c[1]
            elif find_datetimes(l, ref):
                section = None
            continue
        if is_del_lbl:
            section = "del"
            if c and de is None:
                de = c[0]
            elif not c and find_datetimes(l, ref):
                section = None
            continue
        if c and section == "pu":
            pu_list.extend(c)
        elif c and section == "del" and de is None:
            de = c[0]
        elif not c:
            section = None
    if pu_list:
        pu = pu_list[0]
    if pu is None or de is None:
        allc = []
        for l in lines:
            allc.extend(find_cities(l, strict_state=True))
        if pu is None and allc:
            pu = allc[0]
        if de is None and pu is not None:
            rest = [c for c in allc if (c[0].lower(), c[1]) != (pu[0].lower(), pu[1])]
            if rest:
                de = rest[0]
    if pu is None:
        return None

    # --- vaqtlar
    pu_dt = de_dt = None
    for l in lines:
        if NOT_TIME_LINE.search(l):
            continue
        dts = find_datetimes(l, ref)
        if not dts:
            continue
        is_del = bool(DEL_TIME_LABEL.search(l))
        is_pu = bool(PU_TIME_LABEL.search(l))
        if is_pu and not is_del and pu_dt is None:
            pu_dt = dts[0]
        elif is_del and de_dt is None:
            de_dt = dts[0]
    if pu_dt is None:
        for l in lines:
            if NOT_TIME_LINE.search(l) or DEL_TIME_LABEL.search(l):
                continue
            dts = find_datetimes(l, ref)
            if dts:
                pu_dt = dts[0]
                break

    # --- turi
    s, t = SOLO_RE.search(text), TEAM_RE.search(text)
    if s and t:
        ltype = "SOLO" if s.start() < t.start() else "TEAM"
    else:
        ltype = "SOLO" if s else ("TEAM" if t else None)

    m = LOADID_LABELED.search(text) or LOADID_ANY.search(text)
    load_id = m.group(1) if m else None

    miles = None
    for l in lines:
        mm = MILES_RE.search(l)
        if mm:
            v = (mm.group(1) or mm.group(2)).replace(",", "")
            try:
                fv = float(v)
                if fv > 5:
                    miles = fv
                    break
            except ValueError:
                pass

    def fmt(dt):
        if not dt:
            return None
        d, has_t, tz, _, raw = dt
        s_ = d.strftime("%b %d, %I:%M %p").replace(" 0", " ") if has_t else d.strftime("%b %d")
        return s_ + (" " + tz.upper() if tz else "")

    return {
        "pu_city": pu[0], "pu_state": pu[1], "pu_zip": pu[2],
        "del_city": de[0] if de else None, "del_state": de[1] if de else None,
        "del_zip": de[2] if de else None,
        "pu_dt": pu_dt[0] if pu_dt else None, "pu_has_time": pu_dt[1] if pu_dt else False,
        "pu_str": fmt(pu_dt), "del_str": fmt(de_dt),
        "type": ltype, "load_id": load_id, "miles": miles,
        "pu_alts": [(c[0], c[1], c[2]) for c in pu_list[1:4]],
    }


def haversine_mi(lat1, lon1, lat2, lon2):
    r = 3958.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def parse_window_text(text, ref):
    """'12/09 15:00 - 12/10 12:00' kabi matndan (start, end)."""
    parts = re.split(r"\s+(?:-|–|—|to|dan)\s+|\s*(?:–|—)\s*", text.strip(), maxsplit=1)
    if len(parts) != 2:
        return None
    a = find_datetimes(parts[0], ref)
    b = find_datetimes(parts[1], ref)
    if not a or not b:
        return None
    s, e = a[0][0], b[0][0]
    if not b[0][1]:
        e = e.replace(hour=23, minute=59)
    if e <= s:
        return None
    return s, e
