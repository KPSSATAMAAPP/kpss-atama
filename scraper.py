import importlib.util
import json
import py_compile
import re
import subprocess
from pathlib import Path
from lxml import html as lxml_html

# ---------------------------------------------------------------------------
# 1. scraper.py
# ---------------------------------------------------------------------------
SCRAPER_PY = r'''# -*- coding: utf-8 -*-
"""
Kamu Atama ve İlan Takip Botu
Kaynaklar:
  - https://kamuilan.sbb.gov.tr/
  - https://www.resmigazete.gov.tr/
  - https://kariyerkapisi.gov.tr/isealim

Çıkarılan Koşullar:
  - Öğrenim düzeyi (Ortaöğretim / Ön Lisans / Lisans)
  - KPSS puan türü ve taban puanı (P3, P93, P94 vb. veya KPSS'siz)
  - Gerekli sertifikalar (Bilgisayar, SRC, Özel Güvenlik, Hijyen, YDS vb.)
  - Gerekli ehliyet sınıfı (A, B, C, CE, D, DE vb.)
  - Tecrübe / deneyim şartları (yıl ve detay)
"""

import hashlib
import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin

import requests
import urllib3
from lxml import html as lxml_html

try:
    from playwright.sync_api import sync_playwright
    PLAYWRIGHT_AVAILABLE = True
except ImportError:
    PLAYWRIGHT_AVAILABLE = False

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

TR_TZ = timezone(timedelta(hours=3))
OUTPUT_FILE = Path("ilanlar.json")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7",
}

RG_KEYWORDS = (
    "personel", "memur", "sözleşmeli", "sozlesmeli", "işçi", "isci",
    "alım", "alim", "kpss", "uzman", "müfettiş", "mufettis", "denetçi",
    "denetci", "öğretim", "ogretim", "akademik", "bilişim", "bilisim",
    "mühendis", "muhendis", "tekniker", "büro", "buro", "destek personeli",
    "avukat", "hemşire", "hemsire", "sağlık", "saglik", "sınav", "sinav",
    "atama", "kadro", "istihdam", "asistan", "araştırma görevlisi",
    "koruma ve güvenlik", "zabıt katibi", "mübaşir", "infaz", "şoför"
)

CERTIFICATE_PATTERNS = [
    ("Bilgisayar İşletmenliği (MEB)", r"bilgisayar\s+işletmen|bilgisayar\s+sertifika|meb\s+onaylı\s+bilgisayar"),
    ("Özel Güvenlik Kimlik Kartı", r"özel\s+güvenlik\s+(?:görevlisi\s+)?kimlik\s+kart|silahlı\s+özel\s+güvenlik|silahsız\s+özel\s+güvenlik|5188"),
    ("SRC Belgesi", r"\bsrc\s*[1-5]?\b|src\s+belge"),
    ("Psikoteknik Belgesi", r"psikoteknik"),
    ("Hijyen Sertifikası", r"hijyen\s+(?:eğitimi|sertifika|belge)"),
    ("İlk Yardım Sertifikası", r"ilk\s*yardım\s+(?:sertifika|belge)"),
    ("YDS / YÖKDİL", r"\byds\b|\byökdil\b|yabancı\s+dil\s+(?:puan|belge|sınav)"),
    ("Mesleki Yeterlilik (MYK)", r"mesleki\s+yeterlilik|\bmyk\b|ustalık\s+belge|kalfalık\s+belge"),
    ("İş Sağlığı ve Güvenliği (İSG)", r"iş\s+sağlığı\s+ve\s+güvenliği|\bisg\b|a\s+sınıfı\s+iş\s+güvenliği"),
    ("Kalorifer Ateşçisi Belgesi", r"kalorifer\s+ateşçi|doğalgaz\s+yakıtlı\s+kalorifer"),
    ("Daktilo / Klavye Sertifikası", r"daktilo|klavye\s+uygulama|f\s+klavye|q\s+klavye"),
    ("Aşçılık / Mutfak Belgesi", r"aşçılık\s+(?:sertifika|belge|ustalık)"),
    ("İş Makinesi Operatörlüğü (G)", r"operatörlük\s+belge|iş\s+makinesi\s+operatör"),
    ("Dalgıç / Cankurtaran Belgesi", r"cankurtaran|balıkadam|dalgıç\s+belge"),
]

TURKISH_CITIES = [
    "Adana", "Adıyaman", "Afyonkarahisar", "Ağrı", "Aksaray", "Amasya", "Ankara",
    "Antalya", "Ardahan", "Artvin", "Aydın", "Balıkesir", "Bartın", "Batman",
    "Bayburt", "Bilecik", "Bingöl", "Bitlis", "Bolu", "Burdur", "Bursa",
    "Çanakkale", "Çankırı", "Çorum", "Denizli", "Diyarbakır", "Düzce", "Edirne",
    "Elazığ", "Erzincan", "Erzurum", "Eskişehir", "Gaziantep", "Giresun",
    "Gümüşhane", "Hakkari", "Hatay", "Iğdır", "Isparta", "İstanbul", "İzmir",
    "Kahramanmaraş", "Karabük", "Karaman", "Kars", "Kastamonu", "Kayseri",
    "Kırıkkale", "Kırklareli", "Kırşehir", "Kilis", "Kocaeli", "Konya", "Kütahya",
    "Malatya", "Manisa", "Mardin", "Mersin", "Muğla", "Muş", "Nevşehir", "Niğde",
    "Ordu", "Osmaniye", "Rize", "Sakarya", "Samsun", "Siirt", "Sinop", "Sivas",
    "Şanlıurfa", "Şırnak", "Tekirdağ", "Tokat", "Trabzon", "Tunceli", "Uşak",
    "Van", "Yalova", "Yozgat", "Zonguldak"
]


def tr_lower(text: str) -> str:
    if not text:
        return ""
    return (
        text.replace("İ", "i")
        .replace("I", "ı")
        .replace("Ğ", "ğ")
        .replace("Ü", "ü")
        .replace("Ş", "ş")
        .replace("Ö", "ö")
        .replace("Ç", "ç")
        .lower()
    )


def clean_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def clean_multiline(text: str) -> str:
    if not text:
        return ""
    lines = [clean_text(line) for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def make_id(source: str, url: str, title: str) -> str:
    raw = f"{source}|{url}|{tr_lower(title)}".encode("utf-8", errors="ignore")
    return f"{source}_{hashlib.md5(raw).hexdigest()[:12]}"


def normalize_date(raw: str) -> str:
    if not raw:
        return ""
    s = str(raw).strip()
    m_iso = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m_iso:
        return f"{m_iso.group(3)}.{m_iso.group(2)}.{m_iso.group(1)}"
    m_tr = re.search(r"(\d{1,2})[./-](\d{1,2})[./-](\d{4})", s)
    if m_tr:
        return f"{int(m_tr.group(1)):02d}.{int(m_tr.group(2)):02d}.{m_tr.group(3)}"
    return ""


def parse_tr_date(date_str: str) -> Optional[datetime]:
    norm = normalize_date(date_str)
    if not norm:
        return None
    try:
        return datetime.strptime(norm, "%d.%m.%Y").replace(tzinfo=TR_TZ)
    except ValueError:
        return None


def extract_dates(text: str) -> List[str]:
    out = []
    for d in re.findall(r"\b\d{1,2}[./-]\d{1,2}[./-]\d{4}\b", text or ""):
        n = normalize_date(d)
        if n and n not in out:
            out.append(n)
    return out


def guess_institution(title: str, fallback: str = "Kamu Kurumu") -> str:
    if not title:
        return fallback
    m = re.search(
        r"^(.+?(?:Bakanlığı|Başkanlığı|Genel Müdürlüğü|Müdürlüğü|Üniversitesi|Belediyesi|"
        r"Kurumu|Kurulu|Valiliği|Kaymakamlığı|Enstitüsü|Ajansı|Hastanesi|Komutanlığı))",
        title,
        re.IGNORECASE,
    )
    if m and len(m.group(1)) <= 115:
        return clean_text(m.group(1))
    parts = re.split(r"\s[-–:|]\s", title)
    if len(parts) > 1 and 4 <= len(parts[0]) <= 95:
        return clean_text(parts[0])
    return fallback


def extract_conditions(title: str, detail: str, institution: str) -> Dict[str, Any]:
    """İlan metninden KPSS, öğrenim, sertifika, ehliyet ve tecrübe şartlarını ayrıştırır."""
    full = f"{title}\n{institution}\n{detail}"
    low = tr_lower(full)

    # 1. Öğrenim düzeyi (Ortaöğretim, Ön Lisans, Lisans)
    education = []
    if re.search(r"ortaöğretim|\blise\b|lise\s+mezun|p94", low):
        education.append("ortaogretim")
    if re.search(r"ön\s?lisans|onlisans|meslek\s+yüksekokul|p93", low):
        education.append("onlisans")
    if re.search(r"(?<!ön\s)(?<!ön)\blisans\b|fakülte|4\s+yıllık|\bp3\b|\bp[1-9]\b", low):
        education.append("lisans")
    if re.search(r"yüksek\s+lisans|doktora|akademik|öğretim\s+üyesi", low):
        education.append("yukseklisans")
    if not education:
        education.append("genel")

    # 2. KPSS alanı / puan türü ve taban puan
    no_kpss = bool(re.search(r"kpss\s+şartı\s+aranmaksızın|kpss'?siz|kpss\s+puanı\s+aranmaksızın|kpss\s+olmadan", low))
    kpss_types = sorted(set(re.findall(r"\bP\d{1,2}\b", full.upper())))
    min_kpss = None
    if not no_kpss:
        kpss_vals = []
        for m in re.finditer(
            r"kpss(?:\s*p\d{1,2})?(?:\s*(?:puan\s+türünden|türünden|en\s+az|taban\s+puanı?|puanı?)?)\s*[:\-]?\s*(?:en\s+az\s+)?\b([5-9]\d)\b",
            low,
        ):
            v = int(m.group(1))
            if 50 <= v <= 95:
                kpss_vals.append(v)
        if not kpss_vals:
            for m in re.finditer(r"taban\s+puan[^0-9]{0,15}\b([5-9]\d)\b", low):
                v = int(m.group(1))
                if 50 <= v <= 95:
                    kpss_vals.append(v)
        if kpss_vals:
            min_kpss = min(kpss_vals)

    if no_kpss:
        kpss_summary = "KPSS Şartı Yok"
    else:
        parts = []
        if kpss_types:
            parts.append(", ".join(kpss_types[:4]))
        if min_kpss:
            parts.append(f"En az {min_kpss} puan")
        kpss_summary = " • ".join(parts) if parts else "İlanda belirtilen KPSS puanı"

    # 3. Gerekli Sertifikalar
    certificates = [label for label, pat in CERTIFICATE_PATTERNS if re.search(pat, low)]
    if not certificates and re.search(r"sertifika|mesleki\s+belge|yetki\s+belgesi", low):
        certificates.append("Özel Sertifika / Belge (İlan Metnine Bakınız)")

    # 4. Gerekli Ehliyet
    driver_classes = []
    for m in re.finditer(
        r"\b(a1|a2|a|b1|be|b|c1e|c1|ce|c|d1e|d1|de|d|e|f|g)\s*(?:veya\s*(a1|a2|a|b|c|ce|d|de|e)\s*)?sınıfı\s*(?:sürücü\s+belgesi|ehliyet)",
        low,
    ):
        for g in m.groups():
            if g and g.upper() not in driver_classes:
                driver_classes.append(g.upper())
    if not driver_classes:
        for m in re.finditer(r"(?:sürücü\s+belgesi|ehliyet)[^.\n]{0,30}\b(a2|b|c|ce|d|de|e)\s*sınıfı", low):
            cls = m.group(1).upper()
            if cls not in driver_classes:
                driver_classes.append(cls)

    requires_driver = bool(driver_classes or re.search(r"ehliyet|sürücü\s+belgesi", low))
    if driver_classes:
        driver_summary = f"{', '.join(driver_classes)} Sınıfı Ehliyet"
    elif requires_driver:
        driver_summary = "Sürücü Belgesi Gerekli (Detaya Bakınız)"
    else:
        driver_summary = "Ehliyet Şartı Yok"

    # 5. Tecrübe / Deneyim Şartı
    exp_years = None
    m_exp = re.search(
        r"(?:en\s+az\s+)?(\d{1,2})\s*(?:\(\w+\)\s*)?yıl\s*(?:mesleki\s+|iş\s+|alanında\s+)?(?:tecrübe|deneyim|çalışmış|hizmet)",
        low,
    )
    if m_exp:
        val = int(m_exp.group(1))
        if 1 <= val <= 20:
            exp_years = val
    requires_experience = bool(
        exp_years is not None
        or re.search(r"tecrübe\s+şart|deneyim\s+şart|iş\s+tecrübe|mesleki\s+deneyim|sgk\s+hizmet\s+dökümü|belgelendirmek\s+kaydıyla\s+çalış", low)
    )
    if exp_years:
        exp_summary = f"En az {exp_years} yıl tecrübe"
    elif requires_experience:
        exp_summary = "Tecrübe / SGK Hizmet Şartı Var"
    else:
        exp_summary = "Tecrübe Şartı Yok"

    # Ek bilgiler: Yaş, Kontenjan, Şehir, Mülakat
    max_age = None
    age_m = re.search(r"(\d{2})\s*yaşını\s*doldurmamış|en\s+fazla\s+(\d{2})\s*yaş|(\d{2})\s*yaş\s*sınır", low)
    if age_m:
        for grp in age_m.groups():
            if grp and 20 <= int(grp) <= 50:
                max_age = int(grp)
                break

    quota_m = re.search(
        r"\b(\d{1,5})\s*(?:adet\s+)?(?:sözleşmeli\s+|daimi\s+|sürekli\s+)?(?:personel|memur|işçi|kadro|kişi|uzman|mühendis|hemşire|büro|destek|şoför)",
        low,
    )
    quota = int(quota_m.group(1)) if quota_m else None

    cities = []
    for city in TURKISH_CITIES:
        c_low = tr_lower(city)
        if re.search(rf"(?<![a-zçğıöşü]){re.escape(c_low)}(?![a-zçğıöşü])", low):
            cities.append(city)
    if re.search(r"81\s+il|türkiye\s+geneli|tüm\s+iller|taşra\s+teşkilatı", low) and not cities:
        cities.append("Türkiye Geneli")
    if not cities:
        cities.append("Belirtilmemiş")

    has_interview = bool(re.search(r"mülakat|sözlü\s+sınav|uygulamalı\s+sınav", low))
    no_interview = bool(re.search(r"mülakatsız|sözlü\s+sınav\s+yapılmaksızın", low)) or (not has_interview)

    return {
        "education": education,
        "minKpss": min_kpss,
        "kpssTypes": kpss_types,
        "noKpss": no_kpss,
        "kpssSummary": kpss_summary,
        "certificates": certificates,
        "requiresCertificate": bool(certificates),
        "driverClasses": driver_classes,
        "requiresDriver": requires_driver,
        "driverSummary": driver_summary,
        "experienceYears": exp_years,
        "requiresExperience": requires_experience,
        "experienceSummary": exp_summary,
        "maxAge": max_age,
        "quota": quota,
        "cities": cities[:6],
        "noInterview": no_interview,
    }


def build_record(
    source: str,
    source_name: str,
    title: str,
    url: str,
    institution: str = "",
    publish_date: str = "",
    deadline: str = "",
    detail: str = "",
) -> Dict[str, Any]:
    title_c = clean_text(title)
    inst_c = clean_text(institution) or guess_institution(title_c, source_name)
    detail_c = clean_multiline(detail) or title_c
    dates = extract_dates(f"{title_c} {publish_date} {deadline} {detail_c[:900]}")

    pub_norm = normalize_date(publish_date) or (dates[0] if dates else datetime.now(TR_TZ).strftime("%d.%m.%Y"))
    dead_norm = normalize_date(deadline)
    if not dead_norm and len(dates) >= 2:
        valid = [(d, parse_tr_date(d)) for d in dates if parse_tr_date(d)]
        if valid:
            valid.sort(key=lambda x: x[1])
            if valid[-1][0] != pub_norm:
                dead_norm = valid[-1][0]

    cond = extract_conditions(title_c, detail_c, inst_c)
    return {
        "id": make_id(source, url, title_c),
        "source": source,
        "sourceName": source_name,
        "title": title_c,
        "institution": inst_c,
        "url": url,
        "publishDate": pub_norm,
        "deadline": dead_norm,
        "detail": detail_c[:5500],
        **cond,
    }


def fetch_html(url: str, timeout: int = 16) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=timeout, verify=False)
    resp.raise_for_status()
    if "charset=" not in resp.headers.get("content-type", "").lower():
        raw = resp.content
        for enc in ("utf-8", "windows-1254", "iso-8859-9"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
    return resp.text


def extract_clean_body_text(html_str: str) -> str:
    if not html_str or not html_str.strip():
        return ""
    try:
        doc = lxml_html.fromstring(html_str)
    except Exception:
        return ""
    for bad in doc.xpath("//script | //style | //noscript | //nav | //header | //footer | //aside"):
        p = bad.getparent()
        if p is not None:
            p.remove(bad)
    targets = doc.xpath("//main | //article | //*[@id='content'] | //*[contains(@class,'ilan-detay')] | //*[contains(@class,'content')]")
    node = targets[0] if targets else doc
    return clean_multiline("\n".join(node.itertext()))[:5500]


def fetch_detail_text(url: str) -> str:
    if not url:
        return ""
    if url.lower().endswith(".pdf"):
        return "Bu ilan resmi PDF formatındadır. Tüm belge ve özel şartları görmek için orijinal ilanı açabilirsiniz."
    try:
        text = extract_clean_body_text(fetch_html(url, timeout=14))
        return text if len(text) > 40 else ""
    except Exception:
        return ""


def parse_resmi_gazete_html(html_str: str, page_url: str, fetch_details: bool = True, max_items: int = 20) -> List[Dict[str, Any]]:
    if not html_str or not html_str.strip():
        return []
    doc = lxml_html.fromstring(html_str)
    items: List[Dict[str, Any]] = []
    seen = set()
    m_date = re.search(r"(\d{4})(\d{2})(\d{2})", page_url)
    page_date = (
        f"{m_date.group(3)}.{m_date.group(2)}.{m_date.group(1)}"
        if m_date
        else datetime.now(TR_TZ).strftime("%d.%m.%Y")
    )

    for a in doc.xpath("//a[@href]"):
        title = clean_text(" ".join(a.itertext()))
        href = (a.get("href") or "").strip()
        if len(title) < 14 or href.startswith(("javascript:", "#", "mailto:")):
            continue
        if not any(k in tr_lower(title) for k in RG_KEYWORDS):
            continue
        full_url = urljoin(page_url, href)
        if full_url in seen:
            continue
        seen.add(full_url)
        detail = fetch_detail_text(full_url) if (fetch_details and len(items) < 12) else title
        items.append(
            build_record(
                source="resmigazete",
                source_name="Resmi Gazete",
                title=title,
                url=full_url,
                publish_date=page_date,
                detail=detail or title,
            )
        )
        if len(items) >= max_items:
            break
    return items


def parse_sbb_html(html_str: str, base_url: str = "https://kamuilan.sbb.gov.tr/", fetch_details: bool = True, max_items: int = 25) -> List[Dict[str, Any]]:
    if not html_str or not html_str.strip():
        return []
    doc = lxml_html.fromstring(html_str)
    items: List[Dict[str, Any]] = []
    seen = set()

    for a in doc.xpath("//a[@href]"):
        title = clean_text(" ".join(a.itertext()))
        href = (a.get("href") or "").strip()
        if len(title) < 10 or href.startswith(("javascript:", "#")):
            continue
        if not any(k in href.lower() for k in ("ilandetay", "ilan", "detay", "id=")):
            continue
        full_url = urljoin(base_url, href)
        if full_url in seen:
            continue
        seen.add(full_url)
        container = a.getparent()
        while container is not None and container.tag not in ("tr", "li", "article", "div"):
            container = container.getparent()
        row_text = clean_text(" ".join(container.itertext())) if container is not None else title
        dates = extract_dates(row_text)
        detail = fetch_detail_text(full_url) if (fetch_details and len(items) < 12) else row_text
        items.append(
            build_record(
                source="kamuilan",
                source_name="Kamu İlan (SBB)",
                title=title,
                url=full_url,
                publish_date=dates[0] if dates else "",
                deadline=dates[1] if len(dates) >= 2 else "",
                detail=detail or row_text,
            )
        )
        if len(items) >= max_items:
            break
    return items


def parse_kariyer_json(payload: Any, base_url: str = "https://kariyerkapisi.gov.tr/isealim") -> List[Dict[str, Any]]:
    rows: List[Dict[str, Any]] = []
    if isinstance(payload, list):
        rows = [x for x in payload if isinstance(x, dict)]
    elif isinstance(payload, dict):
        for k in ("data", "items", "list", "ilanlar", "results", "value", "records"):
            if isinstance(payload.get(k), list):
                rows.extend([x for x in payload[k] if isinstance(x, dict)])

    items: List[Dict[str, Any]] = []
    seen = set()
    for obj in rows:
        title = clean_text(
            str(
                obj.get("baslik")
                or obj.get("ilanBaslik")
                or obj.get("title")
                or obj.get("adi")
                or obj.get("ilanAdi")
                or obj.get("pozisyon")
                or ""
            )
        )
        if len(title) < 5:
            continue
        inst = clean_text(str(obj.get("kurumAdi") or obj.get("kurum") or obj.get("institution") or ""))
        ilan_id = obj.get("id") or obj.get("ilanId") or obj.get("kod")
        raw_url = obj.get("url") or obj.get("link") or obj.get("detayUrl")
        if raw_url and isinstance(raw_url, str):
            full_url = urljoin(base_url, raw_url)
        elif ilan_id:
            full_url = f"https://isealimkariyerkapisi.cbiko.gov.tr/isealim/ilanDetay?id={ilan_id}"
        else:
            full_url = base_url

        key = f"{full_url}|{tr_lower(title)}"
        if key in seen:
            continue
        seen.add(key)
        desc = str(obj.get("aciklama") or obj.get("ozet") or obj.get("detay") or title)
        items.append(
            build_record(
                source="kariyer",
                source_name="Kariyer Kapısı",
                title=title,
                url=full_url,
                institution=inst,
                publish_date=str(obj.get("baslangicTarihi") or obj.get("ilanTarihi") or ""),
                deadline=str(obj.get("bitisTarihi") or obj.get("sonBasvuruTarihi") or ""),
                detail=desc,
            )
        )
    return items


def parse_kariyer_html(html_str: str, base_url: str = "https://kariyerkapisi.gov.tr/isealim", max_items: int = 25) -> List[Dict[str, Any]]:
    if not html_str or not html_str.strip():
        return []
    doc = lxml_html.fromstring(html_str)
    items: List[Dict[str, Any]] = []
    seen = set()
    for a in doc.xpath("//a[@href]"):
        title = clean_text(" ".join(a.itertext()))
        href = (a.get("href") or "").strip()
        if len(title) < 10 or href.startswith(("#", "javascript:", "mailto:")):
            continue
        combined = tr_lower(f"{href} {title}")
        if not any(k in combined for k in ("ilan", "isealim", "alım", "personel", "memur", "uzman", "sözleşmeli", "kadro")):
            continue
        full_url = urljoin(base_url, href)
        key = f"{full_url}|{tr_lower(title)}"
        if key in seen:
            continue
        seen.add(key)
        container = a.getparent()
        while container is not None and container.tag not in ("article", "div", "li", "tr"):
            container = container.getparent()
        card_text = clean_text(" ".join(container.itertext())) if container is not None else title
        dates = extract_dates(card_text)
        items.append(
            build_record(
                source="kariyer",
                source_name="Kariyer Kapısı",
                title=title,
                url=full_url,
                publish_date=dates[0] if dates else "",
                deadline=dates[1] if len(dates) >= 2 else "",
                detail=card_text,
            )
        )
        if len(items) >= max_items:
            break
    return items


def scrape_resmi_gazete(diag: Dict[str, Any]) -> List[Dict[str, Any]]:
    t0 = time.perf_counter()
    today = datetime.now(TR_TZ)
    urls = ["https://www.resmigazete.gov.tr/"]
    for delta in range(0, 3):
        d = today - timedelta(days=delta)
        urls.append(
            f"https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/{d.year}/{d.month:02d}/{d.strftime('%Y%m%d')}-4.htm"
        )
    all_items: List[Dict[str, Any]] = []
    seen = set()
    for u in urls:
        try:
            for it in parse_resmi_gazete_html(fetch_html(u, timeout=15), u, fetch_details=True, max_items=15):
                if it["id"] not in seen:
                    seen.add(it["id"])
                    all_items.append(it)
        except Exception as e:
            print(f"Resmi Gazete uyarı ({u}): {e}")
    diag["resmigazete"] = {"count": len(all_items), "ms": int((time.perf_counter() - t0) * 1000)}
    return all_items[:25]


def scrape_sbb_and_kariyer(diag: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    sbb_items: List[Dict[str, Any]] = []
    kk_items: List[Dict[str, Any]] = []

    t_sbb = time.perf_counter()
    try:
        sbb_items = parse_sbb_html(fetch_html("https://kamuilan.sbb.gov.tr/", timeout=15), fetch_details=True, max_items=25)
    except Exception as e:
        print(f"SBB HTTP uyarı: {e}")

    t_kk = time.perf_counter()
    if PLAYWRIGHT_AVAILABLE:
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(
                    headless=True,
                    args=["--no-sandbox", "--disable-blink-features=AutomationControlled"],
                )
                context = browser.new_context(
                    user_agent=HEADERS["User-Agent"],
                    locale="tr-TR",
                    timezone_id="Europe/Istanbul",
                    ignore_https_errors=True,
                    viewport={"width": 1366, "height": 900},
                )
                page = context.new_page()

                if not sbb_items:
                    try:
                        page.goto("https://kamuilan.sbb.gov.tr/", wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(3500)
                        sbb_items = parse_sbb_html(page.content(), fetch_details=True, max_items=25)
                    except Exception as e:
                        print(f"SBB tarayıcı uyarı: {e}")

                captured_json: List[Any] = []

                def on_resp(resp):
                    try:
                        if "application/json" in resp.headers.get("content-type", "") and resp.status == 200:
                            captured_json.append(resp.json())
                    except Exception:
                        pass

                page.on("response", on_resp)
                try:
                    page.goto("https://kariyerkapisi.gov.tr/isealim", wait_until="domcontentloaded", timeout=35000)
                    try:
                        page.wait_for_load_state("networkidle", timeout=10000)
                    except Exception:
                        pass
                    page.wait_for_timeout(5000)
                    seen_kk = set()
                    for payload in captured_json:
                        for it in parse_kariyer_json(payload):
                            if it["id"] not in seen_kk:
                                seen_kk.add(it["id"])
                                kk_items.append(it)
                    if not kk_items:
                        kk_items = parse_kariyer_html(page.content(), page.url, max_items=25)
                except Exception as e:
                    print(f"Kariyer Kapısı tarayıcı uyarı: {e}")

                browser.close()
        except Exception as e:
            print(f"Playwright uyarı: {e}")

    if not kk_items:
        try:
            kk_items = parse_kariyer_html(fetch_html("https://kariyerkapisi.gov.tr/isealim", timeout=15), max_items=25)
        except Exception as e:
            print(f"Kariyer Kapısı HTTP yedek uyarı: {e}")

    diag["kamuilan"] = {"count": len(sbb_items), "ms": int((time.perf_counter() - t_sbb) * 1000)}
    diag["kariyer"] = {"count": len(kk_items), "ms": int((time.perf_counter() - t_kk) * 1000)}
    return sbb_items, kk_items


def merge_with_existing(new_items: List[Dict[str, Any]], output_path: Path = OUTPUT_FILE) -> List[Dict[str, Any]]:
    existing: List[Dict[str, Any]] = []
    if output_path.exists():
        try:
            existing = json.loads(output_path.read_text(encoding="utf-8")).get("items", [])
        except Exception:
            existing = []

    now = datetime.now(TR_TZ)
    active_sources = {it["source"] for it in new_items}
    merged: Dict[str, Dict[str, Any]] = {it["id"]: it for it in new_items}

    for old in existing:
        oid = old.get("id")
        if not oid or oid in merged:
            continue
        dead_dt = parse_tr_date(old.get("deadline", ""))
        if dead_dt and (now - dead_dt).days > 3:
            continue
        if old.get("source") not in active_sources:
            merged[oid] = old

    result = list(merged.values())
    result.sort(key=lambda x: (parse_tr_date(x.get("publishDate", "")) or datetime(2000, 1, 1, tzinfo=TR_TZ)).timestamp(), reverse=True)
    return result[:120]


def main():
    diag: Dict[str, Any] = {}
    rg_items = scrape_resmi_gazete(diag)
    sbb_items, kk_items = scrape_sbb_and_kariyer(diag)
    final_items = merge_with_existing(sbb_items + kk_items + rg_items, OUTPUT_FILE)

    counts = {
        "all": len(final_items),
        "kamuilan": sum(1 for x in final_items if x.get("source") == "kamuilan"),
        "kariyer": sum(1 for x in final_items if x.get("source") == "kariyer"),
        "resmigazete": sum(1 for x in final_items if x.get("source") == "resmigazete"),
    }

    payload = {
        "updatedAt": datetime.now(TR_TZ).strftime("%d.%m.%Y %H:%M"),
        "counts": counts,
        "diagnostics": diag,
        "items": final_items,
    }
    OUTPUT_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Güncellendi -> Toplam: {counts['all']} | SBB: {counts['kamuilan']} | Kariyer: {counts['kariyer']} | RG: {counts['resmigazete']}")


if __name__ == "__main__":
    main()
'''

