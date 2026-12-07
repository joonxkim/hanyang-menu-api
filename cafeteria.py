import requests
from bs4 import BeautifulSoup
import datetime
from deep_translator import GoogleTranslator
import json
import re
import time
import os

# ---------------------------------------------------------
# [설정] 날짜 및 기본 정보 세팅
# ---------------------------------------------------------
kst_time = datetime.datetime.utcnow() + datetime.timedelta(hours=9)
monday = kst_time - datetime.timedelta(days=kst_time.weekday())
days_str = ["월", "화", "수", "목", "금", "토", "일"]

headers = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
}

# ---------------------------------------------------------
# [사전 준비 1] 커스텀 번역 사전 (food_dict.json) 로드 및 자동 생성
# ---------------------------------------------------------
dict_file = 'food_dict.json'
if not os.path.exists(dict_file):
    # 번역기가 못 잡는 고유명사나 발음 기호 초기 세팅 (언제든 깃허브에서 직접 추가 가능!)
    default_dict = {
        "설렁탕": {"en": "Seolleongtang", "zh-CN": "雪浓汤(Seolleongtang)"},
        "깍두기": {"en": "Kkakdugi", "zh-CN": "萝卜块(Kkakdugi)"},
        "돈카츠동": {"en": "Tonkatsu Donburi", "zh-CN": "炸猪排丼"}
    }
    with open(dict_file, 'w', encoding='utf-8') as f:
        json.dump(default_dict, f, ensure_ascii=False, indent=4)

with open(dict_file, 'r', encoding='utf-8') as f:
    food_dict = json.load(f)

# ---------------------------------------------------------
# [사전 준비 2] 하드코어 식재료 태그 사전 (tag_rules.json) 로드 및 자동 생성
# ---------------------------------------------------------
tag_file = 'tag_rules.json'
if not os.path.exists(tag_file):
    default_tags = {
        "🐷 돼지고기(Pork/猪肉)": ["돼지", "돈", "제육", "삼겹", "햄", "소시지", "후랑크", "베이컨", "순대", "탕수육", "돈까스", "카츠"],
        "🐄 소고기(Beef/牛肉)": ["소고기", "우육", "불고기", "차돌", "설렁탕", "사골", "육개장", "갈비", "함박", "우삼겹", "규동"],
        "🐔 닭고기(Chicken/鸡肉)": ["닭", "치킨", "가라아게", "찜닭", "깐풍기", "닭갈비", "스리라차치킨"],
        "🦆 오리고기(Duck/鸭肉)": ["오리"],
        "🐟 해산물(Seafood/海鲜)": ["오징어", "새우", "생선", "참치", "멸치", "꽁치", "고등어", "연어", "어묵", "명태", "쭈꾸미", "게맛살", "맛살", "굴소스", "해파리", "다시마", "미역"],
        "🥚 계란(Egg/鸡蛋)": ["계란", "달걀", "후라이", "오므라이스", "지단", "메추리알"],
        "🥛 유제품(Dairy/乳制品)": ["우유", "치즈", "요구르트", "크림", "버터"],
        "🥜 콩/견과(Soy&Nuts/大豆&坚果)": ["땅콩", "아몬드", "호두", "두부", "유부", "된장", "청국장", "콩나물", "비지", "콩가루"],
        "🌾 밀가루(Wheat/小麦)": ["면", "멘", "국수", "소면", "라면", "우동", "스파게티", "파스타", "빵", "샌드위치", "튀김", "만두"]
    }
    with open(tag_file, 'w', encoding='utf-8') as f:
        json.dump(default_tags, f, ensure_ascii=False, indent=4)

with open(tag_file, 'r', encoding='utf-8') as f:
    tag_rules = json.load(f)

# 태그 추출을 위한 판독기 함수
def extract_tags(menu_text):
    if not menu_text: return []
    tags = set()
    for tag_name, keywords in tag_rules.items():
        for keyword in keywords:
            if keyword in menu_text:
                tags.add(tag_name)
                break # 한 카테고리에서 하나라도 발견되면 더 이상 검사 안 함
    return list(tags)

