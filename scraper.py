import json
import re
from datetime import datetime
from urllib.parse import urljoin
import requests
from bs4 import BeautifulSoup

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8,en;q=0.7"
}

def get_soup(url):
    res = requests.get(url, headers=HEADERS, timeout=15)
    res.raise_for_status()
    res.encoding = res.apparent_encoding
    return BeautifulSoup(res.text, "html.parser")

def fetch_detail_text(url):
    if url.lower().endswith(".pdf"):
        return "Bu ilan PDF formatındadır. Aşağıdaki butondan orijinal dosyayı görüntüleyebilirsiniz."
    try:
        soup = get_soup(url)
        for tag in soup(["script", "style", "nav", "header", "footer"]):
            tag.decompose()
        main = soup.find(["main", "article"]) or soup.body
        text = main.get_text(separator="\n", strip=True) if main else ""
        return re.sub(r"\n{3,}", "\n\n", text)[:4000]
    except Exception:
        return "İlan detayı otomatik çekilemedi. Orijinal sayfadan görüntüleyebilirsiniz."

def scrape_resmi_gazete():
    base_url = "https://www.resmigazete.gov.tr/"
    items = []
    try:
        soup = get_soup(base_url)
        for a in soup.select(".fihrist-item a, #html-content a"):
            title = " ".join(a.get_text().split())
            href = a.get("href")
            if len(title) > 15 and href and not href.startswith("javascript"):
                full_url = urljoin(base_url, href)
                items.append({
                    "source": "resmigazete",
                    "sourceName": "Resmi Gazete",
                    "title": title,
                    "date": datetime.now().strftime("%d.%m.%Y"),
                    "url": full_url,
                    "detail": fetch_detail_text(full_url)
                })
                if len(items) >= 15:
                    break
    except Exception as e:
        print(f"Resmi Gazete hatası: {e}")
    return items

def scrape_kamu_ilan():
    base_url = "https://kamuilan.sbb.gov.tr/"
    items = []
    seen = set()
    try:
        soup = get_soup(base_url)
        for a in soup.find_all("a", href=True):
            title = " ".join(a.get_text().split())
            href = a["href"]
            if len(title) > 20 and any(k in href.lower() for k in ["ilan", "detay", "id="]):
                full_url = urljoin(base_url, href)
                if full_url not in seen:
                    seen.add(full_url)
                    items.append({
                        "source": "kamuilan",
                        "sourceName": "Kamu İlan (SBB)",
                        "title": title,
                        "date": datetime.now().strftime("%d.%m.%Y"),
                        "url": full_url,
                        "detail": fetch_detail_text(full_url)
                    })
                if len(items) >= 15:
                    break
    except Exception as e:
        print(f"Kamu İlan hatası: {e}")
    return items

def scrape_kariyer_kapisi():
    base_url = "https://isealimkariyerkapisi.cbiko.gov.tr/"
    items = []
    seen = set()
    try:
        soup = get_soup(base_url)
        for a in soup.find_all("a", href=True):
            title = " ".join(a.get_text().split())
            href = a["href"]
            if len(title) > 20 and not href.startswith(("#", "javascript")):
                full_url = urljoin(base_url, href)
                if full_url not in seen:
                    seen.add(full_url)
                    items.append({
                        "source": "kariyer",
                        "sourceName": "Kariyer Kapısı",
                        "title": title,
                        "date": datetime.now().strftime("%d.%m.%Y"),
                        "url": full_url,
                        "detail": fetch_detail_text(full_url)
                    })
                if len(items) >= 15:
                    break
    except Exception as e:
        print(f"Kariyer Kapısı hatası: {e}")
    return items

def main():
    all_data = {
        "updatedAt": datetime.now().strftime("%d.%m.%Y %H:%M"),
        "items": scrape_kamu_ilan() + scrape_kariyer_kapisi() + scrape_resmi_gazete()
    }
    with open("ilanlar.json", "w", encoding="utf-8") as f:
        json.dump(all_data, f, ensure_ascii=False, indent=2)
    print(f"Toplam {len(all_data['items'])} ilan kaydedildi.")

if __name__ == "__main__":
    main()