# ---------------------------------------------------------------------------
# 2. scrape.yml (.github/workflows/scrape.yml)
# ---------------------------------------------------------------------------
SCRAPE_YML = r'''name: Kamu Ilanlari Guncelle

on:
  schedule:
    - cron: '0 * * * *'
  workflow_dispatch:

permissions:
  contents: write

env:
  FORCE_JAVASCRIPT_ACTIONS_TO_NODE24: true

jobs:
  scrape:
    runs-on: ubuntu-latest
    steps:
      - name: Depoyu indir
        uses: actions/checkout@v4

      - name: Python kur
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Kutuphaneleri ve tarayiciyi yukle
        run: |
          pip install --upgrade pip
          pip install requests lxml playwright urllib3
          playwright install chromium

      - name: Ilanlari cek
        run: python scraper.py

      - name: ilanlar.json dosyasini kaydet
        run: |
          git config --global user.name "github-actions[bot]"
          git config --global user.email "github-actions[bot]@users.noreply.github.com"
          git add ilanlar.json
          if git diff --staged --quiet; then
            echo "Yeni degisiklik yok."
          else
            git commit -m "Ilanlar guncellendi"
            git pull --rebase origin main || true
            git push
          fi
'''

# ---------------------------------------------------------------------------
# 3. index.html (Tek ekranda tüm koşullar: KPSS, Öğrenim, Sertifika, Ehliyet, Tecrübe)
# ---------------------------------------------------------------------------
INDEX_HTML = r'''<!DOCTYPE html>
<html lang="tr">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Atama Bildirim • Kamu & KPSS Koşul Takip Merkezi</title>
  <style>
    :root {
      --bg: #0b1120;
      --bg-soft: #111827;
      --card: #162033;
      --card-hover: #1c2942;
      --border: #24324a;
      --text: #f1f5f9;
      --muted: #94a3b8;
      --accent: #3b82f6;
      --accent-soft: rgba(59, 130, 246, 0.16);
      --green: #10b981;
      --green-soft: rgba(16, 185, 129, 0.15);
      --amber: #f59e0b;
      --amber-soft: rgba(245, 158, 11, 0.16);
      --red: #ef4444;
      --red-soft: rgba(239, 68, 68, 0.15);
      --radius: 14px;
    }
    body.light {
      --bg: #f1f5f9;
      --bg-soft: #ffffff;
      --card: #ffffff;
      --card-hover: #f8fafc;
      --border: #dbe3ee;
      --text: #0f172a;
      --muted: #475569;
      --accent: #2563eb;
      --accent-soft: rgba(37, 99, 235, 0.1);
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Inter, sans-serif;
      background: var(--bg); color: var(--text); line-height: 1.5; min-height: 100vh;
    }
    header {
      position: sticky; top: 0; z-index: 30; background: var(--bg-soft);
      border-bottom: 1px solid var(--border); padding: 12px 20px;
      display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap;
    }
    .brand { display: flex; align-items: center; gap: 10px; }
    .brand-icon {
      width: 38px; height: 38px; border-radius: 10px;
      background: linear-gradient(135deg, #2563eb, #0ea5e9);
      display: grid; place-items: center; font-size: 19px; color: #fff;
    }
    .brand h1 { font-size: 17px; font-weight: 700; }
    .brand small { display: block; font-size: 11px; color: var(--muted); }
    .header-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
    .pill {
      font-size: 12px; padding: 6px 11px; border-radius: 999px;
      border: 1px solid var(--border); background: var(--card); color: var(--muted);
      display: inline-flex; align-items: center; gap: 6px;
    }
    .dot { width: 8px; height: 8px; border-radius: 50%; background: var(--green); }
    .dot.warn { background: var(--amber); }
    .btn {
      border: none; border-radius: 9px; padding: 8px 13px; font-size: 13px;
      font-weight: 600; cursor: pointer; transition: .15s;
      display: inline-flex; align-items: center; justify-content: center; gap: 6px; text-decoration: none;
    }
    .btn-primary { background: var(--accent); color: #fff; }
    .btn-ghost { background: var(--card); color: var(--text); border: 1px solid var(--border); }
    .btn-green { background: var(--green); color: #fff; }
    .btn:hover { filter: brightness(1.08); }

    .layout {
      max-width: 1400px; margin: 0 auto;
      display: grid; grid-template-columns: 315px 1fr; gap: 20px; padding: 18px 20px;
    }
    @media (max-width: 960px) {
      .layout { grid-template-columns: 1fr; padding: 14px; }
      aside { position: static !important; }
    }
    aside {
      background: var(--bg-soft); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 16px; height: fit-content; position: sticky; top: 76px;
    }
    .aside-title {
      display: flex; align-items: center; justify-content: space-between;
      margin-bottom: 12px; padding-bottom: 10px; border-bottom: 1px solid var(--border);
    }
    .aside-title h2 { font-size: 13.5px; text-transform: uppercase; letter-spacing: .5px; color: var(--accent); }
    .field { margin-bottom: 11px; }
    .field label { display: block; font-size: 12px; color: var(--muted); margin-bottom: 4px; font-weight: 500; }
    .field input, .field select {
      width: 100%; padding: 8px 10px; border-radius: 9px;
      border: 1px solid var(--border); background: var(--card); color: var(--text); font-size: 13px; outline: none;
    }
    .field input:focus, .field select:focus { border-color: var(--accent); }
    .row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
    .toggle-box {
      display: flex; align-items: center; justify-content: space-between; gap: 10px;
      background: var(--accent-soft); border: 1px solid var(--accent);
      padding: 10px 12px; border-radius: 10px; margin-top: 8px; cursor: pointer;
    }
    .toggle-box span { font-size: 12.5px; font-weight: 600; }
    .toggle-box input { width: 17px; height: 17px; accent-color: var(--accent); }

    .stats { display: grid; grid-template-columns: repeat(4, 1fr); gap: 10px; margin-bottom: 14px; }
    @media (max-width: 680px) { .stats { grid-template-columns: repeat(2, 1fr); } }
    .stat-card { background: var(--bg-soft); border: 1px solid var(--border); border-radius: 12px; padding: 12px 14px; }
    .stat-card small { font-size: 11.5px; color: var(--muted); display: block; }
    .stat-card strong { font-size: 21px; font-weight: 800; }

    .tabs { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }
    .tab {
      background: var(--bg-soft); border: 1px solid var(--border); color: var(--text);
      padding: 7px 13px; border-radius: 999px; font-size: 13px; font-weight: 600; cursor: pointer;
    }
    .tab.active { background: var(--accent); border-color: var(--accent); color: #fff; }

    .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-bottom: 12px; }
    .chip {
      background: var(--card); border: 1px solid var(--border); color: var(--muted);
      padding: 5px 11px; border-radius: 999px; font-size: 12px; cursor: pointer; font-weight: 500;
    }
    .chip.active { background: var(--accent-soft); color: var(--accent); border-color: var(--accent); font-weight: 600; }

    .toolbar { display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 14px; }
    .toolbar input {
      flex: 1; min-width: 220px; padding: 10px 13px; border-radius: 10px;
      border: 1px solid var(--border); background: var(--bg-soft); color: var(--text); font-size: 13.5px; outline: none;
    }
    .toolbar select {
      padding: 10px 12px; border-radius: 10px; border: 1px solid var(--border);
      background: var(--bg-soft); color: var(--text); font-size: 13px;
    }

    .grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 14px; }
    @media (max-width: 480px) { .grid { grid-template-columns: 1fr; } }
    .card {
      background: var(--card); border: 1px solid var(--border); border-radius: var(--radius);
      padding: 15px; display: flex; flex-direction: column; gap: 10px; transition: .15s;
    }
    .card:hover { transform: translateY(-2px); border-color: var(--accent); background: var(--card-hover); }
    .card-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; }
    .src-badge {
      font-size: 11px; font-weight: 700; padding: 3px 8px; border-radius: 6px;
      background: var(--accent-soft); color: var(--accent);
    }
    .score-pill { font-size: 12px; font-weight: 800; padding: 4px 9px; border-radius: 8px; white-space: nowrap; }
    .score-hi { background: var(--green-soft); color: var(--green); }
    .score-mid { background: var(--amber-soft); color: var(--amber); }
    .score-lo { background: var(--red-soft); color: var(--red); }

    .card h3 { font-size: 15px; font-weight: 700; line-height: 1.38; }
    .inst { font-size: 12.5px; color: var(--muted); }

    /* Koşullar Kutusu (5 Temel Şart Tek Bakışta) */
    .cond-box {
      background: var(--bg-soft); border: 1px solid var(--border); border-radius: 10px;
      padding: 10px 11px; display: grid; grid-template-columns: 1fr; gap: 5px; font-size: 12.2px;
    }
    .cond-row { display: flex; justify-content: space-between; gap: 10px; border-bottom: 1px dashed rgba(148,163,184,0.16); padding-bottom: 4px; }
    .cond-row:last-child { border-bottom: none; padding-bottom: 0; }
    .cond-k { color: var(--muted); white-space: nowrap; font-weight: 600; }
    .cond-v { text-align: right; color: var(--text); font-weight: 500; }
    .cond-v.ok { color: var(--green); }
    .cond-v.warn { color: var(--amber); }

    .card-foot { display: flex; gap: 7px; margin-top: auto; padding-top: 4px; }
    .card-foot .btn { flex: 1; padding: 8px 10px; font-size: 12.5px; }
    .btn-icon { flex: 0 0 auto !important; padding: 8px 10px !important; }
    .empty {
      grid-column: 1 / -1; text-align: center; padding: 40px 20px;
      background: var(--bg-soft); border: 1px dashed var(--border); border-radius: var(--radius); color: var(--muted);
    }

    .modal-bg {
      position: fixed; inset: 0; background: rgba(2, 6, 23, 0.78);
      display: none; align-items: center; justify-content: center; padding: 16px; z-index: 60;
    }
    .modal-bg.open { display: flex; }
    .modal {
      background: var(--bg-soft); border: 1px solid var(--border); border-radius: 16px;
      width: 100%; max-width: 820px; max-height: 88vh; display: flex; flex-direction: column; overflow: hidden;
    }
    .modal-head { padding: 16px 20px; border-bottom: 1px solid var(--border); display: flex; justify-content: space-between; gap: 12px; }
    .modal-body { padding: 18px 20px; overflow-y: auto; display: flex; flex-direction: column; gap: 14px; }
    .summary-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr)); gap: 8px; }
    .sum-box { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 9px 11px; }
    .sum-box small { display: block; font-size: 11px; color: var(--muted); }
    .sum-box strong { font-size: 13px; }
    .detail-text {
      background: var(--card); border: 1px solid var(--border); border-radius: 12px;
      padding: 14px; white-space: pre-wrap; font-size: 13.5px; line-height: 1.65;
    }
    .modal-foot { padding: 12px 20px; border-top: 1px solid var(--border); display: flex; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  </style>
</head>
<body>
<header>
  <div class="brand">
    <div class="brand-icon">🏛️</div>
    <div>
      <h1>Atama Bildirim</h1>
      <small>SBB Kamu İlan • Resmi Gazete • Kariyer Kapısı</small>
    </div>
  </div>
  <div class="header-actions">
    <span class="pill" id="syncStatus"><span class="dot"></span> Yükleniyor...</span>
    <button class="btn btn-ghost" onclick="toggleTheme()" id="themeBtn">☀️ Açık Tema</button>
    <button class="btn btn-primary" onclick="loadData()">🔄 Yenile</button>
  </div>
</header>

<div class="layout">
  <aside>
    <div class="aside-title">
      <h2>🎯 Kişisel Profil & Şartlarım</h2>
      <button class="btn btn-ghost" style="padding:4px 8px;font-size:11px;" onclick="resetProfile()">Sıfırla</button>
    </div>

    <div class="field">
      <label>Öğrenim Düzeyim</label>
      <select id="pEdu" onchange="saveProfile()">
        <option value="all">Tümü</option>
        <option value="ortaogretim">Ortaöğretim (Lise)</option>
        <option value="onlisans">Ön Lisans</option>
        <option value="lisans" selected>Lisans</option>
        <option value="yukseklisans">Yüksek Lisans / Doktora</option>
      </select>
    </div>

    <div class="row2">
      <div class="field">
        <label>KPSS Puanım</label>
        <input type="number" id="pScore" value="75" min="0" max="100" step="0.1" oninput="saveProfile()" />
      </div>
      <div class="field">
        <label>Tecrübem (Yıl)</label>
        <select id="pExp" onchange="saveProfile()">
          <option value="0" selected>Tecrübem Yok (0)</option>
          <option value="1">1 Yıl</option>
          <option value="2">2 Yıl</option>
          <option value="3">3 Yıl</option>
          <option value="5">5+ Yıl</option>
        </select>
      </div>
    </div>

    <div class="field">
      <label>Ehliyetim</label>
      <select id="pDriver" onchange="saveProfile()">
        <option value="yok">Ehliyetim Yok</option>
        <option value="B" selected>B Sınıfı</option>
        <option value="A">A / A2 Sınıfı</option>
        <option value="C">C / CE Sınıfı</option>
        <option value="D">D / DE Sınıfı</option>
      </select>
    </div>

    <div class="field">
      <label>Sahip Olduğum Sertifikalar (virgülle)</label>
      <input type="text" id="pCert" placeholder="Örn: bilgisayar, src, güvenlik, yds" oninput="saveProfile()" />
    </div>

    <div class="field">
      <label>Bölüm / Kadro / Şehir (virgülle)</label>
      <input type="text" id="pDept" placeholder="Örn: büro, mühendis, İzmir, Ankara" oninput="saveProfile()" />
    </div>

    <label class="toggle-box">
      <span>Sadece Bana Uygunlar (%70+)</span>
      <input type="checkbox" id="onlyFit" onchange="saveProfile()" />
    </label>
  </aside>

  <main>
    <div class="stats">
      <div class="stat-card"><small>Toplam Resmi İlan</small><strong id="stTotal">0</strong></div>
      <div class="stat-card"><small>Sana Uygun (%70+)</small><strong id="stFit" style="color:var(--green)">0</strong></div>
      <div class="stat-card"><small>Tecrübe Şartsız</small><strong id="stNoExp" style="color:var(--accent)">0</strong></div>
      <div class="stat-card"><small>Favorilerim</small><strong id="stSaved" style="color:var(--amber)">0</strong></div>
    </div>

    <div class="tabs" id="sourceTabs">
      <button class="tab active" data-src="all" onclick="setSource('all')">Tümü (<span id="cAll">0</span>)</button>
      <button class="tab" data-src="kamuilan" onclick="setSource('kamuilan')">Kamu İlan (<span id="cSbb">0</span>)</button>
      <button class="tab" data-src="resmigazete" onclick="setSource('resmigazete')">Resmi Gazete (<span id="cRg">0</span>)</button>
      <button class="tab" data-src="kariyer" onclick="setSource('kariyer')">Kariyer Kapısı (<span id="cKk">0</span>)</button>
    </div>

    <div class="chips" id="chipBar">
      <button class="chip" data-chip="ortaogretim" onclick="toggleChip('ortaogretim')">Ortaöğretim</button>
      <button class="chip" data-chip="onlisans" onclick="toggleChip('onlisans')">Ön Lisans</button>
      <button class="chip" data-chip="lisans" onclick="toggleChip('lisans')">Lisans</button>
      <button class="chip" data-chip="nokpss" onclick="toggleChip('nokpss')">KPSS'siz</button>
      <button class="chip" data-chip="noexp" onclick="toggleChip('noexp')">Tecrübe Şartı Yok</button>
      <button class="chip" data-chip="nodriver" onclick="toggleChip('nodriver')">Ehliyet Şartı Yok</button>
      <button class="chip" data-chip="nocert" onclick="toggleChip('nocert')">Sertifika Şartı Yok</button>
      <button class="chip" data-chip="saved" onclick="toggleChip('saved')">⭐ Favoriler</button>
    </div>

    <div class="toolbar">
      <input type="search" id="qSearch" placeholder="Kurum, KPSS P3/P93/P94, sertifika, ehliyet veya şehir ara..." oninput="render()" />
      <select id="sortBy" onchange="render()">
        <option value="score">Sırala: Bana En Uygun (%)</option>
        <option value="newest">Sırala: En Yeni İlan</option>
        <option value="deadline">Sırala: Son Başvuru Yaklaşan</option>
      </select>
    </div>

    <div class="grid" id="cards">
      <div class="empty">Resmi ilanlar yükleniyor...</div>
    </div>
  </main>
</div>

<div class="modal-bg" id="modal" onclick="if(event.target===this) closeModal()">
  <div class="modal">
    <div class="modal-head">
      <div>
        <div id="mMeta" style="font-size:12px;color:var(--accent);font-weight:700;margin-bottom:4px;"></div>
        <h2 id="mTitle" style="font-size:16px;"></h2>
      </div>
      <button class="btn btn-ghost" onclick="closeModal()">✕</button>
    </div>
    <div class="modal-body">
      <div class="summary-grid" id="mSummary"></div>
      <div class="detail-text" id="mDetail"></div>
    </div>
    <div class="modal-foot">
      <button class="btn btn-ghost" onclick="closeModal()">Kapat</button>
      <a id="mUrl" href="#" target="_blank" rel="noopener" class="btn btn-green">Orijinal Başvuru Sayfasına Git ↗</a>
    </div>
  </div>
</div>

<script>
const STORAGE = {
  profile: 'kamu_kosul_profile_v1',
  saved: 'kamu_kosul_saved_v1',
  theme: 'kamu_kosul_theme_v1'
};
const EDU_LABELS = {
  ortaogretim: 'Ortaöğretim',
  onlisans: 'Ön Lisans',
  lisans: 'Lisans',
  yukseklisans: 'Lisansüstü',
  genel: 'Genel / İlanda Belirtilmiş'
};

let allItems = [];
let renderedItems = [];
let activeSource = 'all';
let activeChips = new Set();
let savedIds = new Set(JSON.parse(localStorage.getItem(STORAGE.saved) || '[]'));

function trLower(s) {
  return (s || '').replace(/İ/g, 'i').replace(/I/g, 'ı').replace(/Ğ/g, 'ğ')
    .replace(/Ü/g, 'ü').replace(/Ş/g, 'ş').replace(/Ö/g, 'ö').replace(/Ç/g, 'ç').toLowerCase();
}
function escapeHtml(str) {
  return String(str || '').replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;').replace(/'/g, '&#39;');
}
function parseTrDate(d) {
  const m = String(d || '').match(/^(\d{2})\.(\d{2})\.(\d{4})$/);
  return m ? new Date(Number(m[3]), Number(m[2]) - 1, Number(m[1]), 23, 59, 59) : null;
}
function daysLeft(d) {
  const dt = parseTrDate(d);
  return dt ? Math.ceil((dt.getTime() - Date.now()) / 86400000) : null;
}
function formatEdu(arr) {
  return (arr && arr.length ? arr : ['genel']).map(x => EDU_LABELS[x] || x).join(', ');
}

function getProfile() {
  return {
    edu: document.getElementById('pEdu').value,
    score: parseFloat(document.getElementById('pScore').value) || 0,
    exp: parseInt(document.getElementById('pExp').value, 10) || 0,
    driver: document.getElementById('pDriver').value,
    cert: document.getElementById('pCert').value.trim(),
    dept: document.getElementById('pDept').value.trim(),
    onlyFit: document.getElementById('onlyFit').checked
  };
}

function loadProfile() {
  const p = JSON.parse(localStorage.getItem(STORAGE.profile) || '{}');
  if (p.edu) document.getElementById('pEdu').value = p.edu;
  if (p.score !== undefined) document.getElementById('pScore').value = p.score;
  if (p.exp !== undefined) document.getElementById('pExp').value = p.exp;
  if (p.driver) document.getElementById('pDriver').value = p.driver;
  if (p.cert !== undefined) document.getElementById('pCert').value = p.cert;
  if (p.dept !== undefined) document.getElementById('pDept').value = p.dept;
  if (p.onlyFit !== undefined) document.getElementById('onlyFit').checked = p.onlyFit;
  if (localStorage.getItem(STORAGE.theme) === 'light') {
    document.body.classList.add('light');
    document.getElementById('themeBtn').textContent = '🌙 Koyu Tema';
  }
}

function saveProfile() {
  localStorage.setItem(STORAGE.profile, JSON.stringify(getProfile()));
  render();
}

function resetProfile() {
  localStorage.removeItem(STORAGE.profile);
  document.getElementById('pEdu').value = 'lisans';
  document.getElementById('pScore').value = 75;
  document.getElementById('pExp').value = 0;
  document.getElementById('pDriver').value = 'B';
  document.getElementById('pCert').value = '';
  document.getElementById('pDept').value = '';
  document.getElementById('onlyFit').checked = false;
  render();
}

function toggleTheme() {
  const isLight = document.body.classList.toggle('light');
  localStorage.setItem(STORAGE.theme, isLight ? 'light' : 'dark');
  document.getElementById('themeBtn').textContent = isLight ? '🌙 Koyu Tema' : '☀️ Açık Tema';
}

function evaluateMatch(item, prof) {
  let score = 70;
  const fullText = trLower([
    item.title, item.institution, item.detail, item.kpssSummary,
    item.driverSummary, item.experienceSummary, ...(item.certificates || []), ...(item.cities || [])
  ].join(' '));

  // Öğrenim
  const edu = item.education || ['genel'];
  if (prof.edu !== 'all' && !edu.includes('genel')) {
    score += edu.includes(prof.edu) ? 14 : -30;
  }

  // KPSS
  if (item.noKpss) {
    score += 10;
  } else if (item.minKpss) {
    score += prof.score >= item.minKpss ? 12 : -30;
  }

  // Ehliyet
  if (item.requiresDriver) {
    if (prof.driver === 'yok') {
      score -= 22;
    } else if (item.driverClasses && item.driverClasses.length) {
      const ok = item.driverClasses.some(c => c.startsWith(prof.driver));
      score += ok ? 6 : -15;
    }
  }

  // Tecrübe
  if (item.requiresExperience) {
    const reqY = item.experienceYears || 1;
    score += prof.exp >= reqY ? 8 : -20;
  } else {
    score += 4;
  }

  // Sertifika
  const myCerts = prof.cert.split(',').map(x => trLower(x.trim())).filter(Boolean);
  if (item.certificates && item.certificates.length) {
    const certText = trLower(item.certificates.join(' '));
    const hasHit = myCerts.some(c => certText.includes(c));
    score += hasHit ? 8 : -12;
  }

  // Bölüm / Şehir
  const words = prof.dept.split(',').map(x => trLower(x.trim())).filter(Boolean);
  if (words.length) {
    score += words.some(w => fullText.includes(w)) ? 14 : -6;
  }

  return {
    score: Math.max(5, Math.min(100, Math.round(score))),
    daysLeft: daysLeft(item.deadline),
    fullText
  };
}

function setSource(src) {
  activeSource = src;
  document.querySelectorAll('#sourceTabs .tab').forEach(b => b.classList.toggle('active', b.dataset.src === src));
  render();
}
function toggleChip(chip) {
  if (activeChips.has(chip)) activeChips.delete(chip); else activeChips.add(chip);
  document.querySelectorAll('#chipBar .chip').forEach(b => b.classList.toggle('active', activeChips.has(b.dataset.chip)));
  render();
}
function toggleSave(id) {
  if (savedIds.has(id)) savedIds.delete(id); else savedIds.add(id);
  localStorage.setItem(STORAGE.saved, JSON.stringify([...savedIds]));
  render();
}

function openModal(idx) {
  const it = renderedItems[idx];
  if (!it) return;
  document.getElementById('mMeta').textContent = `${it.sourceName} • ${it.institution}`;
  document.getElementById('mTitle').textContent = it.title;
  document.getElementById('mUrl').href = it.url;
  document.getElementById('mDetail').textContent = it.detail || 'Detay metni bulunamadı.';

  const boxes = [
    ['Uygunluk', `%${it._eval.score}`],
    ['Öğrenim Düzeyi', formatEdu(it.education)],
    ['KPSS Alanı / Şartı', it.kpssSummary || 'Belirtilmemiş'],
    ['Gerekli Sertifika', (it.certificates && it.certificates.length) ? it.certificates.join(', ') : 'Özel sertifika tespit edilmedi'],
    ['Gerekli Ehliyet', it.driverSummary || 'Ehliyet Şartı Yok'],
    ['Tecrübe Şartı', it.experienceSummary || 'Tecrübe Şartı Yok'],
    ['Şehir', (it.cities || ['Belirtilmemiş']).join(', ')],
    ['Yayın / Son Başvuru', `${it.publishDate || '-'} / ${it.deadline || 'İlanda'}`]
  ];
  document.getElementById('mSummary').innerHTML = boxes
    .map(([k, v]) => `<div class="sum-box"><small>${escapeHtml(k)}</small><strong>${escapeHtml(v)}</strong></div>`)
    .join('');
  document.getElementById('modal').classList.add('open');
}
function closeModal() { document.getElementById('modal').classList.remove('open'); }

function render() {
  const prof = getProfile();
  const q = trLower(document.getElementById('qSearch').value.trim());
  const sortBy = document.getElementById('sortBy').value;

  const evaluated = allItems.map(it => ({ ...it, _eval: evaluateMatch(it, prof) }));
  document.getElementById('stTotal').textContent = evaluated.length;
  document.getElementById('stFit').textContent = evaluated.filter(x => x._eval.score >= 70).length;
  document.getElementById('stNoExp').textContent = evaluated.filter(x => !x.requiresExperience).length;
  document.getElementById('stSaved').textContent = savedIds.size;

  let list = evaluated;
  if (activeSource !== 'all') list = list.filter(x => x.source === activeSource);
  if (prof.onlyFit) list = list.filter(x => x._eval.score >= 70);
  if (q) list = list.filter(x => x._eval.fullText.includes(q));

  if (activeChips.has('ortaogretim')) list = list.filter(x => (x.education || []).includes('ortaogretim'));
  if (activeChips.has('onlisans')) list = list.filter(x => (x.education || []).includes('onlisans'));
  if (activeChips.has('lisans')) list = list.filter(x => (x.education || []).includes('lisans'));
  if (activeChips.has('nokpss')) list = list.filter(x => x.noKpss);
  if (activeChips.has('noexp')) list = list.filter(x => !x.requiresExperience);
  if (activeChips.has('nodriver')) list = list.filter(x => !x.requiresDriver);
  if (activeChips.has('nocert')) list = list.filter(x => !x.requiresCertificate);
  if (activeChips.has('saved')) list = list.filter(x => savedIds.has(x.id));

  if (sortBy === 'score') list.sort((a, b) => b._eval.score - a._eval.score);
  else if (sortBy === 'deadline') list.sort((a, b) => (a._eval.daysLeft ?? 9999) - (b._eval.daysLeft ?? 9999));
  else list.sort((a, b) => (parseTrDate(b.publishDate)?.getTime() || 0) - (parseTrDate(a.publishDate)?.getTime() || 0));

  renderedItems = list;
  const grid = document.getElementById('cards');
  if (!list.length) {
    grid.innerHTML = `<div class="empty">Seçili koşullara uygun ilan bulunamadı. Filtreleri genişleterek tüm ilanları görebilirsiniz.</div>`;
    return;
  }

  grid.innerHTML = list.map((it, idx) => {
    const s = it._eval.score;
    const scoreCls = s >= 75 ? 'score-hi' : s >= 50 ? 'score-mid' : 'score-lo';
    const certs = (it.certificates && it.certificates.length) ? it.certificates.join(', ') : 'Şart tespit edilmedi';
    return `
      <article class="card">
        <div class="card-head">
          <span class="src-badge">${escapeHtml(it.sourceName)}</span>
          <span class="score-pill ${scoreCls}">%${s} Uygun</span>
        </div>
        <h3>${escapeHtml(it.title)}</h3>
        <div class="inst">${escapeHtml(it.institution)} • 📅 ${escapeHtml(it.publishDate || '')}${it.deadline ? ` → Son: ${escapeHtml(it.deadline)}` : ''}</div>

        <div class="cond-box">
          <div class="cond-row"><span class="cond-k">🎓 Öğrenim</span><span class="cond-v">${escapeHtml(formatEdu(it.education))}</span></div>
          <div class="cond-row"><span class="cond-k">📊 KPSS</span><span class="cond-v ${it.noKpss ? 'ok' : ''}">${escapeHtml(it.kpssSummary || '-')}</span></div>
          <div class="cond-row"><span class="cond-k">📜 Sertifika</span><span class="cond-v ${it.requiresCertificate ? 'warn' : 'ok'}">${escapeHtml(certs)}</span></div>
          <div class="cond-row"><span class="cond-k">🚗 Ehliyet</span><span class="cond-v ${it.requiresDriver ? 'warn' : 'ok'}">${escapeHtml(it.driverSummary || 'Şart Yok')}</span></div>
          <div class="cond-row"><span class="cond-k">💼 Tecrübe</span><span class="cond-v ${it.requiresExperience ? 'warn' : 'ok'}">${escapeHtml(it.experienceSummary || 'Şart Yok')}</span></div>
        </div>

        <div class="card-foot">
          <button class="btn btn-primary" onclick="openModal(${idx})">📄 Tüm Detaylar</button>
          <a class="btn btn-green" href="${escapeHtml(it.url)}" target="_blank" rel="noopener">Başvur ↗</a>
          <button class="btn btn-ghost btn-icon" onclick="toggleSave('${it.id}')" title="Favorile">${savedIds.has(it.id) ? '⭐' : '☆'}</button>
        </div>
      </article>
    `;
  }).join('');
}

async function loadData() {
  const statusEl = document.getElementById('syncStatus');
  statusEl.innerHTML = `<span class="dot warn"></span> Güncelleniyor...`;
  try {
    const res = await fetch('./ilanlar.json?t=' + Date.now());
    if (!res.ok) throw new Error('ilanlar.json bulunamadı');
    const data = await res.json();
    allItems = data.items || [];
    document.getElementById('cAll').textContent = allItems.length;
    document.getElementById('cSbb').textContent = allItems.filter(x => x.source === 'kamuilan').length;
    document.getElementById('cRg').textContent = allItems.filter(x => x.source === 'resmigazete').length;
    document.getElementById('cKk').textContent = allItems.filter(x => x.source === 'kariyer').length;
    statusEl.innerHTML = `<span class="dot"></span> Güncel: ${escapeHtml(data.updatedAt || 'Az önce')}`;
    render();
  } catch (e) {
    statusEl.innerHTML = `<span class="dot warn"></span> Veri bekleniyor`;
    document.getElementById('cards').innerHTML = `
      <div class="empty">
        <strong style="display:block;margin-bottom:8px;color:var(--text);">Henüz ilanlar.json oluşturulmamış.</strong>
        GitHub deponuzda <b>Actions → Kamu Ilanlari Guncelle → Run workflow</b> butonuna bastığınızda 3 resmi sitedeki ilanlar ve tüm başvuru şartları otomatik buraya gelecektir.
      </div>`;
  }
}

loadProfile();
loadData();
</script>
</body>
</html>
'''

