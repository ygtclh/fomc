#!/usr/bin/env python3
"""
FOMC statement diff + hawkish/dovish skoru.

Kullanım:
  python fomc_diff.py                            # OTOMATİK: son iki toplantıyı bulur
  python fomc_diff.py --yayinla                  # sunucu/tarayıcı açmadan site/index.html üretir (internete yayın için)
  python fomc_diff.py 20260916 20261028          # elle: eski_tarih yeni_tarih (YYYYMMDD)
  python fomc_diff.py --files eski.txt yeni.txt  # internetsiz, yerel dosyalarla

Çıktı: fomc_diff.html (tarayıcıda açılır). Sadece standart kütüphane.
"""
import sys, os, re, json, html, http.server, difflib, datetime, webbrowser, urllib.request, urllib.error
from html.parser import HTMLParser

URL = "https://www.federalreserve.gov/newsevents/pressreleases/monetary{d}a.htm"

# ---------------------------------------------------------------------------
# SÖZLÜK: istediğin gibi düzenle. Anahtar = ifade (küçük harf), değer = ağırlık.
# Kaba bir yöntem: bağlamı anlamaz, sadece ifade sayar. Kendi görüşüne göre ayarla.
# ---------------------------------------------------------------------------
HAWKISH = {
    "remains elevated": 2, "somewhat elevated": 1, "elevated": 1,
    "additional policy firming": 3, "further policy firming": 3, "further tightening": 3,
    "solid pace": 1, "strong": 1, "robust": 1, "tight labor market": 2,
    "upside risks": 2, "inflation risks": 1, "restrictive": 1,
}
DOVISH = {
    "moderated": 2, "eased": 2, "softened": 2, "slowed": 1, "cooled": 1,
    "downside risks": 2, "progress": 1, "labor market has weakened": 3,
    "reduce the target range": 3, "lower the target range": 3, "patient": 2,
    "balance of risks": 1, "uncertainty": 1,
}