# ---------------------------------------------------------
# [1단계] 주간 메뉴 크롤링 및 가로->세로 파싱
# ---------------------------------------------------------
# 요일별 빈 리스트 생성 (예: "2026-06-08(월)": [])
crawled_data = {}
day_keys = []
for i in range(7):
    day_key = f"{(monday + datetime.timedelta(days=i)).strftime('%Y-%m-%d')}({days_str[i]})"
    crawled_data[day_key] = []
    day_keys.append(day_key)

print("🔍 한양대 학식 주간 식단표 단일 크롤링을 시도합니다...")

weekly_url = "https://fnb.hanyang.ac.kr/front/fnbmMdMenu"

def parse_dorm_week(html, expected_monday):
    # Use visible text boundaries rather than undocumented CSS classes.
    soup = BeautifulSoup(html, 'html.parser')
    for node in soup(["script", "style", "noscript"]):
        node.decompose()
    tokens = [" ".join(t.split()) for t in soup.stripped_strings]
    tokens = [t for t in tokens if t]
    target = "제2학생생활관 식당"
    week_heading = re.compile(r"^이번주\s*메뉴$")
    date_pattern = re.compile(r"(\d{4}-\d{2}-\d{2})\s*\(월요일\)\s*~\s*(\d{4}-\d{2}-\d{2})")
    # The weekly modal follows the dorm restaurant information.
    candidates = []
    for i, token in enumerate(tokens):
        if token != target:
            continue
        for j in range(i + 1, len(tokens)):
            if tokens[j] in (target, "신소재공학관 식당"):
                break
            if week_heading.fullmatch(tokens[j]):
                candidates.append(j)
                break
    if len(candidates) != 1:
        raise ValueError(f"Expected one dorm weekly menu, found {len(candidates)}")
    start = candidates[0]
    date_idx = None
    for j in range(start + 1, min(start + 12, len(tokens))):
        match = date_pattern.search(" ".join(tokens[j:j+5]))
        if match:
            if match.group(1) != expected_monday:
                raise ValueError(f"Source week {match.group(1)} != {expected_monday}")
            # Find the first weekday after the date range.
            date_idx = j
            break
    if date_idx is None:
        raise ValueError("Dorm weekly date range missing")
    result = {key: [] for key in day_keys}
    current_day = None
    current_meal = None
    chunks = []
    seen_days = []
    def flush():
        if current_day is not None and current_meal and chunks:
            raw = " ".join(chunks).strip()
            if raw and raw not in ("-", ".", "등록된 메뉴가 없습니다."):
                result[day_keys[current_day]].append({"type": current_meal, "raw_text": raw})
    for token in tokens[date_idx:]:
        if token in ("신소재공학관 식당", "이번주 메뉴", "이번주메뉴") or (token == "닫기" and current_day is not None):
            break
        if token in days_str:
            flush()
            idx = days_str.index(token)
            if seen_days and idx <= seen_days[-1]:
                raise ValueError("Unexpected weekday order")
            seen_days.append(idx)
            current_day, current_meal, chunks = idx, None, []
        elif token in ("조식", "중식", "석식") and current_day is not None:
            flush()
            current_meal, chunks = token, []
        elif current_meal and current_day is not None:
            if token == "204":
                break
            chunks.append(token)
    flush()
    if seen_days != list(range(6)) and seen_days != list(range(7)):
        raise ValueError(f"Incomplete dorm weekly menu: {seen_days}")
    count = sum(map(len, result.values()))
    if count == 0:
        raise ValueError("No dorm meals found; refusing to overwrite JSON")
    for key, meals in result.items():
        types = [meal["type"] for meal in meals]
        if len(types) != len(set(types)):
            raise ValueError(f"Duplicate meal types: {key}")
    print(f"Parsed {count} dorm meals for {expected_monday}")
    return result

