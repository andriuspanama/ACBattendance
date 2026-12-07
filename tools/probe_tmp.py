import re, json, sys, csv, time, requests
UA = "ACBattendance-probe/1.0 (github.com/andriuspanama/ACBattendance)"
S = requests.Session(); S.headers["User-Agent"] = UA
ARENAS = [("Toyota Arena Tokyo","東京都江東区青海一丁目３番１号","TOYOTA ARENA TOKYO"),("Openhouse Arena Ota","群馬県太田市飯塚町1059-1","オープンハウスアリーナ太田"),
("Adastria Mito Arena","茨城県水戸市緑町2-3-10","アダストリアみとアリーナ"),("Nissin Electric Arena Kyoto","京都府京都市右京区西京極新明町1","京都市体育館"),
("Hokkai Kita-Yale","北海道札幌市豊平区豊平5条11-1-1","北海きたえーる"),("Xebio Arena Sendai","宮城県仙台市太白区あすと長町1丁目4-10","ゼビオアリーナ仙台"),
("Nikkan Arena Tochigi","栃木県宇都宮市西川田4丁目1-1","日環アリーナ栃木"),("Tokyu Dresser Todoroki Arena","神奈川県川崎市中原区等々力1-3","とどろきアリーナ"),
("White Ring","長野県長野市真島町真島2268-1","ホワイトリング"),("Glion Arena Kobe","兵庫県神戸市中央区新港町2-3","GLION ARENA KOBE"),
("Lala Arena Tokyo-Bay","千葉県船橋市浜町2丁目5番15号","LaLa arena TOKYO-BAY"),("Chibagin Arena","千葉県千葉市中央区問屋町1-20","千葉ポートアリーナ"),
("Yokohama Buntai","神奈川県横浜市中区不老町2丁目7番1","横浜BUNTAI"),("Ykk Ap Arena","富山県富山市湊入船町12番1号","富山市総合体育館"),
("Shiga Daihatsu Arena","滋賀県大津市上田上中野町779番地","滋賀ダイハツアリーナ"),("Ookini Arena Maishima","大阪府大阪市此花区北港緑地2-2-15","おおきにアリーナ舞洲"),
("Cna Arena ☆ Akita","秋田県秋田市八橋本町6丁目12-20","秋田県立体育館"),("Tochigin Brex Arena Utsunomiya","栃木県宇都宮市元今泉5-6-18","宇都宮市体育館"),
("Ig Arena","愛知県名古屋市北区名城1丁目4-1","IGアリーナ"),("Kariyashi Taiikukan","愛知県刈谷市逢妻町4丁目32","刈谷市体育館"),
("Asue Arena Osaka","大阪府大阪市港区田中3-1-40","大阪市中央体育館"),("Toyohashi City Gymnasium","愛知県豊橋市神野新田町字メノ割1-3","豊橋市総合体育館"),
("Wing Arena Kariya","愛知県刈谷市築地町荒田1","ウィングアリーナ刈谷"),("Funabashi Arena","千葉県船橋市習志野台7-5-1","船橋アリーナ")]
print("######## GEO")
for en, adr, ja in ARENAS:
    lat = lon = ""
    for q in (adr, ja):
        try:
            r = S.get("https://nominatim.openstreetmap.org/search", params={"q": q, "format": "json", "limit": 1, "countrycodes": "jp"}, timeout=30)
            j = r.json()
            if j: lat, lon = j[0]["lat"], j[0]["lon"]; break
        except Exception as e: print("geo err", en, e)
        time.sleep(1.2)
    cap = ""
    try:
        r = S.get("https://ja.wikipedia.org/w/api.php", params={"action": "query", "prop": "revisions", "rvprop": "content", "rvslots": "main", "titles": ja, "redirects": 1, "format": "json"}, timeout=30)
        pages = r.json()["query"]["pages"]
        txt = next(iter(pages.values())).get("revisions", [{}])[0].get("slots", {}).get("main", {}).get("*", "")
        m = re.findall(r"収容人(?:員|数)\s*=\s*([^\n|]{1,120})", txt)
        cap = " / ".join(x.strip() for x in m)[:200]
        title = next(iter(pages.values())).get("title")
    except Exception as e:
        title = f"ERR {e}"
    print(f"{en} | {lat} | {lon} | wiki:{title} | {cap}")
    time.sleep(1.0)