# ---------------------------------------------------------------------------
class ParagraphGrabber(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_p, self.buf, self.paras = False, [], []
    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.in_p, self.buf = True, []
    def handle_endtag(self, tag):
        if tag == "p" and self.in_p:
            self.in_p = False
            self.paras.append(" ".join("".join(self.buf).split()))
    def handle_data(self, data):
        if self.in_p:
            self.buf.append(data)


# ---------------------------------------------------------------------------
# TOPLANTI TAKVİMİ: faiz kararının (statement) çıktığı gün = toplantının 2. günü.
# Fed bunu aylar önceden açıklar. Yılda bir kez güncelle:
#   https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm
# 2027: Fed 12 Kasım 2026'da takvimi revize etti (Aralık toplantısı 16-17 Kasım'a
# alındı; 26-27 Ekim 2027'de faiz kararı yok, sadece strateji toplantısı).
# Tarih yanlış çıkarsa zararı yok: sayfa bulunamazsa script o tarihi atlar.
# ---------------------------------------------------------------------------
# ---------------------------------------------------------------------------
# CANLI FİYAT BANDI (TradingView ticker tape).
# ÖNEMLİ: TradingView'in ücretsiz widget'ları sadece forex, CFD (endeks/emtia) ve
# kripto verir. CME/CBOT/COMEX vadelileri (NQ1!, ES1!, GC1!), VIX ve tahvil faizleri
# widget'ta GÖSTERİLMİYOR (kırmızı ünlem çıkar). Bu yüzden NQ yerine Nasdaq 100 CFD'si,
# vadeli altın yerine spot XAU/USD kullanılıyor. Fiyat vadeliden biraz farklı olabilir.
# Sembolü TradingView'de aratıp "BORSA:SEMBOL" biçiminde ekleyebilirsin.
# ---------------------------------------------------------------------------
TICKER = [
    ("FOREXCOM:NSXUSD", "Nasdaq 100"),   # endeks CFD'si, gerçek zamanlı
    ("FOREXCOM:XAUUSD", "Altın"),        # spot XAU/USD, gerçek zamanlı
    ("NASDAQ:NVDA", "NVIDIA"),           # hisseler widget'ta GECİKMELİ gelir
    ("NASDAQ:AAPL", "Apple"),
]

# Sayfanın sol ve sağ kenarlarındaki canlı grafikler (TradingView). Aynı kural geçerli:
# sadece forex/CFD/kripto gerçek zamanlı, hisseler gecikmeli, CME vadelileri gösterilmez.
# Hareketli arka plan (SADECE SÜS, gerçek veri değil). Sayfada: B = aç/kapat, T = stil değiştir.
# Stiller: "akis" (akan çizgiler), "girdap" (dönen girdap), "ipek" (kıvrılan ipek çizgiler),
#          "yagmur" (düşen veri yağmuru), "yildiz" (ortadan fırlayan yıldızlar),
#          "aurora" (renk değiştiren ışık), "ag" (imleçle etkileşen düğüm ağı), "izgara" (perspektif ızgara)
ARKAPLAN = True
ARKAPLAN_STIL = "akis"
ARKAPLAN_YOGUNLUK = 1.0      # 0.5 = daha silik, 1.5 = daha belirgin
# Otomatik değişim: arka plan kendiliğinden, yumuşak geçişle sıradaki stile geçer.
# Sayfada O tuşu otomatik değişimi açıp kapatır. Kapatmak için ARKAPLAN_OTO = False yap.
ARKAPLAN_OTO = True
ARKAPLAN_OTO_SN = 30         # kaç saniyede bir değişsin
ARKAPLAN_OTO_LISTE = ["akis", "yagmur", "girdap", "yildiz", "ipek", "aurora"]   # sıra bu; "ag" ve "izgara" da eklenebilir

RAIL_STYLE = "mum"      # "mum" = mum grafiği, "cizgi" = çizgi/alan grafiği
RAIL_LEFT = [("FOREXCOM:NSXUSD", "Nasdaq 100"), ("FOREXCOM:XAUUSD", "Altın")]
RAIL_RIGHT = [("NASDAQ:NVDA", "NVIDIA"), ("NASDAQ:AAPL", "Apple")]

MEETINGS = [
    "20250129", "20250319", "20250507", "20250618",
    "20250730", "20250917", "20251029", "20251210",
    "20260128", "20260318", "20260429", "20260617",
    "20260729", "20260916", "20261028", "20261209",
    "20270127", "20270317", "20270428", "20270609",
    "20270728", "20270915", "20271117", "20280126",
]

_cache = {}

def fetch_statement(date):
    """Verilen tarihteki FOMC statement metnini döndürür.
    Sayfa henüz yayınlanmadıysa FileNotFoundError fırlatır."""
    if date in _cache:
        return _cache[date]
    req = urllib.request.Request(URL.format(d=date), headers={"User-Agent": "Mozilla/5.0"})
    try:
        page = urllib.request.urlopen(req, timeout=30).read().decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise FileNotFoundError(date)
        raise
    g = ParagraphGrabber()
    g.feed(page)
    paras = g.paras
    # statement "For media inquiries" satırından önce biter (oy paragrafı varsa
    # onu da kapsar; oybirliği kararlarında oy paragrafı hiç olmayabilir)
    cut = next((i for i, p in enumerate(paras) if "media inquiries" in p.lower()), len(paras))
    paras = paras[:cut]
    boiler = ("Official websites", "Secure", "An official website",
              "The Federal Reserve, the central bank", "Review of Monetary Policy",
              "Implementation Note")
    keep = [p for p in paras if len(p) >= 60 and not p.startswith(boiler)]
    text = "\n\n".join(keep)
    if len(text) < 300:
        raise ValueError(f"{date}: sayfadan makul uzunlukta metin çıkarılamadı "
                         f"({len(text)} karakter). Fed sayfa düzenini değiştirmiş olabilir.")
    _cache[date] = text
    return text


def pick_latest_two(today=None):
    """Takvimdeki geçmiş toplantılardan, statement'ı YAYINLANMIŞ en yeni ikisini
    seçer. Statement henüz çıkmadıysa (örn. toplantı günü 14:00 ET öncesi)
    o toplantıyı atlar. Döner: (eski, yeni)."""
    today = (today or datetime.date.today()).strftime("%Y%m%d")
    past = [d for d in MEETINGS if d <= today]
    if not past:
        sys.exit("Takvimde geçmiş toplantı yok, MEETINGS listesini güncelle.")
    if today > MEETINGS[-1]:
        print("UYARI: MEETINGS listesi eskimiş, yeni yılın tarihlerini ekle.")
    got = []
    for d in reversed(past):
        try:
            fetch_statement(d)
            got.append(d)
        except FileNotFoundError:
            print(f"Not: {d} statement'ı henüz yayınlanmamış, bir önceki toplantıya bakılıyor.")
        if len(got) == 2:
            break
    if len(got) < 2:
        sys.exit("İki statement bulunamadı. Elle dene: py fomc_diff.py ESKI_TARIH YENI_TARIH")
    return got[1], got[0]


# --- tokenizer: kelimeler ve noktalama ayrı, paragraf sınırı "¶" -------------
TOKEN = re.compile(r"\n\s*\n|\d+(?:-\d+)?/\d+|\w+(?:[-'’.,]\w+)*|[^\w\s]")
NO_SPACE_BEFORE = set(",.;:)?!%”’")

def tokens(text):
    return ["¶" if t.strip() == "" else t for t in TOKEN.findall(text)]

def join(toks):
    out = ""
    for t in toks:
        if not out or t in NO_SPACE_BEFORE or out.endswith("("):
            out += t
        else:
            out += " " + t
    return out


def build_diff(old, new):
    a, b = tokens(old), tokens(new)
    sm = difflib.SequenceMatcher(None, a, b, autojunk=False)
    parts, added, removed = [], [], []

    def piece(txt, tag=None):
        txt = html.escape(txt)
        return (f"<{tag}>{txt}</{tag}>" if tag else txt)

    for op, a1, a2, b1, b2 in sm.get_opcodes():
        o = [t for t in a[a1:a2] if t != "¶"]
        n = b[b1:b2]
        if op == "equal":
            parts.append(join_with_breaks(n, None))
            continue
        if o:
            txt = join(o)
            parts.append(piece(txt, "del"))
            removed.append(txt)
        if n:
            txt = join([t for t in n if t != "¶"])
            if txt:
                added.append(txt)
            parts.append(join_with_breaks(n, "ins"))
    return assemble(parts), added, removed, sm.ratio()


def join_with_breaks(toks, tag):
    """Paragraf sınırlarını koruyarak birleştir. Dönen: HTML parçası."""
    chunks, cur = [], []
    for t in toks:
        if t == "¶":
            chunks.append(cur); cur = []
        else:
            cur.append(t)
    chunks.append(cur)
    htmls = []
    for c in chunks:
        txt = html.escape(join(c))
        htmls.append(f"<{tag}>{txt}</{tag}>" if (tag and txt) else txt)
    return "</p><p>".join(htmls)


def assemble(parts):
    out = ""
    for txt in parts:
        if not txt:
            continue
        plain = re.sub(r"<[^>]+>", "", txt)
        if out and not out.endswith("<p>") and not txt.startswith("</p>") \
                and plain[:1] not in NO_SPACE_BEFORE:
            out += " "
        out += txt
    return out


# --- skor -------------------------------------------------------------------
def count_phrases(text, lex):
    low = text.lower()
    # uzun ifadeleri önce say, içlerindeki kısa ifadeler çifte sayılmasın
    res, used = {}, low
    for ph in sorted(lex, key=len, reverse=True):
        n = len(re.findall(r"\b" + re.escape(ph) + r"\b", used))
        if n:
            res[ph] = n
            used = re.sub(r"\b" + re.escape(ph) + r"\b", " ", used)
    return res

def score(text):
    h, d = count_phrases(text, HAWKISH), count_phrases(text, DOVISH)
    total = sum(HAWKISH[k] * v for k, v in h.items()) - sum(DOVISH[k] * v for k, v in d.items())
    return total, h, d

def phrase_changes(old_c, new_c):
    rows = []
    for ph in sorted(set(old_c) | set(new_c)):
        o, n = old_c.get(ph, 0), new_c.get(ph, 0)
        if o != n:
            rows.append((ph, o, n))
    return rows


# ---------------------------------------------------------------------------
# GERÇEK VERİ KUTUSU: oy sayısı, karar türü, karşı oy yönü. Fed bunları hep aynı
# kalıpla yazar. Kalıp bulunamazsa tahmin etmez, "bulunamadı" der.
# ---------------------------------------------------------------------------
# Dot-plot (SEP) toplantıları. 2026 Fed takvimindeki yıldızlı toplantılar.
# 2027 için Fed takviminden yıldızlı olanları buraya ekle.
DOT_PLOT = {"20260318", "20260617", "20260916", "20261209"}

TR_DECISION = {"raise": "ARTIRIM", "maintain": "SABİT", "lower": "İNDİRİM"}


def dissent_dir(verb, decision):
    if verb == "raise":
        return "hawkish"
    if verb in ("lower", "reduce", "cut"):
        return "dovish"
    if verb in ("maintain", "keep", "hold", "no change"):          # karara göre yön
        return {"raise": "dovish", "lower": "hawkish"}.get(decision, "?")
    return "?"


def parse_dissent(text, decision):
    """Karşı oy yoksa None. Varsa {"items":[{names, dir}], "raw": metin}."""
    raw, items = [], []
    for para in text.split("\n\n"):
        i = para.find("Voting against")
        if i < 0:
            continue
        body = para[i:]
        raw.append(body)
        body = re.sub(r"^Voting against[^:]*?\b(?:were|was)\b[:\s]*", "", body)
        for clause in re.split(r";\s*", body):
            m = re.match(r"(.*?),?\s+who\s+(?:would have\s+)?preferred\s+(?:to\s+)?"
                         r"(raise|lower|reduce|cut|maintain|keep|hold|no\s+change)\b", clause, re.S)
            if not m:
                continue
            names = [re.sub(r"^and\s+", "", n.strip())
                     for n in re.split(r",\s*|\s+and\s+", m.group(1)) if n.strip()]
            items.append({"names": names, "dir": dissent_dir(" ".join(m.group(2).lower().split()), decision)})
    if not raw:
        return None
    return {"items": items, "raw": " ".join(raw)}


def extract_facts(text):
    m = re.search(r"(\d+)\s*[–—-]\s*(\d+)\s+vote", text)
    vote = (int(m.group(1)), int(m.group(2))) if m else None
    m = re.search(r"decided to (raise|maintain|lower|reduce)", text, re.I)
    decision = None
    if m:
        decision = m.group(1).lower()
        decision = "lower" if decision == "reduce" else decision
    m = re.search(r"target range for the federal funds rate "
                  r"(?:by [^.]*?\bto|at|to)\s+([^,.;]*?percent)", text)
    rng = m.group(1).strip() if m else None
    return {"vote": vote, "decision": decision, "range": rng,
            "dissent": parse_dissent(text, decision)}


AYLAR = ["Ocak", "Şubat", "Mart", "Nisan", "Mayıs", "Haziran",
         "Temmuz", "Ağustos", "Eylül", "Ekim", "Kasım", "Aralık"]
TR_TITLE = {"raise": "Artırım", "maintain": "Sabit", "lower": "İndirim"}


def fmt_date(d):
    """20261028 -> 28 Ekim 2026 (dosya adı gelirse olduğu gibi bırakır)."""
    if len(d) == 8 and d.isdigit():
        return f"{int(d[6:])} {AYLAR[int(d[4:6]) - 1]} {d[:4]}"
    return d


def facts_html(old, new, d_old, d_new):
    fo, fn = extract_facts(old), extract_facts(new)
    E = html.escape

    def dec(f):
        return TR_TITLE.get(f["decision"], "bulunamadı")

    def vote(f):
        return f"{f['vote'][0]}–{f['vote'][1]}" if f["vote"] else "bulunamadı"

    def dissent_chips(f):
        d = f["dissent"]
        if d is None:
            return '<span class="big plain">Yok</span>'
        if not d["items"]:
            return f'<span class="small">var, yön okunamadı: {E(d["raw"][:160])}</span>'
        out = []
        for it in d["items"]:
            tone = {"hawkish": "hawk", "dovish": "dove"}.get(it["dir"], "mix")
            lab = {"hawk": "daha sıkı istedi", "dove": "daha gevşek istedi", "mix": "yön belirsiz"}[tone]
            names = "".join(f'<span class="chip {tone}">{E(n)}</span>' for n in it["names"])
            out.append(f'<div class="dgroup">{names}<span class="small">{lab}</span></div>')
        return "".join(out)

    def diss_text(f):
        d = f["dissent"]
        if d is None:
            return "yok"
        return ", ".join(n for i in d["items"] for n in i["names"]) or "var"

    def tone_dec(f):
        return {"raise": "hawk", "lower": "dove"}.get(f["decision"], "flat")

    rng = f' <span class="small">{E(fn["range"])}</span>' if fn["range"] else ""
    dec_prev = dec(fo) + (f' · {E(fo["range"])}' if fo["range"] else "")
    dec_changed = fo["decision"] != fn["decision"] or fo["range"] != fn["range"]
    vote_changed = fo["vote"] != fn["vote"]
    diss_changed = diss_text(fo) != diss_text(fn)
    dot = ("Dot-plot (SEP) toplantısı" if d_new in DOT_PLOT else
           "Dot-plot yok" if d_new[:4] == "2026" else "DOT_PLOT listesine ekle")

    def seg(cls, label, big, prev, changed):
        mark = '<i class="dot" title="Bu toplantıda değişti"></i>' if changed else ""
        prev_html = f'<div class="small">önceki: {prev}</div>' if prev else ""
        return (f'<div class="seg {cls}"><div class="lab">{label}{mark}</div>'
                f'{big}{prev_html}</div>')

    return (
        seg("s-dec " + tone_dec(fn), "Karar",
            f'<div class="big">{dec(fn)}{rng}</div>',
            dec_prev if dec_changed else "", dec_changed)
        + seg("s-vote", "Oy dağılımı", f'<div class="big num">{vote(fn)}</div>',
              vote(fo) if vote_changed else "", vote_changed)
        + seg("s-diss", "Karşı oy", dissent_chips(fn),
              E(diss_text(fo)) if diss_changed else "", diss_changed)
        + seg("s-type", "Toplantı tipi", f'<div class="big plain">{E(dot)}</div>', "", False)
    )


# ---------------------------------------------------------------------------
# TAKİP LİSTESİ: bu konulardaki cümleler değiştiyse sayfanın üstünde gösterilir.
# Kendi çerçevene göre kelime ekle/çıkar (küçük/büyük harf fark etmez).
# ---------------------------------------------------------------------------
WATCHLIST = {
    "Faiz yolu (forward guidance)": ["extent and timing", "additional adjustments",
        "adjustments to the target range", "policy stance", "incoming data",
        "future adjustments", "appropriate"],
    "Bilanço / rezervler (likidite)": ["ample reserves", "balance sheet",
        "reserve management", "securities", "treasury", "runoff"],
    "Enflasyon": ["inflation", "price stability", "2 percent"],
    "İstihdam": ["labor market", "unemployment", "job gains"],
    "Büyüme": ["economic activity", "spending", "growth"],
    "Belirsizlik / riskler": ["uncertainty", "risks", "geopolitical", "energy", "tariff"],
}


def sentences(text):
    out = []
    for para in text.split("\n\n"):
        for s in re.split(r"(?<=[.!?])\s+", para):
            s = " ".join(s.split())
            if len(s) >= 20:
                out.append(s)
    return out


def watch_html(old, new):
    so, sn = sentences(old), sentences(new)
    norm = lambda x: " ".join(x.lower().split())
    cards, same, shown = [], [], set()
    for topic, kws in WATCHLIST.items():
        hit = lambda x: any(k.lower() in x.lower() for k in kws)
        o, n = [x for x in so if hit(x)], [x for x in sn if hit(x)]
        no, nn = {norm(x) for x in o}, {norm(x) for x in n}
        removed = [x for x in o if norm(x) not in nn]
        added = [x for x in n if norm(x) not in no]
        changed = bool(removed or added)
        removed = [x for x in removed if norm(x) not in shown]   # önceki konuda gösterildi
        added = [x for x in added if norm(x) not in shown]
        shown.update(norm(x) for x in removed + added)
        if not removed and not added:
            if not changed:
                same.append(topic)
            continue
        body = build_diff(" ".join(removed), " ".join(added))[0]
        cards.append(f'<div class="wcard"><h3>{html.escape(topic)}</h3><p>{body}</p></div>')
    out = "".join(cards) or '<p class="small">Takip listesindeki konularda cümle değişikliği yok.</p>'
    if same:
        chips = "".join(f'<span class="pill">{html.escape(t)}</span>' for t in same)
        out += f'<div class="same"><span class="small">Değişmeyen:</span> {chips}</div>'
    return out, len(cards)


HIST_GLYPH = {"raise": ("▲", "hawk"), "lower": ("▼", "dove"),
              "maintain": ("●", "flat"), None: ("–", "unk")}
HIST_LBL = {"hawk": "hawkish", "dove": "dovish", "mix": "yön karışık/belirsiz", "zero": ""}


def _hist_item(d):
    """Bir toplantının özeti: karar, oy, karşı oy sayısı ve yönü. Okunamazsa None."""
    try:
        f = extract_facts(fetch_statement(d))
    except Exception:
        return None
    diss = f["dissent"]
    n = f["vote"][1] if f["vote"] else (sum(len(i["names"]) for i in diss["items"]) if diss else 0)
    dirs = {i["dir"] for i in diss["items"]} if diss else set()
    if n == 0:
        cls = "zero"
    elif dirs == {"hawkish"}:
        cls = "hawk"
    elif dirs == {"dovish"}:
        cls = "dove"
    else:
        cls = "mix"
    return {"date": d, "decision": f["decision"], "vote": f["vote"], "n": n, "cls": cls}


def history(n=8):
    """Son n toplantının özeti (eskiden yeniye). Ağ hatası olursa boş döner."""
    from concurrent.futures import ThreadPoolExecutor
    print("Geçmiş toplantılar çekiliyor...")
    today = datetime.date.today().strftime("%Y%m%d")
    past = [d for d in MEETINGS if d <= today][-(n + 2):]     # yayınlanmamışlara pay
    try:
        with ThreadPoolExecutor(max_workers=4) as ex:
            res = list(ex.map(_hist_item, past))
    except Exception:
        return []
    return [r for r in res if r][-n:]


def history_html(hist):
    """(sol, sağ) HTML: son kararlar ve karşı oy çubukları. Veri yetersizse ikisi de boş."""
    if len(hist) < 3:
        return "", ""
    E = html.escape
    left, right = [], []
    for i, h in enumerate(hist):
        g, gc = HIST_GLYPH[h["decision"]]
        mon = AYLAR[int(h["date"][4:6]) - 1][:3]
        cur = " cur" if i == len(hist) - 1 else ""
        karar = TR_TITLE.get(h["decision"], "karar okunamadı")
        oy = f", oy {h['vote'][0]}–{h['vote'][1]}" if h["vote"] else ""
        tip1 = f"{fmt_date(h['date'])}: {karar}{oy}"
        left.append(f'<div class="hc{cur}" style="--i:{i}" title="{E(tip1)}">'
                    f'<span class="g {gc}">{g}</span><span class="m">{mon}</span></div>')
        ht = 2 if h["n"] == 0 else min(6 + 6 * h["n"], 22)
        yon = HIST_LBL[h["cls"]]
        if h["n"]:
            tip2 = f"{fmt_date(h['date'])}: {h['n']} karşı oy" + (f" ({yon})" if yon else "")
        else:
            tip2 = f"{fmt_date(h['date'])}: karşı oy yok"
        right.append(f'<div class="hc{cur}" style="--i:{i}" title="{E(tip2)}">'
                     f'<span class="bw"><span class="bar {h["cls"]}" style="height:{ht}px"></span></span>'
                     f'<span class="m">{mon}</span></div>')
    return ('<div class="hist"><div class="hl">Son kararlar</div><div class="hrow">'
            + "".join(left) + '</div></div>',
            '<div class="hist r"><div class="hl">Karşı oy sayısı</div><div class="hrow">'
            + "".join(right) + '</div></div>')


def rail_charts(items):
    """Her (sembol, başlık) için canlı TradingView grafiği (kenar şeritleri için).
    RAIL_STYLE "mum" ise mum grafiği (Symbol Overview), değilse çizgi (Mini Chart)."""
    out = []
    for sym, title in items:
        if RAIL_STYLE == "mum":
            src = "embed-widget-symbol-overview.js"
            interval = "15" if sym.startswith("NASDAQ:") else "30"     # hisse seansı daha kısa
            cfg = {"symbols": [[title, sym + "|1D"]], "chartOnly": False,
                   "width": "100%", "height": "100%", "locale": "tr", "colorTheme": "dark",
                   "autosize": True, "showVolume": False, "showMA": False,
                   "hideDateRanges": True, "hideMarketStatus": False, "hideSymbolLogo": True,
                   "scalePosition": "right", "scaleMode": "Normal",
                   "fontFamily": "-apple-system, BlinkMacSystemFont, Trebuchet MS, Roboto, Ubuntu, sans-serif",
                   "fontSize": "10", "noTimeScale": False, "valuesTracking": "1",
                   "changeMode": "percent-only", "chartType": "candlesticks",
                   "headerFontSize": "small", "lineWidth": 2, "lineType": 0,
                   "dateRanges": ["1d|" + interval, "1w|60", "1m|240"],
                   "upColor": "#22ab94", "downColor": "#f7525f",
                   "borderUpColor": "#22ab94", "borderDownColor": "#f7525f",
                   "wickUpColor": "#22ab94", "wickDownColor": "#f7525f",
                   "isTransparent": True}
        else:
            src = "embed-widget-mini-symbol-overview.js"
            cfg = {"symbol": sym, "width": "100%", "height": "100%", "locale": "tr",
                   "dateRange": "1D", "colorTheme": "dark", "isTransparent": True,
                   "autosize": True, "largeChartUrl": ""}
        out.append('<div class="rchart"><div class="tradingview-widget-container" style="height:100%">'
                   '<div class="tradingview-widget-container__widget" style="height:100%"></div>'
                   '<script type="text/javascript" '
                   f'src="https://s3.tradingview.com/external-embedding/{src}" async>'
                   + json.dumps(cfg, ensure_ascii=False) + '</script></div></div>')
    return "".join(out)


def next_meeting():
    """Takvimdeki bugünden sonraki ilk toplantı (YYYYMMDD), yoksa boş."""
    today = datetime.date.today().strftime("%Y%m%d")
    return next((d for d in MEETINGS if d > today), "")


PAGE = """<!doctype html><html lang="tr"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FOMC @@DATES@@</title>
<meta name="description" content="Fed FOMC statement'larının iki toplantı arasındaki farkı: karar, oy dağılımı, karşı oylar ve değişen cümleler. Bilgilendirme amaçlıdır, yatırım tavsiyesi değildir.">
<meta property="og:title" content="FOMC statement karşılaştırması: @@DATES@@">
<meta property="og:description" content="Fed statement'ında ne değişti? Karar, oy dağılımı ve değişen cümleler tek ekranda.">
<meta property="og:type" content="website">
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 100 100'%3E%3Ctext y='.9em' font-size='90'%3E%F0%9F%93%88%3C/text%3E%3C/svg%3E">
<link href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap" rel="stylesheet">
<style>
:root{color-scheme:dark;--bg:#121212;--panel:rgba(28,28,28,.72);--line:#333;--fg:#f2f2f2;--mut:#a0a0a0;
 --hawk:#f5a524;--dove:#4db3f0;--mix:#b79cf8;--ok:#3ddc84;
 --ins:#1f5a33;--del:#6a2a2a;--sans:"IBM Plex Sans",system-ui,"Segoe UI",sans-serif}
*{box-sizing:border-box}
html,body{height:100%;margin:0}
body{background:var(--bg);color:var(--fg);font:15px/1.5 var(--sans);padding:14px 20px;overflow:hidden}
.wrap{max-width:1560px;margin:0 auto;height:100%;display:grid;grid-template-rows:auto auto minmax(0,1fr) auto auto;gap:14px}
header{display:flex;justify-content:space-between;align-items:baseline;gap:1rem;flex-wrap:wrap}
h1{margin:0;font-size:1.05rem;font-weight:600}
.dates{font-size:1.35rem;font-weight:500;letter-spacing:-.01em}
.dates span{color:var(--mut);margin:0 .5rem}
.stats{display:flex;gap:1.4rem;color:var(--mut);font-size:.85rem;align-items:center}
.stats b{color:var(--fg);font-weight:600;font-variant-numeric:tabular-nums}
.badge{padding:.15rem .6rem;border-radius:99px;border:1px solid var(--line);cursor:help}
.badge.hawk{color:var(--hawk);border-color:var(--hawk)} .badge.dove{color:var(--dove);border-color:var(--dove)}
.hero{display:grid;grid-template-columns:1.2fr .8fr 1.6fr .9fr;background:var(--panel);border:1px solid var(--line);border-radius:14px}
.seg{padding:.8rem 1.2rem;border-left:1px solid var(--line);min-width:0}
.seg:first-child{border-left:0}
.lab{color:var(--mut);font-size:.82rem;display:flex;align-items:center;gap:.4rem;margin-bottom:.15rem}
.dot{width:.5rem;height:.5rem;border-radius:50%;background:var(--ok);display:inline-block}
.big{font-size:clamp(1.5rem,4.2vh,2.5rem);font-weight:600;line-height:1.15;letter-spacing:-.02em}
.big.plain{font-size:clamp(1.1rem,2.6vh,1.5rem);font-weight:500;letter-spacing:0}
.num{font-variant-numeric:tabular-nums}
.small{color:var(--mut);font-size:.82rem;font-weight:400;letter-spacing:0}
.s-dec.hawk .big{color:var(--hawk)} .s-dec.dove .big{color:var(--dove)}
.dgroup{display:flex;flex-wrap:wrap;gap:.35rem .5rem;align-items:center;margin:.15rem 0}
.chip{padding:.15rem .7rem;border-radius:99px;font-weight:600;font-size:clamp(.95rem,2.3vh,1.2rem);border:1.5px solid}
.chip.hawk{color:var(--hawk);border-color:var(--hawk)} .chip.dove{color:var(--dove);border-color:var(--dove)} .chip.mix{color:var(--mix);border-color:var(--mix)}
main{display:grid;grid-template-columns:minmax(0,.85fr) minmax(0,1.15fr);gap:14px;min-height:0;align-items:start}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;display:flex;flex-direction:column;min-height:0;max-height:100%}
.panel h2{margin:0;padding:.7rem 1.2rem;font-size:.95rem;font-weight:600;border-bottom:1px solid var(--line);display:flex;justify-content:space-between}
.panel h2 span{color:var(--mut);font-weight:400;font-size:.82rem}
.scroll{overflow:auto;padding:.5rem 1.2rem 1rem;min-height:0;font:400 clamp(13px,1.85vh,17px)/1.6 var(--sans);color:#f4f4f4}
ins{background:var(--ins);color:#e4ffed;text-decoration:none;border-radius:3px;padding:0 3px}
del{background:var(--del);color:#ffdede;border-radius:3px;padding:0 3px}
.wcard{padding:.7rem 0;border-bottom:1px solid var(--line)}
.wcard:last-of-type{border-bottom:0}
.wcard h3{margin:0 0 .25rem;font:600 .88rem var(--sans);color:var(--mut)}
.wcard p{margin:0}
.text p{margin:.45rem 0}
.same{margin-top:.6rem;display:flex;flex-wrap:wrap;gap:.35rem;align-items:center}
.pill{border:1px solid var(--line);border-radius:99px;padding:.05rem .6rem;color:var(--mut);font-size:.8rem}
.foot{display:flex;justify-content:space-between;align-items:flex-end;gap:1rem;border-top:1px solid var(--line);padding-top:.7rem}
#count{display:flex;gap:.8rem;align-items:center}
.pulse{width:.6rem;height:.6rem;border-radius:50%;background:var(--ok);flex:none;animation:pulse 2.2s ease-out infinite}
@keyframes pulse{0%{box-shadow:0 0 0 0 rgba(61,220,132,.55)}70%{box-shadow:0 0 0 .7rem rgba(61,220,132,0)}100%{box-shadow:0 0 0 0 rgba(61,220,132,0)}}
.clock{font-size:clamp(1.2rem,3vh,1.8rem);font-weight:600;font-variant-numeric:tabular-nums;line-height:1.1}
.clock.now{color:var(--hawk)}
.crow{display:flex;align-items:center;gap:.9rem;flex-wrap:wrap}
.bar{width:min(220px,40vw);height:5px;background:var(--line);border-radius:3px;overflow:hidden}
.bar i{display:block;height:100%;width:0;background:linear-gradient(90deg,var(--dove),var(--hawk));border-radius:3px;animation:grow 1.6s cubic-bezier(.2,.7,.2,1) both}
@keyframes grow{from{width:0}to{width:var(--p,0%)}}
.right{text-align:right}
.disc{font-size:.7rem;cursor:help}
.right a{color:var(--dove);text-decoration:none;font-weight:500}.right a:hover{text-decoration:underline}
@media(max-height:820px){body{padding:10px 18px}.wrap{gap:10px}.seg{padding:.55rem 1.1rem}.big{font-size:1.6rem}.panel h2{padding:.5rem 1.1rem}}
@media(max-height:760px){h1{display:none}.dates{font-size:1.15rem}.ticker{height:46px}.wrap{gap:8px}.big{font-size:1.4rem}
 .seg{padding:.4rem 1rem}.panel h2{padding:.4rem 1rem}.scroll{padding-top:.3rem;padding-bottom:.6rem}.wcard{padding:.45rem 0}
 .foot{padding-top:.4rem}.clock{font-size:1.15rem}}
.ticker{color-scheme:light;width:min(100%,1120px);margin:0 auto;height:50px;background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden}
.ticker.fail{display:none}
.tickrow{display:grid;grid-template-columns:minmax(0,1fr) min(1120px,100%) minmax(0,1fr);gap:14px;align-items:center}
.hist{display:flex;flex-direction:column;gap:3px;justify-self:end;max-width:100%}
.hist.r{justify-self:start}
.hl{font-size:.7rem;color:var(--mut);line-height:1}
.hrow{display:flex;gap:5px;align-items:flex-end}
.hc{width:26px;display:flex;flex-direction:column;align-items:center;gap:1px}
.g{font-size:15px;line-height:22px;height:22px;animation:pop .5s cubic-bezier(.2,.7,.2,1) both;animation-delay:calc(var(--i)*70ms)}
.g.hawk{color:var(--hawk)}.g.dove{color:var(--dove)}.g.flat{color:var(--mut)}.g.unk{color:var(--line)}
.bw{height:22px;display:flex;align-items:flex-end}
.bar{display:block;width:12px;border-radius:3px 3px 0 0;transform-origin:bottom;animation:rise .7s cubic-bezier(.2,.7,.2,1) both;animation-delay:calc(var(--i)*70ms)}
.bar.hawk{background:var(--hawk)}.bar.dove{background:var(--dove)}.bar.mix{background:var(--mix)}.bar.zero{background:var(--line)}
.m{font-size:.62rem;color:var(--mut);line-height:1}
.hc.cur .m{color:var(--fg);font-weight:600}
.hc.cur .g{font-size:18px}
@keyframes pop{from{opacity:0;transform:scale(.3)}to{opacity:1;transform:none}}
@keyframes rise{from{transform:scaleY(0)}to{transform:none}}
@media(max-width:1699px){.tickrow{display:block}.hist{display:none}}
#bg{position:fixed;inset:0;width:100%;height:100%;z-index:-1;pointer-events:none;transition:opacity .9s ease}
.hero,.panel,.rchart,.ticker{-webkit-backdrop-filter:blur(8px);backdrop-filter:blur(8px)}
#bgtoast{position:fixed;left:50%;bottom:74px;transform:translateX(-50%);padding:.3rem .9rem;border-radius:99px;background:rgba(0,0,0,.65);color:var(--fg);font-size:.8rem;opacity:0;transition:opacity .3s;pointer-events:none;z-index:6}
#bgtoast.show{opacity:1}
.rail{display:none}
.rchart{flex:1 1 0;min-height:170px;max-height:340px;border:1px solid var(--line);border-radius:14px;overflow:hidden;background:var(--panel);color-scheme:light}
.rchart.fail{display:none}
.rail .hist{align-self:center;margin-top:auto}
.rail .hc{width:22px}.rail .hrow{gap:3px}
@media(min-width:1800px){
 .page{display:grid;grid-template-columns:minmax(170px,1fr) minmax(0,1440px) minmax(170px,1fr);grid-template-rows:minmax(0,1fr);column-gap:14px;height:100%}
 .page .wrap{max-width:none;margin:0;width:100%}
 .rail{display:flex;flex-direction:column;gap:12px;min-height:0;overflow:hidden;width:100%;max-width:230px}
 .rail.l{justify-self:end}.rail.r{justify-self:start}
 .tickrow{display:block}.tickrow .hist{display:none}
 .scroll{line-height:1.5}
}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
@media(max-width:1000px){body{overflow:auto;height:auto}.wrap{height:auto;display:block}
 .hero{grid-template-columns:1fr 1fr;margin:14px 0}.seg{border-top:1px solid var(--line)}
 main{display:block}.panel{margin-bottom:14px}.foot{flex-direction:column;align-items:flex-start}.right{text-align:left}}
</style>
<canvas id="bg" aria-hidden="true"></canvas>
<div id="bgtoast"></div>
<div class="page">
<aside class="rail l">@@RCH_L@@@@HIST_L@@</aside>
<div class="wrap">
<header>
 <div><h1>FOMC statement karşılaştırması</h1>
  <div class="dates">@@D_OLD@@<span>→</span>@@D_NEW@@</div></div>
 <div class="stats">
  <span><b>%@@RATIO@@</b> benzer</span>
  <span><ins>@@NADD@@</ins> kelime eklendi</span>
  <span><del>@@NDEL@@</del> kelime silindi</span>
  <span class="badge @@CLS@@" title="@@TIP@@">Kaba skor @@DELTA@@</span>
 </div>
</header>
<section class="hero">@@HERO@@</section>
<main>
 <section class="panel"><h2>Değişen konular <span>@@NTOP@@ konu</span></h2>
  <div class="scroll">@@WATCH@@</div></section>
 <section class="panel"><h2>Karşılaştırmalı metin <span><del>silinen</del> <ins>eklenen</ins></span></h2>
  <div class="scroll text"><p>@@BODY@@</p></div></section>
</main>
<div class="tickrow">
@@HIST_L@@
<div class="ticker" id="ticker">
 <div class="tradingview-widget-container" style="height:100%">
  <div class="tradingview-widget-container__widget"></div>
  <script type="text/javascript" src="https://s3.tradingview.com/external-embedding/embed-widget-ticker-tape.js" async>@@TICKER@@</script>
 </div>
</div>
@@HIST_R@@
</div>
<footer class="foot" data-next="@@NEXT@@" data-prev="@@PREV@@">
 <div id="count">
  <i class="pulse"></i>
  <div>
   <div class="small">Sonraki statement: <span id="when"></span></div>
   <div class="crow"><span class="clock" id="clock"></span>
    <span class="bar" title="Önceki toplantıdan bu yana geçen süre"><i id="bar"></i></span>
    <span class="small" id="hint"></span></div>
  </div>
 </div>
 <div class="small right"><a href="https://www.cmegroup.com/markets/interest-rates/cme-fedwatch-tool.html" target="_blank" rel="noopener">CME FedWatch'ı aç</a><br>Rapor oluşturuldu: <time id="gen" datetime="@@NOW_ISO@@">@@NOW@@</time><br><span class="disc" title="Metinler federalreserve.gov adresinden alınır. Kelime skoru kaba bir göstergedir. Arka plan hareketi sadece süstür. Piyasa grafikleri TradingView widget'larıdır ve veriler gecikmeli olabilir.">Bilgilendirme amaçlıdır, yatırım tavsiyesi değildir.</span></div>
</footer>
</div>
<aside class="rail r">@@RCH_R@@@@HIST_R@@</aside>
</div>
<script>
(function(){
 var f=document.querySelector('.foot'), nx=f.dataset.next, pv=f.dataset.prev;
 var g=document.getElementById('gen');
 if(g){var gd=new Date(g.getAttribute('datetime')); if(!isNaN(gd)) g.textContent=gd.toLocaleString('tr-TR',{day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'});}
 if(!nx){document.getElementById('count').style.display='none';return;}
 var fmt=new Intl.DateTimeFormat('en-US',{timeZone:'America/New_York',hourCycle:'h23',
   year:'numeric',month:'numeric',day:'numeric',hour:'numeric',minute:'numeric',second:'numeric'});
 function wall(ts){var o={};fmt.formatToParts(new Date(ts)).forEach(function(p){o[p.type]=p.value});
   return Date.UTC(+o.year,+o.month-1,+o.day,+o.hour,+o.minute,+o.second);}
 function nyUtc(s){var t=Date.UTC(+s.slice(0,4),+s.slice(4,6)-1,+s.slice(6,8),14,0,0);
   var t2=t-(wall(t)-t);return t-(wall(t2)-t2);}   /* New York 14:00 -> gerçek an */
 var target=nyUtc(nx), start=pv?nyUtc(pv):null;
 var clock=document.getElementById('clock'), bar=document.getElementById('bar'), hint=document.getElementById('hint');
 var dt=new Date(target);
 document.getElementById('when').textContent=
   dt.toLocaleDateString('tr-TR',{day:'numeric',month:'long',year:'numeric'})+', '+
   dt.toLocaleTimeString('tr-TR',{hour:'2-digit',minute:'2-digit'})+' (senin saatinle)';
 function pad(n){return (n<10?'0':'')+n}
 function setBar(now){ if(!start) return;
   var p=Math.min(1,Math.max(0,(now-start)/(target-start)));
   bar.style.setProperty('--p',(p*100).toFixed(1)+'%'); hint.textContent='Önceki toplantıdan bu yana %'+Math.round(p*100); }
 function tick(){
  var now=Date.now(), left=target-now;
  if(left<=0){clock.textContent='Statement saati geldi';clock.classList.add('now');
    hint.textContent='Yeni karşılaştırma için fomc_calistir.bat dosyasını çalıştır.';
    bar.style.setProperty('--p','100%');return;}
  var d=Math.floor(left/864e5),h=Math.floor(left%864e5/36e5),m=Math.floor(left%36e5/6e4),s=Math.floor(left%6e4/1e3);
  clock.textContent=(d>0?d+' gün ':'')+pad(h)+':'+pad(m)+':'+pad(s);
 }
 tick(); setBar(Date.now()); setInterval(tick,1000); setInterval(function(){setBar(Date.now())},60000);
})();
</script>
<script>
setTimeout(function(){var t=document.getElementById('ticker');
 if(t && !t.querySelector('iframe')) t.classList.add('fail');
 document.querySelectorAll('.rchart').forEach(function(c){if(!c.querySelector('iframe')) c.classList.add('fail');});},8000);
</script>
<script>
(function(){
 var cv=document.getElementById('bg'); if(!cv) return;
 var K=@@BG_K@@, on=@@BG_ON@@, NAMES=['akis','girdap','ipek','yagmur','yildiz','aurora','ag','izgara'],
     LABEL={akis:'Akış',girdap:'Girdap',ipek:'İpek',yagmur:'Yağmur',yildiz:'Yıldız',aurora:'Aurora',ag:'Ağ',izgara:'Izgara'}, style='@@BG_STYLE@@', AUTO=@@BG_AUTO@@, SEC=@@BG_SEC@@, LIST=@@BG_LIST@@;
 if(NAMES.indexOf(style)<0) style='aurora';
 try{ if(localStorage.getItem('bgOff')==='1') on=false;
      var st0=localStorage.getItem('bgStyle4'); if(st0&&NAMES.indexOf(st0)>=0) style=st0;
      var ao=localStorage.getItem('bgAuto4'); if(ao==='1') AUTO=true; if(ao==='0') AUTO=false; }catch(e){}
 LIST=LIST.filter(function(n){return NAMES.indexOf(n)>=0;}); if(LIST.length<2) AUTO=false;
 var ctx=cv.getContext('2d'), S=.75, W=0, H=0, still=matchMedia('(prefers-reduced-motion: reduce)').matches;
 var mx=-1e4, my=-1e4, last=0;
 addEventListener('pointermove',function(e){mx=e.clientX*S;my=e.clientY*S;});
 document.documentElement.addEventListener('pointerleave',function(){mx=my=-1e4;});
 var G0=[34,171,148], R0=[247,82,95];                       /* piyasa yeşili ve kırmızısı */
 function mix(t){return Math.round(G0[0]+(R0[0]-G0[0])*t)+','+Math.round(G0[1]+(R0[1]-G0[1])*t)+','+Math.round(G0[2]+(R0[2]-G0[2])*t);}
 function wave(now,sp,ph){return .5+.5*Math.sin(now*sp+ph);}
 var ST={};

 /* 1) AURORA: büyük, renk değiştiren akışkan ışıklar + ince film greni */
 ST.aurora={clear:true,
  init:function(){
   var g=document.createElement('canvas'); g.width=g.height=128; var gc=g.getContext('2d'), id=gc.createImageData(128,128);
   for(var i=0;i<id.data.length;i+=4){var v=Math.random()*255; id.data[i]=id.data[i+1]=id.data[i+2]=v; id.data[i+3]=255;}
   gc.putImageData(id,0,0); this.grain=ctx.createPattern(g,'repeat');
   /* sol kenar yeşil, sağ kenar kırmızı tarafta gezer; alt ve üst ışıklar tüm aralığı dolaşır */
   this.b=[{x:.06,y:.30,r:.34,p:0,s:.00016,c:.00040,lo:0,hi:.35},{x:.10,y:.86,r:.30,p:2,s:.00020,c:.00046,lo:0,hi:.40},
           {x:.94,y:.25,r:.34,p:4,s:.00014,c:.00034,lo:.65,hi:1},{x:.90,y:.80,r:.30,p:1,s:.00019,c:.00056,lo:.60,hi:1},
           {x:.50,y:1.02,r:.38,p:3,s:.00015,c:.00042,lo:0,hi:1},{x:.50,y:-.05,r:.30,p:5,s:.00013,c:.00030,lo:0,hi:1}];
  },
  draw:function(now){
   ctx.globalCompositeOperation='lighter';
   this.b.forEach(function(b){
    var x=(b.x+.08*Math.sin(now*b.s+b.p))*W, y=(b.y+.07*Math.cos(now*b.s*1.3+b.p))*H, r=b.r*Math.max(W,H),
        c=mix(b.lo+(b.hi-b.lo)*wave(now,b.c,b.p)), a=(.38+.10*Math.sin(now*b.s*2.2+b.p))*K, g=ctx.createRadialGradient(x,y,0,x,y,r);
    g.addColorStop(0,'rgba('+c+','+a+')'); g.addColorStop(.5,'rgba('+c+','+a*.28+')'); g.addColorStop(1,'rgba('+c+',0)');
    ctx.fillStyle=g; ctx.fillRect(0,0,W,H);
   });
   ctx.globalCompositeOperation='source-over';
   ctx.save(); ctx.globalAlpha=.03*K; ctx.fillStyle=this.grain;
   ctx.translate(Math.floor(Math.random()*128),Math.floor(Math.random()*128)); ctx.fillRect(-128,-128,W+256,H+256); ctx.restore();
  }};

 /* 2) AĞ: süzülen düğümler, yakın olanlar çizgiyle bağlanır, imleç düğümleri çeker */
 ST.ag={clear:true,
  init:function(){
   var n=Math.min(95,Math.round(W*H/15000)); this.n=[];
   for(var i=0;i<n;i++) this.n.push({x:Math.random()*W,y:Math.random()*H,vx:(Math.random()-.5)*18,vy:(Math.random()-.5)*18,
                                     r:1.4+Math.random()*2.2,p:Math.random()*6.28,c:.0003+Math.random()*.0004});
  },
  draw:function(now,dt){
   var N=this.n, D=190*S, M=240*S, i, j, a, b, dx, dy, d2, d;
   for(i=0;i<N.length;i++){a=N[i]; a.x+=a.vx*S*dt; a.y+=a.vy*S*dt;
    if(a.x<0||a.x>W)a.vx*=-1; if(a.y<0||a.y>H)a.vy*=-1;
    dx=mx-a.x; dy=my-a.y; d=Math.sqrt(dx*dx+dy*dy); if(d<M&&d>2){a.x+=dx/d*22*S*dt; a.y+=dy/d*22*S*dt;}}
   ctx.lineWidth=1;
   for(i=0;i<N.length;i++){a=N[i];
    for(j=i+1;j<N.length;j++){b=N[j]; dx=a.x-b.x; dy=a.y-b.y; d2=dx*dx+dy*dy;
     if(d2<D*D){ctx.strokeStyle='rgba('+mix(wave(now,a.c,a.p))+','+((1-Math.sqrt(d2)/D)*.42*K)+')';
      ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(b.x,b.y); ctx.stroke();}}
    dx=mx-a.x; dy=my-a.y; d=Math.sqrt(dx*dx+dy*dy);
    if(d<M){ctx.strokeStyle='rgba('+mix(wave(now,a.c,a.p))+','+((1-d/M)*.55*K)+')';
     ctx.beginPath(); ctx.moveTo(a.x,a.y); ctx.lineTo(mx,my); ctx.stroke();}
   }
   N.forEach(function(q){var c=mix(wave(now,q.c,q.p)), R=q.r*6, g=ctx.createRadialGradient(q.x,q.y,0,q.x,q.y,R);
    g.addColorStop(0,'rgba('+c+','+(.7*K)+')'); g.addColorStop(1,'rgba('+c+',0)'); ctx.fillStyle=g; ctx.fillRect(q.x-R,q.y-R,R*2,R*2);
    ctx.fillStyle='rgba('+c+','+Math.min(1,.8*K)+')'; ctx.beginPath(); ctx.arc(q.x,q.y,q.r,0,6.2832); ctx.fill();});
  }};

 /* 3) AKIŞ: gürültü alanında akan parçacıklar, arkalarında solan renkli izler bırakır */
 ST.akis={clear:false,
  init:function(){
   var n=Math.min(650,Math.round(W*H/1800)); this.p=[]; for(var i=0;i<n;i++) this.p.push(this.spawn());
   this.paths=[]; for(var k=0;k<16;k++) this.paths.push(null);
  },
  spawn:function(){return {x:Math.random()*W,y:Math.random()*H,age:0,life:140+Math.random()*260};},
  draw:function(now,dt){
   ctx.globalCompositeOperation='destination-out'; ctx.fillStyle='rgba(0,0,0,.03)'; ctx.fillRect(0,0,W,H);
   ctx.globalCompositeOperation='source-over';
   var t=now*.00018, sp=95*S*dt, P=[], k, i, p, ang, nx, ny, dx, dy, d, R=170*S;
   for(k=0;k<16;k++) P.push(new Path2D());
   for(i=0;i<this.p.length;i++){p=this.p[i];
    ang=(Math.sin(p.x*.0042+t*2)+Math.cos(p.y*.0051-t*1.6)+Math.sin((p.x+p.y)*.0027+t)*.8)*1.6;
    dx=p.x-mx; dy=p.y-my; d=Math.sqrt(dx*dx+dy*dy); if(d<R) ang+=1.6*(1-d/R);
    nx=p.x+Math.cos(ang)*sp; ny=p.y+Math.sin(ang)*sp;
    k=Math.floor((.5+.5*Math.sin(ang*1.2+t*3))*15.99); P[k].moveTo(p.x,p.y); P[k].lineTo(nx,ny);
    p.x=nx; p.y=ny; p.age++;
    if(p.age>p.life||nx<0||nx>W||ny<0||ny>H) this.p[i]=this.spawn();
   }
   ctx.lineWidth=1.6;
   for(k=0;k<16;k++){ctx.strokeStyle='rgba('+mix(k/15)+','+(.62*K)+')'; ctx.stroke(P[k]);}
  }};

 /* 4) IZGARA: ufka uzanan perspektif ızgara ve çizgiler boyunca koşan ışık atımları */
 ST.izgara={clear:true, init:function(){},
  draw:function(now){
   var hy=H*.46, cx=W*.5, t=now*.00005, k, i, z, y, al, xb, g, p, yy, xx, c, R;
   for(k=0;k<22;k++){z=((k/22)+t*3)%1; y=hy+(H-hy)*z*z; al=(.07+.27*z)*K;
    ctx.strokeStyle='rgba('+mix(wave(now,.0004,z*3))+','+al+')'; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(0,y); ctx.lineTo(W,y); ctx.stroke();}
   for(i=-24;i<=24;i++){xb=cx+i*W*.09; c=mix(wave(now,.0004,i*.2));
    g=ctx.createLinearGradient(cx,hy,xb,H); g.addColorStop(0,'rgba('+c+',0)'); g.addColorStop(1,'rgba('+c+','+(.32*K)+')');
    ctx.strokeStyle=g; ctx.lineWidth=1; ctx.beginPath(); ctx.moveTo(cx,hy); ctx.lineTo(xb,H); ctx.stroke();
    if(i%3===0){p=((now*.00022+i*.17)%1+1)%1; yy=hy+(H-hy)*p*p; xx=cx+(xb-cx)*p; R=5+16*p;
     g=ctx.createRadialGradient(xx,yy,0,xx,yy,R); g.addColorStop(0,'rgba('+c+','+(.85*K)+')'); g.addColorStop(1,'rgba('+c+',0)');
     ctx.fillStyle=g; ctx.fillRect(xx-R,yy-R,R*2,R*2);}}
   g=ctx.createLinearGradient(0,hy-H*.10,0,hy+H*.06); c=mix(wave(now,.0003,0));
   g.addColorStop(0,'rgba('+c+',0)'); g.addColorStop(.6,'rgba('+c+','+(.14*K)+')'); g.addColorStop(1,'rgba('+c+',0)');
   ctx.fillStyle=g; ctx.fillRect(0,hy-H*.10,W,H*.16);
  }};

 /* 5) GİRDAP: merkez etrafında dönen parçacıklar, içeri doğru hızlanır; merkez imleci takip eder */
 ST.girdap={clear:false,
  init:function(){var n=Math.min(520,Math.round(W*H/2000)); this.p=[]; for(var i=0;i<n;i++) this.p.push(this.sp(true)); this.cx=W*.5; this.cy=H*.52;},
  sp:function(any){var R=Math.max(W,H)*.55; return {r:(any?Math.random():.55+Math.random()*.45)*R, a:Math.random()*6.2832, v:.7+Math.random()*.6};},
  draw:function(now,dt){
   ctx.globalCompositeOperation='destination-out'; ctx.fillStyle='rgba(0,0,0,.035)'; ctx.fillRect(0,0,W,H); ctx.globalCompositeOperation='source-over';
   var tx=mx>-1e3?mx:W*(.5+.18*Math.sin(now*.00020)), ty=mx>-1e3?my:H*(.52+.14*Math.cos(now*.00017));
   this.cx+=(tx-this.cx)*Math.min(1,dt*1.8); this.cy+=(ty-this.cy)*Math.min(1,dt*1.8);
   var P=[], k, i, p, na, nr, x0, y0, x1, y1; for(k=0;k<16;k++) P.push(new Path2D());
   for(i=0;i<this.p.length;i++){p=this.p[i];
    x0=this.cx+Math.cos(p.a)*p.r; y0=this.cy+Math.sin(p.a)*p.r*.62;
    na=p.a+(260*S*p.v/(p.r+60))*dt; nr=p.r-14*S*dt*p.v;
    x1=this.cx+Math.cos(na)*nr; y1=this.cy+Math.sin(na)*nr*.62;
    k=Math.floor((.5+.5*Math.sin(na*1.5+now*.0004))*15.99); P[k].moveTo(x0,y0); P[k].lineTo(x1,y1);
    p.a=na; p.r=nr; if(nr<14*S) this.p[i]=this.sp(false);
   }
   ctx.lineWidth=1.5; for(k=0;k<16;k++){ctx.strokeStyle='rgba('+mix(k/15)+','+(.55*K)+')'; ctx.stroke(P[k]);}
  }};

 /* 6) İPEK: birbirine dolanan ince çizgi demetleri (alt ve üst şeritte); imleç çizgileri kendine doğru büker */
 ST.ipek={clear:true, init:function(){},
  draw:function(now){
   var t=now*.00028, bands=[{b:.80,a:.13,n:30,al:.36},{b:.07,a:.05,n:14,al:.28}], bi, B, N, x, i, y, u, ph, c, bend;
   ctx.lineWidth=1.5;
   for(bi=0;bi<bands.length;bi++){B=bands[bi]; N=B.n;
    for(i=0;i<N;i++){ph=i*.13+bi*1.7; c=mix(Math.min(1,Math.max(0,i/(N-1)+.15*Math.sin(now*.0003+bi))));
     ctx.strokeStyle='rgba('+c+','+(B.al*K)+')'; ctx.beginPath();
     for(x=0;x<=W;x+=8){u=x/W;
      y=H*B.b+H*B.a*Math.sin(u*5.2+t+ph)*Math.cos(u*2.3-t*.7+ph*.6)+H*B.a*.35*Math.sin(u*11+t*1.6+ph*1.5);
      if(mx>-1e3){bend=Math.exp(-Math.pow((x-mx)/(150*S),2)); y+=(my-y)*.22*bend;}
      if(x===0) ctx.moveTo(x,y); else ctx.lineTo(x,y);}
     ctx.stroke();}}
  }};

 /* 7) YAĞMUR: yukarıdan düşen yeşil ve kırmızı veri çizgileri, arkalarında solan izler */
 ST.yagmur={clear:false,
  init:function(){var n=Math.ceil(W/14); this.c=[]; for(var i=0;i<n;i++) this.c.push(this.sp(i*14+7,true));},
  sp:function(x,any){return {x:x,y:any?-Math.random()*H:-Math.random()*H*.4,vy:(130+Math.random()*280)*S,up:Math.random()<.5};},
  draw:function(now,dt){
   ctx.globalCompositeOperation='destination-out'; ctx.fillStyle='rgba(0,0,0,.075)'; ctx.fillRect(0,0,W,H); ctx.globalCompositeOperation='source-over';
   var pg=new Path2D(), pr=new Path2D(), hd=new Path2D(), i, c, ny;
   for(i=0;i<this.c.length;i++){c=this.c[i]; ny=c.y+c.vy*dt;
    if(ny>0){var P=c.up?pg:pr; P.moveTo(c.x,Math.max(0,c.y)); P.lineTo(c.x,ny); hd.rect(c.x-1.4,ny-4,2.8,5);}
    c.y=ny; if(Math.random()<.0015) c.up=!c.up;
    if(ny>H+30) this.c[i]=this.sp(c.x,false);}
   ctx.lineWidth=1.8;
   ctx.strokeStyle='rgba(34,171,148,'+(.55*K)+')'; ctx.stroke(pg); ctx.strokeStyle='rgba(247,82,95,'+(.55*K)+')'; ctx.stroke(pr);
   ctx.fillStyle='rgba(235,245,240,'+(.55*K)+')'; ctx.fill(hd);
  }};

 /* 8) YILDIZ: ortadan dışa doğru hızlanan ışık çizgileri; merkez imleci takip eder */
 ST.yildiz={clear:false,
  init:function(){var n=Math.min(420,Math.round(W*H/2800)); this.s=[]; for(var i=0;i<n;i++) this.s.push(this.sp(true)); this.cx=W*.5; this.cy=H*.5;},
  sp:function(any){return {a:Math.random()*6.2832, r:(any?Math.random()*.7:.01+Math.random()*.05)*Math.max(W,H)*.5, v:.5+Math.random()};},
  draw:function(now,dt){
   ctx.globalCompositeOperation='destination-out'; ctx.fillStyle='rgba(0,0,0,.06)'; ctx.fillRect(0,0,W,H); ctx.globalCompositeOperation='source-over';
   var tx=mx>-1e3?mx:W*(.5+.10*Math.sin(now*.00015)), ty=mx>-1e3?my:H*(.5+.08*Math.cos(now*.00012)), lim=Math.sqrt(W*W+H*H)*.55;
   this.cx+=(tx-this.cx)*Math.min(1,dt*1.2); this.cy+=(ty-this.cy)*Math.min(1,dt*1.2);
   var P=[], k, i, p, nr, x0, y0, x1, y1; for(k=0;k<16;k++) P.push(new Path2D());
   for(i=0;i<this.s.length;i++){p=this.s[i]; nr=p.r+(p.r*1.1+28*S)*p.v*dt*.9;
    x0=this.cx+Math.cos(p.a)*p.r; y0=this.cy+Math.sin(p.a)*p.r; x1=this.cx+Math.cos(p.a)*nr; y1=this.cy+Math.sin(p.a)*nr;
    k=Math.floor((.5+.5*Math.sin(p.a*2+now*.0004))*15.99); P[k].moveTo(x0,y0); P[k].lineTo(x1,y1);
    p.r=nr; if(nr>lim) this.s[i]=this.sp(false);}
   ctx.lineWidth=1.6; for(k=0;k<16;k++){ctx.strokeStyle='rgba('+mix(k/15)+','+(.6*K)+')'; ctx.stroke(P[k]);}
  }};

 function cursorGlow(now){
  if(mx<-1e3) return; var r=210*S, c=mix(wave(now,.0007,0)), g=ctx.createRadialGradient(mx,my,0,mx,my,r);
  g.addColorStop(0,'rgba('+c+','+(.13*K)+')'); g.addColorStop(1,'rgba('+c+',0)'); ctx.fillStyle=g; ctx.fillRect(mx-r,my-r,r*2,r*2);
 }
 function render(now,dt){
  var t0=performance.now(), s=ST[style]; if(s.clear) ctx.clearRect(0,0,W,H);
  s.draw(now,dt); cursorGlow(now); window.__bg={ms:performance.now()-t0,style:style};
 }
 function frame(now){
  if(!on) return; requestAnimationFrame(frame);
  if(now-last<33) return; var dt=Math.min(now-last,100)/1000; last=now; render(now,dt);
 }
 function warm(){ ctx.clearRect(0,0,W,H); var n=ST[style].clear?1:150; for(var i=0;i<n;i++) render(performance.now()+i*33,.033); }
 function resize(){W=Math.ceil(innerWidth*S); H=Math.ceil(innerHeight*S); cv.width=W; cv.height=H; ST[style].init(); if(!on||still) warm();}
 var toastT=0;
 function toast(msg){var el=document.getElementById('bgtoast'); if(!el) return; el.textContent=msg; el.classList.add('show');
  clearTimeout(toastT); toastT=setTimeout(function(){el.classList.remove('show');},1500);}
 function setStyle(n){style=n; ctx.clearRect(0,0,W,H); ST[style].init(); try{localStorage.setItem('bgStyle4',n)}catch(e){} if(still&&on) warm(); toast('Arka plan: '+LABEL[n]);}
 var swapT=0, autoT=0;
 function swap(n){                                           /* yumuşak geçiş: söner, stil değişir, yeniden belirir */
  cv.style.opacity=0; clearTimeout(swapT);
  swapT=setTimeout(function(){style=n; ST[style].init(); warm(); cv.style.opacity=1; toast('Arka plan: '+LABEL[n]);},900);
 }
 function autoNext(){ if(!on||!AUTO||document.hidden||still) return;
  var i=LIST.indexOf(style); swap(LIST[(i+1)%LIST.length]); }
 function autoReset(){ clearInterval(autoT); if(AUTO&&!still) autoT=setInterval(autoNext,Math.max(5,SEC)*1000); }
 function start(){cv.style.display='block'; if(still){warm();} else {last=0; requestAnimationFrame(frame);} }
 function stop(){cv.style.display='none';}
 addEventListener('resize',resize);
 resize(); if(on) start(); else stop(); autoReset();
 addEventListener('keydown',function(e){
  if(e.target&&/input|textarea/i.test(e.target.tagName)) return;
  var k=(e.key||'').toLowerCase();
  if(k==='b'){on=!on; try{localStorage.setItem('bgOff',on?'0':'1')}catch(x){} if(on) start(); else stop(); toast(on?'Arka plan açık':'Arka plan kapalı');}
  if(k==='t'){var n=NAMES[(NAMES.indexOf(style)+1)%NAMES.length]; if(!on){on=true;try{localStorage.setItem('bgOff','0')}catch(x){} start();} cv.style.opacity=1; clearTimeout(swapT); setStyle(n); autoReset();}
  if(k==='o'){AUTO=!AUTO; try{localStorage.setItem('bgAuto4',AUTO?'1':'0')}catch(x){} autoReset(); toast(AUTO?'Otomatik değişim açık ('+SEC+' sn)':'Otomatik değişim kapalı');}
 });
})();
</script>
</html>"""


def render(body, added, removed, ratio, d_old, d_new, old, new):
    s_old = score(old)[0]
    s_new = score(new)[0]
    delta = s_new - s_old
    cls = "hawk" if delta > 0 else "dove" if delta < 0 else ""
    watch, n_topics = watch_html(old, new)
    try:
        hist_l, hist_r = history_html(history())
    except Exception:
        hist_l = hist_r = ""
    tip = (f"Kaba sözlük skoru, güvenme: sadece sözlükteki kelimeleri sayar, bağlamı anlamaz. "
           f"Eski {s_old:+d}, yeni {s_new:+d}, pozitif = hawkish.")
    values = {
        "DATES": f"{fmt_date(d_old)} → {fmt_date(d_new)}",
        "D_OLD": fmt_date(d_old), "D_NEW": fmt_date(d_new),
        "RATIO": f"{ratio * 100:.1f}",
        "NADD": str(sum(len(x.split()) for x in added)),
        "NDEL": str(sum(len(x.split()) for x in removed)),
        "CLS": cls, "TIP": html.escape(tip), "DELTA": f"{delta:+d}",
        "HERO": facts_html(old, new, d_old, d_new),
        "WATCH": watch, "NTOP": str(n_topics), "BODY": body,
        "NEXT": next_meeting(),
        "PREV": d_new if (len(d_new) == 8 and d_new.isdigit()) else "",
        "NOW": datetime.datetime.now().strftime("%d.%m.%Y %H:%M"),
        "NOW_ISO": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "HIST_L": hist_l, "HIST_R": hist_r,
        "BG_ON": "true" if ARKAPLAN else "false", "BG_K": str(float(ARKAPLAN_YOGUNLUK)), "BG_STYLE": ARKAPLAN_STIL,
        "BG_AUTO": "true" if ARKAPLAN_OTO else "false", "BG_SEC": str(int(ARKAPLAN_OTO_SN)), "BG_LIST": json.dumps(ARKAPLAN_OTO_LISTE),
        "RCH_L": rail_charts(RAIL_LEFT), "RCH_R": rail_charts(RAIL_RIGHT),
        "TICKER": json.dumps({
            "symbols": [{"proName": p, "title": t} for p, t in TICKER],
            "showSymbolLogo": False, "colorTheme": "dark", "isTransparent": True,
            "displayMode": "adaptive", "locale": "tr"}, ensure_ascii=False),
    }
    page = PAGE
    for k, v in values.items():
        page = page.replace("@@" + k + "@@", v)
    return page


# ---------------------------------------------------------------------------
# YEREL ADRES: sayfayı dosya (file://) yerine bilgisayarının kendi içindeki
# http://127.0.0.1:PORT adresinden açar. Dışarıdan kimse erişemez (sadece 127.0.0.1).
# Canlı piyasa widget'ları dosya olarak açılan sayfalarda sorun çıkarabiliyor.
# ---------------------------------------------------------------------------
class _Handler(http.server.BaseHTTPRequestHandler):
    page = b""

    def do_GET(self):
        if self.path.split("?")[0] in ("/", "/fomc_diff.html"):
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(self.page)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(self.page)
        else:
            self.send_error(404)

    def log_message(self, *args):      # konsolu kirletmesin
        pass


def make_server(path):
    """Boş bir port bulup sunucuyu kurar. (sunucu, url) ya da None döner."""
    handler = type("H", (_Handler,), {"page": open(path, "rb").read()})
    for port in range(8765, 8785):
        try:
            srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
            return srv, f"http://127.0.0.1:{port}/fomc_diff.html"
        except OSError:
            continue
    return None


def serve_and_open(path):
    made = make_server(path)
    if made is None:                                  # port bulunamazsa eski yöntem
        webbrowser.open("file://" + path)
        return
    srv, url = made
    print(f"Sayfa açık: {url}")
    print("Bu siyah pencereyi sayfa açıkken kapatma gerekmiyor ama kapatırsan sayfa yenilenemez.")
    print("Bitirince pencereyi kapat (ya da Ctrl+C).")
    webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


def main():
    args = sys.argv[1:]
    publish = "--yayinla" in args
    args = [a for a in args if a != "--yayinla"]
    if len(args) == 3 and args[0] == "--files":
        old, new = open(args[1], encoding="utf-8").read(), open(args[2], encoding="utf-8").read()
        d_old, d_new = args[1], args[2]
    elif len(args) == 2 and all(re.fullmatch(r"\d{8}", x) for x in args):
        d_old, d_new = args
        try:
            old, new = fetch_statement(d_old), fetch_statement(d_new)
        except Exception as e:
            sys.exit(f"Metin alınamadı: {e}")
    elif len(args) == 0:
        d_old, d_new = pick_latest_two()
        print(f"Otomatik bulunan toplantılar: {d_old} → {d_new}")
        old, new = fetch_statement(d_old), fetch_statement(d_new)
    else:
        sys.exit(__doc__)
    body, added, removed, ratio = build_diff(old, new)
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fomc_diff.html")
    page = render(body, added, removed, ratio, d_old, d_new, old, new)
    with open(path, "w", encoding="utf-8") as f:
        f.write(page)
    s_o, s_n = score(old)[0], score(new)[0]
    print(f"Hazır: fomc_diff.html | ton skoru {s_o:+d} → {s_n:+d} (fark {s_n - s_o:+d})")
    if publish:                                   # internete yayın: sunucu ya da tarayıcı açma
        out = os.path.join(os.path.dirname(os.path.abspath(__file__)), "site")
        os.makedirs(out, exist_ok=True)
        with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
            f.write(page)
        print("Yayın klasörü hazır: site/index.html")
        return
    serve_and_open(path)


if __name__ == "__main__":
    main()