# Write downloadable files
Path("scraper.py").write_text(SCRAPER_PY, encoding="utf-8")
Path("scrape.yml").write_text(SCRAPE_YML, encoding="utf-8")
Path("index.html").write_text(INDEX_HTML, encoding="utf-8")

# ---------------------------------------------------------------------------
# AUTOMATED VERIFICATION SUITE
# ---------------------------------------------------------------------------
# 1. Python syntax
py_compile.compile("scraper.py", doraise=True)

# 2. Import and test condition extraction on realistic data from all 3 sources
spec = importlib.util.spec_from_file_location("scraper_mod", "scraper.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

mock_sbb = """
<html><body><table>
  <tr>
    <td><a href="/IlanDetay.aspx?id=101">Sağlık Bakanlığı 120 Sözleşmeli Büro Personeli Alımı (Ön Lisans KPSS P93 en az 70 puan, MEB onaylı bilgisayar işletmenliği sertifikası, en az 2 yıl tecrübe)</a></td>
    <td>06.12.2026 - 20.12.2026 Ankara</td>
  </tr>
  <tr>
    <td><a href="/IlanDetay.aspx?id=102">İzmir Büyükşehir Belediyesi 20 Şoför Alımı (Ortaöğretim lise mezunu, KPSS'siz, D sınıfı sürücü belgesi ve SRC belgesi ile psikoteknik belgesi)</a></td>
    <td>06.12.2026 - 18.12.2026</td>
  </tr>
</table></body></html>
"""
mock_kk = {
    "data": [{
        "id": 7711,
        "kurumAdi": "Hazine ve Maliye Bakanlığı",
        "baslik": "Uzman Yardımcısı Alımı",
        "baslangicTarihi": "2026-12-06",
        "bitisTarihi": "2026-12-26",
        "aciklama": "Lisans mezunu, KPSS P48 en az 75 puan, YDS belgesi istenmektedir. Tecrübe ve ehliyet şartı aranmamaktadır. Ankara."
    }]
}
mock_rg = """
<html><body>
  <a href="/ilanlar/20261206-4-1.pdf">Ege Üniversitesi Rektörlüğünden: 45 Koruma ve Güvenlik Görevlisi Alımı (Ortaöğretim KPSS P94 65 puan, silahlı özel güvenlik kimlik kartı)</a>
  <a href="/ilanlar/20261206-4-2.htm">İhale İlanı: Mal Alımı</a>
</body></html>
"""

r_sbb = mod.parse_sbb_html(mock_sbb, fetch_details=False)
r_kk = mod.parse_kariyer_json(mock_kk)
r_rg = mod.parse_resmi_gazete_html(mock_rg, "https://www.resmigazete.gov.tr/ilanlar/eskiilanlar/2026/12/20261206-4.htm", fetch_details=False)

assert len(r_sbb) == 2 and len(r_kk) == 1 and len(r_rg) == 1
assert "onlisans" in r_sbb[0]["education"] and r_sbb[0]["minKpss"] == 70 and "P93" in r_sbb[0]["kpssTypes"]
assert "Bilgisayar İşletmenliği (MEB)" in r_sbb[0]["certificates"] and r_sbb[0]["experienceYears"] == 2
assert "ortaogretim" in r_sbb[1]["education"] and r_sbb[1]["noKpss"] is True and "D" in r_sbb[1]["driverClasses"]
assert "SRC Belgesi" in r_sbb[1]["certificates"] and "Psikoteknik Belgesi" in r_sbb[1]["certificates"]
assert "lisans" in r_kk[0]["education"] and r_kk[0]["minKpss"] == 75 and "YDS / YÖKDİL" in r_kk[0]["certificates"]
assert "ortaogretim" in r_rg[0]["education"] and "Özel Güvenlik Kimlik Kartı" in r_rg[0]["certificates"]

# 3. Validate index.html DOM & JS IDs + syntax
doc = lxml_html.fromstring(INDEX_HTML)
js_code = re.search(r"<script>([\s\S]*?)</script>", INDEX_HTML).group(1)
ids_html = set(doc.xpath("//@id"))
ids_js = set(re.findall(r"getElementById\(['\"]([^'\"]+)['\"]\)", js_code))
assert not (ids_js - ids_html), f"Missing IDs: {ids_js - ids_html}"
assert js_code.count("{") == js_code.count("}") and js_code.count("(") == js_code.count(")")

# 4. Validate YAML
assert "\t" not in SCRAPE_YML and "contents: write" in SCRAPE_YML and "python scraper.py" in SCRAPE_YML

print("TÜM TESTLER BAŞARIYLA GEÇTİ!")
print("Örnek Ayrıştırılan Koşullar (SBB İlan 1):")
print(json.dumps({
    "title": r_sbb[0]["title"],
    "education": r_sbb[0]["education"],
    "kpssSummary": r_sbb[0]["kpssSummary"],
    "certificates": r_sbb[0]["certificates"],
    "driverSummary": r_sbb[0]["driverSummary"],
    "experienceSummary": r_sbb[0]["experienceSummary"],
}, ensure_ascii=False, indent=2))
print("Örnek Ayrıştırılan Koşullar (SBB İlan 2):")
print(json.dumps({
    "title": r_sbb[1]["title"],
    "education": r_sbb[1]["education"],
    "kpssSummary": r_sbb[1]["kpssSummary"],
    "certificates": r_sbb[1]["certificates"],
    "driverSummary": r_sbb[1]["driverSummary"],
    "experienceSummary": r_sbb[1]["experienceSummary"],
}, ensure_ascii=False, indent=2))