response = requests.get(weekly_url, headers=headers, timeout=30)
response.raise_for_status()
try:
    crawled_data = parse_dorm_week(response.text, monday.strftime('%Y-%m-%d'))
except ValueError:
    diagnostic = BeautifulSoup(response.text, 'html.parser')
    print("HTTP status:", response.status_code, "Final URL:", response.url)
    print("Page title:", diagnostic.title.get_text(strip=True) if diagnostic.title else "")
    print("HTML length:", len(response.content))
    print("Public page text:", " | ".join(diagnostic.stripped_strings)[:24000])
    print("Script sources:", [tag.get("src") for tag in diagnostic.find_all("script") if tag.get("src")])
    for tag in diagnostic.find_all("script"):
        if not tag.get("src"):
            script = tag.get_text()
            if any(word in script.lower() for word in ("menu", "ajax", "fetch", "804")):
                print("Menu script:", script[:10000])
    for node in diagnostic.find_all(string=re.compile("제2학생생활관|이번주|이번 주"))[:12]:
        print("Menu markup:", str(node.parent.parent)[:4000])
    raise

# ---------------------------------------------------------
# [2단계] 스마트 구글 번역 & 식재료 태그 분석 단계
# ---------------------------------------------------------
print("✅ 크롤링 및 파싱 완료. 스마트 번역 및 식재료 태그 분석을 개시합니다...")

translator_en = GoogleTranslator(source='ko', target='en')
translator_zh = GoogleTranslator(source='ko', target='zh-CN')

def smart_translate(text, target_lang):
    if not text: return ""
    translator = translator_en if target_lang == 'en' else translator_zh
    
    # 1. 번역 전 가로채기 (커스텀 사전에 있는 단어 미리 치환)
    for ko_word, trans_dict in food_dict.items():
        if ko_word in text and target_lang in trans_dict:
            text = text.replace(ko_word, trans_dict[target_lang])
            
    # 2. 번역 실행
    try:
        translated = translator.translate(text)
        time.sleep(0.5) # 트래픽 제한 우회
        return translated
    except Exception as e:
        print(f"🚨 {target_lang} 번역 실패: {e}")
        return text 

final_weekly_menu = {}

for day_key, menus in crawled_data.items():
    final_daily = []
    
    for temp_menu in menus:
        m_type = temp_menu["type"]
        
        if temp_menu.get("raw_text"):
            kor_full = temp_menu["raw_text"]
            eng_full = smart_translate(kor_full, 'en')
            chn_full = smart_translate(kor_full, 'zh-CN')
        else:
            kor_full = f"{temp_menu['prefix']} {temp_menu['kor_main']} {temp_menu['side_dishes']}".strip()
            
            # 영어는 반찬만 번역 후 메인 메뉴 영어 이름과 합치기
            eng_sides = smart_translate(temp_menu["side_dishes"], 'en')
            eng_full = f"{temp_menu['eng_main']}, {eng_sides}".strip() if temp_menu['eng_main'] else eng_sides

            # 중국어는 전체 문장 번역
            chn_full = smart_translate(kor_full, 'zh-CN')
        
        # 💡 [핵심] 조립된 한국어 메뉴 텍스트를 기반으로 식재료 태그 자동 추출
        menu_tags = extract_tags(kor_full)
        
        final_daily.append({
            "type": m_type,
            "kor": kor_full,
            "eng": eng_full,
            "chn": chn_full,
            "tags": menu_tags # 추출된 태그 배열을 최종 데이터에 추가!
        })
        
    final_weekly_menu[day_key] = final_daily

# ---------------------------------------------------------
# [3단계] JSON 저장 단계
# ---------------------------------------------------------
with open('weekly_menu.json', 'w', encoding='utf-8') as f:
    json.dump(final_weekly_menu, f, ensure_ascii=False, indent=4)
    
print("🎉 weekly_menu.json 파일이 완벽하게 생성되었습니다! (태그 기능 포함)")
