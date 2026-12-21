# -*- coding: utf-8 -*-
"""
AptFinder DB generator. Only publish a management phone bound to one
structured provider record. Unsupported or conflicting records keep their address.
"""

import argparse
import os
import json
import re
import time
from dataclasses import dataclass, asdict, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests


CONFIG_PATH = Path("config.json")
OUTPUT_DIR = Path(".")
DATA_DIR = Path("data")
STATE_PATH = Path("update_state.json")
NAVER_QUEUE_PATH = DATA_DIR / "_naver_queue.json"
REPAIR_QUEUE_PATH = DATA_DIR / "_repair_queue.json"
VERIFY_QUEUE_PATH = DATA_DIR / "_verify_queue.json"

# Ministry catalog 15057332 (national list), 15058453 (basic info).
# The basic response supplies the office phone. The detailed facilities
# operation, fax and operator fields are not telephone evidence.
KAPT_LIST_URL = "https://apis.data.go.kr/1613000/AptListService4/getTotalAptList4"
KAPT_DETAIL_URL = "https://apis.data.go.kr/1613000/AptBasisInfoServiceV6/getAphusBassInfoV6"

KAKAO_KEYWORD_URL = "https://dapi.kakao.com/v2/local/search/keyword.json"
KAKAO_ADDRESS_URL = "https://dapi.kakao.com/v2/local/search/address.json"
NAVER_LOCAL_URL = "https://openapi.naver.com/v1/search/local.json"

# A single landline field. Never pull a substring from a larger number or a snippet.
PHONE_RE = re.compile(r"(02|0[3-6][1-5])[ .-]?([2-9][0-9]{2,3})[ .-]?([0-9]{4})")
OFFICE_SUFFIX = re.compile(r"(관리사무소|관리사무실|관리실|관리소|생활지원센터)$")
BAD_POI = re.compile(r"공인중개|중개사|중개업|부동산중개|분양|모델하우스|임대문의|상가|주차|경비|팩스|fax|입주지원|상담|전기차|충전|어린이집|경로당|노인정|상점|점포|관리업체|오피스텔매매|공사업|관리대행|청소|학원|편의점|병원|점검|카페|식당|음식점|음식점업|주민센터", re.I)
OFFICE_REJECT_NAME = re.compile(r"부동산|고객센터|홈페이지|관리회사|임대사무소|매매|모집|지점|컨설팅|유통|전화번호|문의|홍보관")
PROOF_TTL_MS = 90 * 86400 * 1000
PRIORITY_CITIES = ("수원시", "오산시", "화성시")
CONTACT_REJECT_NAME = re.compile(r"부동산|공인중개|중개사|분양|임대문의|상가|경비실|경로당|어린이집|주차장|대표전화|팩스|fax|모델하우스|방재실|입주지원", re.I)
PHONE_PROVIDERS = {"KAPT": "공공데이터 K-apt", "KAKAO": "카카오 관리사무소", "NAVER": "네이버 지역 관리사무소"}

REGION_PHONE_PREFIXES = {
    "서울특별시": ["02"],
    "부산광역시": ["051"],
    "대구광역시": ["053"],
    "인천광역시": ["032"],
    "광주광역시": ["062"],
    "대전광역시": ["042"],
    "울산광역시": ["052"],
    "세종특별자치시": ["044"],
    "경기도": ["031"],
    "강원특별자치도": ["033"],
    "충청북도": ["043"],
    "충청남도": ["041"],
    "전북특별자치도": ["063"],
    "전라남도": ["061"],
    "경상북도": ["054"],
    "경상남도": ["055"],
    "제주특별자치도": ["064"],
}


# 검색 0건 방지를 우선하는 주거단지 강제수집 사전.
# 이름에 아래 브랜드/패턴이 걸리면 K-apt 원본에 없어도 카카오/네이버 장소 후보로 DB에 넣는다.
FORCE_HOUSING_BRANDS = [
    "래미안", "자이", "푸르지오", "힐스테이트", "롯데캐슬", "더샵", "아이파크",
    "e편한세상", "e-편한세상", "이편한세상", "포레나", "위브", "두산위브",
    "하늘채", "유보라", "스위첸", "데시앙", "리슈빌", "베르디움", "풍경채",
    "해링턴", "해링턴플레이스", "파밀리에", "스타힐스", "어울림", "수자인",
    "호반써밋", "호반베르디움", "우미린", "린", "센트레빌", "굿모닝힐", "코아루",
    "블루밍", "더플래티넘", "아테라", "에피트", "SK뷰", "SK VIEW", "디에이치",
    "아크로", "르엘", "트리마제", "시그니엘", "엘시티", "한신더휴", "더휴",
    "꿈에그린", "한화꿈에그린", "아너스빌", "파라곤", "엠코타운", "리첸시아",
    "센트레빌아스테리움", "브라운스톤", "라온프라이빗", "리더스뷰", "에일린의뜰",
    "이지더원", "EG더원", "더원", "노블랜드", "동원로얄듀크", "로얄듀크",
    "KCC스위첸", "한라비발디", "비발디", "서희스타힐스", "양우내안애", "내안애",
    "금강펜테리움", "펜테리움", "계룡리슈빌", "일동미라주", "협성휴포레",
    "휴포레", "대방노블랜드", "중흥S클래스", "S클래스", "제일풍경채",
    "대광로제비앙", "로제비앙", "서한이다음", "이다음", "반도유보라", "유쉘",
    "쌍용예가", "예가", "월드메르디앙", "메르디앙", "동일스위트", "삼정그린코아",
    "그린코아", "한양수자인", "현대홈타운", "홈타운", "현대아이파크", "한화포레나",
    "포스코더샵", "GS자이", "대우푸르지오", "삼성래미안", "현대힐스테이트",
    "주공", "LH", "휴먼시아", "뜨란채", "현대", "삼성", "대우", "쌍용", "동아",
    "신동아", "한신", "한양", "우성", "벽산", "극동", "삼익", "삼환", "동부",
    "대림", "금호", "코오롱", "태영", "성원", "청구", "우방", "진흥", "남광",
    "신성", "서광", "건영", "풍림", "동성", "임광", "일성", "동익", "라이프",
    "미주", "대주", "부영", "효성", "동원", "일신", "한일", "대성", "삼부", "선경",
    "럭키", "LG", "한라", "고려", "대원", "영무", "우남", "화성파크드림", "파크드림",
]

HOUSING_NAME_KEYWORDS = [
    "아파트", "오피스텔", "주상복합", "생활형숙박시설", "도시형생활주택", "공동주택",
    "연립", "연립주택", "빌라형", "빌라", "맨션", "타운", "빌리지", "마을", "단지",
    "레지던스", "리빙텔", "하우스", "하임", "홈", "캐슬", "팰리스", "파크", "센트럴",
    "시티", "스테이트", "클래식", "프라자", "타워", "스카이", "뷰", "리버", "레이크",
    "포레", "포레스트", "테라스", "가든", "카운티", "스위트", "스위츠", "펠리체",
    "프레스티지", "시그니처", "헤리티지", "더헤리티지", "엘포레", "에듀포레",
    "파크뷰", "리버뷰", "리버파크", "메트로", "에비뉴", "노블레스", "아너스",
    "센텀", "클래스", "그랑", "그랜드", "그린", "그린빌", "그린빌라", "빌라트",
]

HOUSING_SEARCH_TERMS = list(dict.fromkeys([
    "아파트", "아파트 관리사무소", "아파트 관리실", "입주자대표회의", "생활지원센터",
    "오피스텔", "오피스텔 관리사무소", "오피스텔 관리단", "주상복합", "주상복합 관리사무소",
    "생활형숙박시설", "도시형생활주택", "연립주택", "빌라형 아파트", "공동주택", "주택관리",
    "타운", "빌리지", "맨션", "하우스", "레지던스", "팰리스", "캐슬", "파크", "센트럴", "시티", "타워",
]))


REGION_MAP: Dict[str, List[str]] = {
    "서울특별시": [
        "강남구","강동구","강북구","강서구","관악구","광진구","구로구","금천구",
        "노원구","도봉구","동대문구","동작구","마포구","서대문구","서초구","성동구",
        "성북구","송파구","양천구","영등포구","용산구","은평구","종로구","중구","중랑구"
    ],
    "부산광역시": [
        "강서구","금정구","기장군","남구","동구","동래구","부산진구","북구","사상구",
        "사하구","서구","수영구","연제구","영도구","중구","해운대구"
    ],
    "대구광역시": ["군위군","남구","달서구","달성군","동구","북구","서구","수성구","중구"],
    "인천광역시": ["강화군","계양구","남동구","동구","미추홀구","부평구","서구","연수구","옹진군","중구"],
    "광주광역시": ["광산구","남구","동구","북구","서구"],
    "대전광역시": ["대덕구","동구","서구","유성구","중구"],
    "울산광역시": ["남구","동구","북구","울주군","중구"],
    "세종특별자치시": ["세종시"],
    "경기도": [
        "수원시","화성시","오산시",
        "가평군","고양시","과천시","광명시","광주시","구리시","군포시","김포시",
        "남양주시","동두천시","부천시","성남시","시흥시","안산시","안성시",
        "안양시","양주시","양평군","여주시","연천군","용인시","의왕시",
        "의정부시","이천시","파주시","평택시","포천시","하남시"
    ],
    "강원특별자치도": [
        "강릉시","고성군","동해시","삼척시","속초시","양구군","양양군","영월군",
        "원주시","인제군","정선군","철원군","춘천시","태백시","평창군","홍천군",
        "화천군","횡성군"
    ],
    "충청북도": ["괴산군","단양군","보은군","영동군","옥천군","음성군","제천시","증평군","진천군","청주시","충주시"],
    "충청남도": [
        "계룡시","공주시","금산군","논산시","당진시","보령시","부여군","서산시",
        "서천군","아산시","예산군","천안시","청양군","태안군","홍성군"
    ],
    "전북특별자치도": [
        "고창군","군산시","김제시","남원시","무주군","부안군","순창군","완주군",
        "익산시","임실군","장수군","전주시","정읍시","진안군"
    ],
    "전라남도": [
        "강진군","고흥군","곡성군","광양시","구례군","나주시","담양군","목포시",
        "무안군","보성군","순천시","신안군","여수시","영광군","영암군","완도군",
        "장성군","장흥군","진도군","함평군","해남군","화순군"
    ],
    "경상북도": [
        "경산시","경주시","고령군","구미시","김천시","문경시","봉화군","상주시",
        "성주군","안동시","영덕군","영양군","영주시","영천시","예천군","울릉군",
        "울진군","의성군","청도군","청송군","칠곡군","포항시"
    ],
    "경상남도": [
        "거제시","거창군","고성군","김해시","남해군","밀양시","사천시","산청군",
        "양산시","의령군","진주시","창녕군","창원시","통영시","하동군","함안군",
        "함양군","합천군"
    ],
    "제주특별자치도": ["서귀포시","제주시"],
}


REGION_GROUPS: Dict[int, List[str]] = {
    0: ["경기도", "서울특별시", "인천광역시"],
    1: ["부산광역시", "울산광역시", "경상남도"],
    2: ["대구광역시", "경상북도"],
    3: ["광주광역시", "전라남도", "전북특별자치도"],
    4: ["대전광역시", "세종특별자치시", "충청남도", "충청북도"],
    5: ["강원특별자치도", "제주특별자치도"],
    6: ["MISSING_RETRY"],
}


@dataclass
class ComplexItem:
    kaptCode: str = ""
    name: str = ""
    aliases: List[dict] = field(default_factory=list)
    type: str = "아파트"
    city: str = ""
    sido: str = ""
    district: str = ""
    dong: str = ""
    address: str = ""
    roadAddress: str = ""
    jibunAddress: str = ""
    phone: str = ""
    phones: List[str] = field(default_factory=list)
    phoneCandidates: List[dict] = field(default_factory=list)
    households: str = ""
    source: str = ""
    verifiedAt: str = ""
    detailUpdatedAt: int = 0
    listUpdatedAt: int = 0
    phoneStatus: str = "UNKNOWN"
    reportCount: int = 0
    confidenceScore: int = 0
    lastReportedAt: int = 0
    addressQuality: str = ""
    sharedKey: str = ""
    phoneProof: dict = field(default_factory=dict)
    phoneConflict: bool = False


def load_config() -> dict:
    env_config = {
        "kakao_rest_key": os.getenv("KAKAO_REST_API_KEY", "").strip(),
        "naver_client_id": os.getenv("NAVER_CLIENT_ID", "").strip(),
        "naver_client_secret": os.getenv("NAVER_CLIENT_SECRET", "").strip(),
        "kapt_service_key": os.getenv("PUBLIC_DATA_SERVICE_KEY", "").strip(),
    }

    if all(env_config.values()):
        return env_config

    if not CONFIG_PATH.exists():
        raise SystemExit(
            "config.json이 없고 환경변수도 없습니다. "
            "로컬에서는 config.json을 만들고, GitHub Actions에서는 Secrets를 등록하세요."
        )

    with CONFIG_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


def clean_html(text: str) -> str:
    return (
        (text or "")
        .replace("<b>", "")
        .replace("</b>", "")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
        .strip()
    )


def valid_kapt_code(value) -> bool:
    # Match Android RegionSyncResolver.validCode before issuing details or publishing.
    return isinstance(value, str) and value != "A00000000" and bool(re.fullmatch("A[0-9]{8}", value))


def normalize_phone(value: str) -> str:
    if not isinstance(value, str):
        return ""
    match = PHONE_RE.fullmatch(value.strip())
    if not match:
        return ""
    area, local, sub = match.groups()
    if not any(area in regions for regions in REGION_PHONE_PREFIXES.values()):
        return ""
    if len(set(local + sub)) == 1 or not (local + sub)[1:].strip("0"):
        return ""
    return f"{area}-{local}-{sub}"


def atomic_json(path: Path, root: dict):
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as f:
        json.dump(root, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


def region_slug(sido: str, sigungu: str) -> str:
    roman_sido = {
        "서울특별시": "seoul", "부산광역시": "busan", "대구광역시": "daegu",
        "인천광역시": "incheon", "광주광역시": "gwangju", "대전광역시": "daejeon",
        "울산광역시": "ulsan", "세종특별자치시": "sejong", "경기도": "gyeonggi",
        "강원특별자치도": "gangwon", "충청북도": "chungbuk", "충청남도": "chungnam",
        "전북특별자치도": "jeonbuk", "전라남도": "jeonnam", "경상북도": "gyeongbuk",
        "경상남도": "gyeongnam", "제주특별자치도": "jeju",
    }.get(sido, sido)
    return f"{roman_sido}_{sigungu}".replace(" ", "_").replace("/", "_")


def parse_region_arg(arg: str) -> Tuple[str, str]:
    if "|" not in arg:
        raise SystemExit('지역 형식은 "경기도|성남시" 처럼 입력하세요.')
    sido, sigungu = arg.split("|", 1)
    return sido.strip(), sigungu.strip()


def env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)).strip())
    except Exception:
        return int(default)


def env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "y", "on")


class QuotaStop(Exception):
    pass


class ApiCallLimiter:
    def __init__(
        self,
        max_kakao: int = 99500,
        max_naver: int = 24000,
        max_kapt: int = 999999999
    ):
        self.max_kakao = max_kakao
        self.max_naver = max_naver
        self.max_kapt = max_kapt
        self.kakao_used = 0
        self.naver_used = 0
        self.kapt_used = 0

    def check_kakao(self):
        self.kakao_used += 1
        if self.kakao_used > self.max_kakao:
            raise QuotaStop(f"카카오 호출 보호 상한 도달: {self.kakao_used}/{self.max_kakao}")

    def check_naver(self):
        self.naver_used += 1
        if self.naver_used > self.max_naver:
            raise QuotaStop(f"네이버 호출 보호 상한 도달: {self.naver_used}/{self.max_naver}")

    def check_kapt(self):
        self.kapt_used += 1
        if self.kapt_used > self.max_kapt:
            raise QuotaStop(f"K-apt 호출 보호 상한 도달: {self.kapt_used}/{self.max_kapt}")

    def snapshot(self) -> dict:
        return {
            "kakaoUsed": self.kakao_used,
            "kakaoMax": self.max_kakao,
            "naverUsed": self.naver_used,
            "naverMax": self.max_naver,
            "kaptUsed": self.kapt_used,
            "kaptMax": self.max_kapt,
        }


class AptFinderGenerator:
    def __init__(self, config: dict, limiter: Optional[ApiCallLimiter] = None, max_runtime_minutes: int = 330, use_naver_during_generation: bool = False, debug_discovery: bool = False, debug_watch: str = ""):
        self.config = config
        self.session = requests.Session()
        self.kakao_headers = {"Authorization": f"KakaoAK {config['kakao_rest_key']}"}
        self.naver_headers = {
            "X-Naver-Client-Id": config["naver_client_id"],
            "X-Naver-Client-Secret": config["naver_client_secret"],
        }
        self.kapt_key = config["kapt_service_key"]
        self.limiter = limiter or ApiCallLimiter()
        self.address_cache: Dict[str, dict] = {}
        self.region_center_cache: Dict[str, dict] = {}
        self.started_at = time.monotonic()
        self.max_runtime_seconds = max(1, int(max_runtime_minutes)) * 60
        self.use_naver_during_generation = use_naver_during_generation
        self.max_naver_queue_items = 999999999
        self.debug_discovery = bool(debug_discovery)
        self.poi_cache = {}
        self._kapt_national = None
        # 전국 안정 수집 정책
        # fast/balanced: 전국 1회전 빠른 완주 우선
        # deep: 특정 지역 정밀 재수집용
        self.scan_profile = os.getenv("APTFINDER_SCAN_PROFILE", "balanced").strip().lower()
        self.max_extra_keywords = env_int(
            "APTFINDER_MAX_EXTRA_KEYWORDS",
            999999 if self.scan_profile == "deep" else 120
        )
        self.max_extra_candidates = env_int(
            "APTFINDER_MAX_EXTRA_CANDIDATES",
            999999 if self.scan_profile == "deep" else 900
        )
        self.max_kakao_place_pages = env_int(
            "APTFINDER_KAKAO_PLACE_PAGES",
            2 if self.scan_profile == "deep" else 1
        )
        self.enrich_strong_phone = env_bool(
            "APTFINDER_ENRICH_STRONG_PHONE",
            self.scan_profile == "deep"
        )
        self.phone_enrich_sleep = 0.04 if self.scan_profile != "deep" else 0.10
        self.place_search_sleep = 0.06 if self.scan_profile != "deep" else 0.15
        self.address_search_sleep = 0.02 if self.scan_profile != "deep" else 0.06

        default_watch_terms = ["래미안", "화서", "클래식", "330-10", "수성로232"]
        extra_watch_terms = [x.strip() for x in (debug_watch or "").split(",") if x.strip()]
        self.debug_watch_terms = list(dict.fromkeys(default_watch_terms + extra_watch_terms))

    def discovery_debug_path(self, sido: str, sigungu: str) -> Path:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        return DATA_DIR / f"_debug_discovery_{region_slug(sido, sigungu)}.jsonl"

    def should_debug_keyword(self, keyword: str) -> bool:
        if self.debug_discovery:
            return True
        text = keyword or ""
        return any(term and term in text for term in self.debug_watch_terms)

    def should_debug_candidate(self, keyword: str, name: str, road: str, jibun: str) -> bool:
        if self.debug_discovery:
            return True
        text = " ".join([keyword or "", name or "", road or "", jibun or ""])
        return any(term and term in text for term in self.debug_watch_terms)

    def log_discovery_event(
        self,
        sido: str,
        sigungu: str,
        provider: str,
        keyword: str,
        page: int,
        status: str,
        name: str = "",
        category: str = "",
        road: str = "",
        jibun: str = "",
        phone: str = "",
        reason: str = "",
        score: int = 0,
        params: Optional[dict] = None,
    ):
        if not self.should_debug_candidate(keyword, name, road, jibun):
            return

        row = {
            "time": now_text(),
            "region": f"{sido}|{sigungu}",
            "provider": provider,
            "keyword": keyword,
            "page": page,
            "status": status,
            "reason": reason,
            "score": int(score or 0),
            "name": name,
            "category": category,
            "roadAddress": road,
            "jibunAddress": jibun,
            "hasPhone": bool(phone),
        }

        if params:
            safe_params = dict(params)
            if "query" in safe_params:
                safe_params["query"] = str(safe_params.get("query") or "")[:120]
            row["params"] = safe_params

        path = self.discovery_debug_path(sido, sigungu)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")

    def print_debug_hint(self, sido: str, sigungu: str):
        if self.debug_discovery:
            print(f"  진단 로그 저장: {self.discovery_debug_path(sido, sigungu)}")

    def check_runtime_budget(self):
        elapsed = time.monotonic() - self.started_at
        if elapsed >= self.max_runtime_seconds:
            raise QuotaStop(
                f"GitHub Actions 안전정지: {int(elapsed / 60)}분 경과 / "
                f"제한 {int(self.max_runtime_seconds / 60)}분"
            )

    def looks_like_api_quota_limit(self, status_code: int, body: str) -> bool:
        text = (body or "").lower()
        if status_code == 429:
            return True
        if 200 <= status_code < 300:
            return False

        quota_words = [
            "quota", "too many requests", "rate limit", "rate_limit", "ratelimit",
            "exceed", "exceeded", "daily limit", "per day", "qps",
            "throttle", "throttled", "쿼터", "한도", "제한 초과",
            "사용량 초과", "일일 호출", "호출 초과", "트래픽 초과",
        ]

        if status_code in (401, 403, 429, 503):
            return any(w in text for w in quota_words)
        return any(w in text for w in quota_words)

    def api_get(self, url: str, provider: str = "API", **kwargs):
        self.check_runtime_budget()
        response = self.session.get(url, **kwargs)

        try:
            body_preview = response.text[:1000]
        except Exception:
            body_preview = ""

        if self.looks_like_api_quota_limit(response.status_code, body_preview):
            raise QuotaStop(
                f"{provider} 실제 API 사용 제한 감지: HTTP {response.status_code}"
            )

        return response

    def kakao_get(self, url: str, **kwargs):
        self.limiter.check_kakao()
        return self.api_get(url, provider="카카오", **kwargs)

    def region_search_radius(self, sigungu: str) -> int:
        """
        카카오 Local keyword API의 radius 최대값은 20000m다.
        20000을 넘기면 400 Bad Request가 발생해서 후보 수집이 통째로 실패한다.
        """
        if sigungu.endswith("구"):
            return 9000
        return 20000

    def clamp_kakao_radius(self, radius: int) -> int:
        try:
            value = int(radius)
        except Exception:
            value = 20000
        return max(1000, min(20000, value))

    def is_address_like_keyword(self, keyword: str) -> bool:
        """
        도로명/지번 전체 주소는 keyword API가 아니라 address API 대상이다.
        keyword API에 긴 주소를 넣으면 400이 자주 발생하므로 장소 후보검색에서는 스킵한다.
        """
        q = re.sub(r"\s+", " ", keyword or "").strip()
        if not q:
            return False

        if re.search(r"(로|길)\s*\d+(?:-\d+)?", q):
            return True
        if re.search(r"(동|읍|면)\s*(산\s*)?\d+(?:-\d+)?", q):
            return True
        return False

    def kakao_keyword_param_variants(self, keyword: str, sido: str, sigungu: str, page: int = 1, size: int = 15) -> List[dict]:
        """
        기본은 현재 시군구 중심좌표 1개로 검색한다.
        단, 래미안처럼 브랜드 단독검색/감시어/수동시드는 구·동 보조 중심도 함께 훑는다.
        """
        centers = self.get_region_search_centers(sido, sigungu, keyword)
        if not centers:
            return [self.kakao_keyword_params(keyword, sido, sigungu, page=page, size=size, use_region_center=False)]

        variants = []
        seen = set()
        for center in centers:
            params = {"query": keyword, "page": page, "size": size}
            if center.get("x") and center.get("y"):
                params.update({
                    "x": center["x"],
                    "y": center["y"],
                    "radius": self.clamp_kakao_radius(center.get("radius") or self.region_search_radius(sigungu)),
                })
            key = (params.get("query"), params.get("page"), params.get("x"), params.get("y"), params.get("radius"))
            if key in seen:
                continue
            seen.add(key)
            variants.append(params)
        return variants

    def keyword_needs_multi_center(self, keyword: str) -> bool:
        text = keyword or ""
        if any(term and term in text for term in self.debug_watch_terms):
            return True

        key = self.normalize_housing_name(text)
        for brand in FORCE_HOUSING_BRANDS:
            b = self.normalize_housing_name(brand)
            if b and b in key and self.allow_brand_single_search(brand):
                return True

        return False

    def special_search_center_queries(self, sido: str, sigungu: str) -> List[Tuple[str, int]]:
        """
        누락이 잦은 대도시는 시청 1점만으로 부족하므로 구청/핵심 동·역을 보조 중심으로 사용한다.
        전국 전체에 과도한 호출이 늘지 않도록 우선 검증된 지역부터 확장한다.
        """
        mapping = {
            ("경기도", "수원시"): [
                ("경기도 수원시청", 20000),
                ("경기도 수원시 장안구청", 12000),
                ("경기도 수원시 권선구청", 12000),
                ("경기도 수원시 팔달구청", 12000),
                ("경기도 수원시 영통구청", 12000),
                ("경기도 수원시 화서역", 7000),
                ("경기도 수원시 팔달구 화서동", 7000),
            ],
            ("경기도", "성남시"): [
                ("경기도 성남시청", 20000),
                ("경기도 성남시 수정구청", 12000),
                ("경기도 성남시 중원구청", 12000),
                ("경기도 성남시 분당구청", 12000),
                ("경기도 성남시 판교역", 9000),
            ],
            ("경기도", "용인시"): [
                ("경기도 용인시청", 20000),
                ("경기도 용인시 수지구청", 14000),
                ("경기도 용인시 기흥구청", 14000),
                ("경기도 용인시 처인구청", 16000),
            ],
            ("경기도", "고양시"): [
                ("경기도 고양시청", 20000),
                ("경기도 고양시 덕양구청", 14000),
                ("경기도 고양시 일산동구청", 14000),
                ("경기도 고양시 일산서구청", 14000),
            ],
            ("경기도", "안산시"): [
                ("경기도 안산시청", 18000),
                ("경기도 안산시 상록구청", 12000),
                ("경기도 안산시 단원구청", 12000),
            ],
            ("경기도", "안양시"): [
                ("경기도 안양시청", 14000),
                ("경기도 안양시 만안구청", 10000),
                ("경기도 안양시 동안구청", 10000),
            ],
            ("경기도", "부천시"): [
                ("경기도 부천시청", 14000),
                ("경기도 부천시 소사구청", 10000),
                ("경기도 부천시 원미구청", 10000),
                ("경기도 부천시 오정구청", 10000),
            ],
        }
        return mapping.get((sido, sigungu), [])

    def get_region_search_centers(self, sido: str, sigungu: str, keyword: str = "") -> List[dict]:
        centers = []

        base = self.get_region_center(sido, sigungu)
        if base:
            centers.append(base)

        if not self.keyword_needs_multi_center(keyword):
            return centers

        for query, radius in self.special_search_center_queries(sido, sigungu):
            center = self.get_named_center(sido, sigungu, query, radius)
            if center:
                centers.append(center)

        seen = set()
        dedup = []
        for c in centers:
            key = (c.get("x"), c.get("y"), c.get("radius"))
            if key in seen:
                continue
            seen.add(key)
            dedup.append(c)
        return dedup

    def get_named_center(self, sido: str, sigungu: str, query: str, radius: int) -> dict:
        cache_key = f"center|{sido}|{sigungu}|{query}"
        if cache_key in self.region_center_cache:
            return self.region_center_cache[cache_key]

        try:
            r = self.kakao_get(
                KAKAO_KEYWORD_URL,
                headers=self.kakao_headers,
                params={"query": query, "page": 1, "size": 5},
                timeout=20,
            )
            r.raise_for_status()

            for p in r.json().get("documents", []):
                x = (p.get("x") or "").strip()
                y = (p.get("y") or "").strip()
                road = (p.get("road_address_name") or "").strip()
                jibun = (p.get("address_name") or "").strip()
                name = (p.get("place_name") or "").strip()
                address = self.build_dual_address(road, jibun, road or jibun)

                if not x or not y:
                    continue
                if self.is_target_address(address, sido, sigungu) or sigungu.replace("시", "").replace("군", "").replace("구", "") in name:
                    center = {
                        "x": x,
                        "y": y,
                        "radius": self.clamp_kakao_radius(radius),
                        "query": query,
                    }
                    self.region_center_cache[cache_key] = center
                    return center

        except QuotaStop:
            raise
        except Exception as e:
            if self.debug_discovery or self.should_debug_keyword(query):
                print(f"  보조중심 좌표 검색 실패: {query} / {e}")

        self.region_center_cache[cache_key] = {}
        return {}

    def get_region_center(self, sido: str, sigungu: str) -> dict:
        """
        현재 생성 중인 시군구의 청사 좌표를 찾아 keyword API의 x/y/radius 기준점으로 사용한다.
        radius는 카카오 허용 최대값인 20000m 이하로 고정한다.
        """
        cache_key = f"{sido}|{sigungu}"
        if cache_key in self.region_center_cache:
            return self.region_center_cache[cache_key]

        if sido == "세종특별자치시":
            queries = ["세종특별자치시청", "세종시청"]
        elif sigungu.endswith("구"):
            queries = [f"{sido} {sigungu}청", f"{sigungu}청"]
        elif sigungu.endswith("군"):
            queries = [f"{sido} {sigungu}청", f"{sigungu}청"]
        else:
            queries = [f"{sido} {sigungu}청", f"{sigungu}청", f"{sido} {sigungu} 시청"]

        for q in list(dict.fromkeys(queries)):
            try:
                r = self.kakao_get(
                    KAKAO_KEYWORD_URL,
                    headers=self.kakao_headers,
                    params={"query": q, "page": 1, "size": 5},
                    timeout=20,
                )
                r.raise_for_status()

                for p in r.json().get("documents", []):
                    x = (p.get("x") or "").strip()
                    y = (p.get("y") or "").strip()
                    road = (p.get("road_address_name") or "").strip()
                    jibun = (p.get("address_name") or "").strip()
                    place_name = (p.get("place_name") or "").strip()
                    address = self.build_dual_address(road, jibun, road or jibun)

                    if x and y and (self.is_target_address(address, sido, sigungu) or sigungu.replace("시", "").replace("군", "").replace("구", "") in place_name):
                        center = {
                            "x": x,
                            "y": y,
                            "radius": self.clamp_kakao_radius(self.region_search_radius(sigungu)),
                            "query": q,
                        }
                        self.region_center_cache[cache_key] = center
                        print(f"  지역중심 좌표 적용: {sido} {sigungu} x={x} y={y} radius={center['radius']}")
                        return center

            except QuotaStop:
                raise
            except Exception as e:
                print(f"  지역중심 좌표 검색 실패: {q} / {e}")

        self.region_center_cache[cache_key] = {}
        print(f"  지역중심 좌표 없음: {sido} {sigungu} → 주소필터만 사용")
        return {}

    def kakao_keyword_params(self, keyword: str, sido: str, sigungu: str, page: int = 1, size: int = 15, use_region_center: bool = True) -> dict:
        params = {"query": keyword, "page": page, "size": size}
        if use_region_center:
            center = self.get_region_center(sido, sigungu)
            if center.get("x") and center.get("y"):
                params.update({
                    "x": center["x"],
                    "y": center["y"],
                    "radius": self.clamp_kakao_radius(center.get("radius") or self.region_search_radius(sigungu)),
                })
        return params

    def naver_get(self, url: str, **kwargs):
        self.limiter.check_naver()
        return self.api_get(url, provider="네이버", **kwargs)

    def kapt_get(self, url: str, **kwargs):
        self.limiter.check_kapt()
        return self.api_get(url, provider="K-apt", **kwargs)

    def region_output_path(self, sido: str, sigungu: str) -> Path:
        slug = region_slug(sido, sigungu)
        return DATA_DIR / f"{slug}.json"

    def region_file_count(self, path: Path) -> int:
        if not path.exists():
            return -1

        try:
            with path.open("r", encoding="utf-8") as f:
                root = json.load(f)

            items = root.get("items")
            if isinstance(items, list):
                return len(items)

            return int(root.get("count") or 0)

        except Exception:
            return -1

    def normalize_sido_name(self, value: str) -> str:
        value = (value or "").strip()
        mapping = {
            "서울": "서울특별시",
            "부산": "부산광역시",
            "대구": "대구광역시",
            "인천": "인천광역시",
            "광주": "광주광역시",
            "대전": "대전광역시",
            "울산": "울산광역시",
            "세종": "세종특별자치시",
            "경기": "경기도",
            "강원도": "강원특별자치도",
            "전라북도": "전북특별자치도",
            "제주도": "제주특별자치도",
            "세종시": "세종특별자치시",
            "강원": "강원특별자치도",
            "충북": "충청북도",
            "충남": "충청남도",
            "전북": "전북특별자치도",
            "전남": "전라남도",
            "경북": "경상북도",
            "경남": "경상남도",
            "제주": "제주특별자치도",
        }
        return mapping.get(value, value)

    def normalize_for_key(self, value: str) -> str:
        value = (value or "").lower().strip()
        value = clean_html(value)
        value = value.replace("㈜", "")
        value = value.replace("（", "(").replace("）", ")")
        value = value.replace("－", "-").replace("–", "-").replace("—", "-")

        # 표시 목록 정렬에만 사용한다. 단지 식별과 병합은 주소 필드별로 검증한다.
        value = re.sub(r"([가-힣0-9]+(?:동|읍|면))\s+산\s*(\d+)", r"\1산\2", value)
        value = re.sub(r"([가-힣0-9]+(?:동|읍|면))\s+(\d+)", r"\1\2", value)
        value = re.sub(r"(\d+)\s*-\s*(\d+)", r"\1-\2", value)

        remove_tokens = [
            "대한민국", "도로명주소", "도로명", "지번주소", "지번", "번지",
            "아파트", "apt", "오피스텔", "주상복합", "생활형숙박시설",
            "관리사무소", "관리사무실", "관리실", "관리단", "입주자대표회의",
            "주택관리", "공동주택", "단지", "상가", "상가동",
            "더", "the",
        ]

        for token in remove_tokens:
            value = value.replace(token, "")

        value = re.sub(r"\s+", "", value)
        value = re.sub(r"[\-_.·,()\[\]/]", "", value)
        return value

    @staticmethod
    def _name_parts(name: str):
        # Keep numerals, punctuation and qualifiers such as 더, 1차, 2단지.
        value = re.sub(r"\s+", "", (name or "").strip(), flags=re.ASCII).lower()
        value = OFFICE_SUFFIX.sub("", value)
        match = re.search(r"(아파트|오피스텔|주상복합)$", value)
        return (value[:match.start()], match[0]) if match else (value, "")

    def _names_match(self, a: str, b: str) -> bool:
        if CONTACT_REJECT_NAME.search(re.sub(r"\s+", "", a + "/" + b)):
            return False
        for label in (a,b):
            if re.search(r"[\x00-\x1f<>;|]", label):
                return False
            cleaned = OFFICE_SUFFIX.sub("", re.sub(r"\s+", "", label))
            if OFFICE_SUFFIX.search(cleaned):
                return False
        left, lt = self._name_parts(a)
        if not re.search(r"[가-힣a-z]",left) or re.fullmatch(r"(?:[0-9]+(?:동|호|단지|차))+",left):
            return False
        right, rt = self._name_parts(b)
        return bool(left and left == right and (not lt or not rt or lt == rt))

    def _clean_kapt_address(self, raw: str, name: str) -> str:
        m = re.fullmatch(r"(.+(?:로|길|동|리|가|읍|면)\s+(?:산\s*)?\d+(?:-\d+)?(?:번지)?)\s+(.+)", raw)
        return m[1] if m and self._names_match(m[2], name) else raw

    def _complete_partial_lot(self, road: str, lot: str, name: str, sido: str, city: str) -> str:
        # A bare neighbourhood or an official "73- <building>" is not a lot
        # number. Require an independent, unique structured address result.
        # Never truncate "73-4", choose a sub-lot, or ignore a conflicting name.
        road_key = self._address_key(road, sido, city, "road")
        if not road_key or not self.is_target_address(lot, sido, city):
            return ""
        matched = re.fullmatch(
            r"([^()\n,;]+(?:동|리|가|읍|면))(?: +([1-9][0-9]{0,4})-(?: +([^()\n,;]+))?)?", lot.strip())
        if not matched or (matched[3] and not self._names_match(matched[3], name)):
            return ""
        expected = self._address_key(matched[1] + " " + (matched[2] or "1"), sido, city, "jibun")
        if not expected:
            return ""
        resolved = self.kakao_address_search(road)
        lot_value = resolved.get("jibunAddress", "")
        if road_key != self._address_key(resolved.get("roadAddress", ""), sido, city, "road"):
            return ""
        result = self._address_key(lot_value, sido, city, "jibun")
        if not result or result.rsplit("|",1)[0] != expected.rsplit("|",1)[0]:
            return ""
        if matched[2] and expected != result:
            return ""
        return lot_value

    def _address_key(self, address: str, sido: str, city: str, kind: str) -> str:
        # Validate the full local government prefix and parse only one building/lot.
        # Do not conflate 47, 47-2, 47-20 and 472, or 산 12 and 12.
        if (not self.is_target_address(address, sido, city) or len(address) > 170
                or re.search(r"[\r\n]|[^\S \t]", address)):
            return ""
        # A redundant "세종시" token must not be silently equated with an omitted city.
        if sido == "세종특별자치시" and address.strip().removeprefix("대한민국 ").split()[1] == "세종시":
            return ""
        words = address.strip().removeprefix("대한민국 ").split()
        words.pop(0)
        if sido != "세종특별자치시" or words[0] == "세종시":
            words.pop(0)
        rest = " ".join(words)
        district = r"(?:(?:[가-힣0-9]+구) )?(?:(?:[가-힣0-9]+[읍면]) )?"
        street = r"[가-힣A-Za-z0-9.·]+(?:로|길)"
        lot = r"[가-힣0-9.·]+(?:동|리|가|읍|면)"
        core = street if kind == "road" else lot
        number = (r"(?:산 ?)?" if kind == "jibun" else "") + r"[1-9][0-9]{0,4}(?: *- *[1-9][0-9]{0,4})?"
        match = re.fullmatch(
            rf"({district}{core}) +({number})(?:번지)?(?: *\([^()\n]+\))?", rest
        )
        if not match or re.fullmatch(r"[0-9]+동", match[1].split()[-1]):
            return ""
        tail = rest[match.end(2):]
        # A parenthesis can hide a second lot, including a bare number or comma-separated lot.
        # Strip only unambiguous phase labels before checking for an embedded address.
        if "(" in tail:
            label = re.sub(r"(?<![\d-])\d{1,2}\s*(?:단지|차)(?!\d)", "", tail)
            if re.search(r"\d", label):
                return ""
        if re.search(r"(?:길|로|동|가|읍|면|리)\s*(?:산\s*)?\d|^[, ]*[-0-9]|(?:외\s*\d+)|\d+\s*필지", tail):
            return ""
        return f"{sido}|{city}|{kind}|{match[1]}|{match[2].replace(' ', '')}"

    def _address_pair(self, row, road: str, jibun: str):
        keys = []
        # Compare districts and annotations across *both* candidate and original.
        # A shared road alone cannot cancel a different explicit dong or gu.
        districts, locations = set(), set()
        for value in (row.roadAddress, row.jibunAddress, road, jibun):
            if not value:
                continue
            basis = value.partition("(")[0].strip().removeprefix("대한민국 ")
            pieces = basis.split()
            if len(pieces) >= 5 and pieces[2].endswith("구"):
                districts.add(pieces[2])
            lot = re.search(r"(?:^| )([가-힣0-9.·]+(?:동|리|가|읍|면)) +(?:산 *)?[0-9]+(?: *- *[0-9]+)?(?:번지)?$", basis)
            if lot:
                locations.add(lot[1])
            extra = re.search(r"\(([^(),]+)(?:,|\))", value)
            if extra:
                locations.add(extra[1].strip())
        if len(districts) > 1 or len(locations) > 1:
            return ()
        for kind, raw in (("road", road), ("jibun", jibun)):
            if raw and "(" in raw:
                desc = re.search(r"\(([^()]+)\)\s*$", raw)
                if not desc:
                    return ()
                fields = [s.strip() for s in desc[1].split(",")]
                if len(fields) > 2 or not re.fullmatch(r"[가-힣]{1,15}(?:동|리|읍|면|가)", fields[0]):
                    return ()
                if len(fields) == 2 and not self._names_match(fields[1], row.name):
                    return ()
            key = self._address_key(raw, row.sido, row.city, kind) if raw else ""
            if raw and not key:
                return ()
            keys.append(key)
        # Road and lot must have the same administrative chain, including
        # townships even when one of the records names only a road.
        regions = {tuple(key.split("|")[3].split(" ")[:-1]) for key in keys if key}
        if len(regions) > 1:
            return ()
        return tuple(keys) if any(keys) else ()

    def _row_pair(self, row):
        keys = self._address_pair(row, row.roadAddress, row.jibunAddress)
        if not keys:
            return ()
        for line in (row.address or "").splitlines():
            line = line.strip()
            if line and line not in (row.roadAddress, row.jibunAddress):
                return ()
        return keys

    @staticmethod
    def _pairs_match(left, right):
        if not left or not right:
            return False
        shared = [(x, y) for x, y in zip(left, right) if x and y]
        return bool(shared and all(x == y for x, y in shared))

    def make_shared_key(self, item: ComplexItem) -> str:
        parts = [item.sido, item.city, item.kaptCode, item.name, item.type,
                 item.roadAddress, item.jibunAddress, item.address]
        return "v16:" + json.dumps(parts, ensure_ascii=False, separators=(",", ":"))

    def make_merge_key(self, item: ComplexItem) -> str:
        # Preliminary de-duplication may not discard evidence of a conflict.
        return self.make_shared_key(item) + "|" + (item.phone or "") + "|" + str(item.phoneConflict)

    def build_dual_address(self, road: str, jibun: str, fallback: str = "") -> str:
        road = (road or "").strip()
        jibun = (jibun or "").strip()
        fallback = (fallback or "").strip()

        if road and jibun and road != jibun:
            return f"{road}\n{jibun}"
        if road:
            return road
        if jibun:
            return jibun
        return fallback

    def _proof_valid(self, item: ComplexItem, proof: dict) -> bool:
        if not isinstance(proof, dict) or type(proof.get("version")) is not int or proof["version"] != 1 or item.phoneConflict:
            return False
        fields = ("kind", "number", "code", "name", "roadAddress", "jibunAddress")
        if not all(isinstance(proof.get(k), str) for k in fields):
            return False
        kind = proof["kind"]
        if kind not in PHONE_PROVIDERS:
            return False
        stamp = proof.get("observedAt")
        if type(stamp) is not int or not 0 <= int(time.time() * 1000) - stamp <= PROOF_TTL_MS:
            return False
        phone = normalize_phone(proof["number"])
        if not phone or phone != proof["number"] or phone.split("-")[0] not in REGION_PHONE_PREFIXES.get(item.sido, []):
            return False
        # Negative evidence only. A10026806, msriverviewxi.com. This never supplies a phone.
        if phone == "031-792-9620" and (item.city != "하남시" or
                not self._names_match(item.name, "미사강변리버뷰자이") or
                (item.kaptCode and item.kaptCode != "A10026806") or
                (kind == "KAPT" and proof["code"] != "A10026806")):
            return False
        if any(c in proof["name"] for c in ("\n", "\r", "|", ";", "<", ">")):
            return False
        if len(self._name_parts(item.name)[0]) < 2 or not self._names_match(item.name, proof["name"]):
            return False
        for label in (item.name, proof["name"]):
            _, explicit_type = self._name_parts(label)
            if explicit_type and item.type in ("아파트", "오피스텔", "주상복합") and explicit_type != item.type:
                return False
        if kind == "KAPT":
            if not valid_kapt_code(item.kaptCode) or proof["code"] != item.kaptCode or item.type == "오피스텔":
                return False
        else:
            name = re.sub(r"\s+", "", proof["name"])
            if not isinstance(proof.get("category", ""), str):
                return False
            category = re.sub(r"\s+", "", proof.get("category", ""))
            if re.search(r"중개|임대업|부동산업|운영업|방재실|대행|콜센터|학교|은행|택배", category):
                return False
            if any(t in category and t != item.type for t in ("아파트","오피스텔","주상복합")):
                return False
            if not OFFICE_SUFFIX.search(name) or len(self._name_parts(name)[0]) < 2:
                return False
            if BAD_POI.search(name + " " + category) or OFFICE_REJECT_NAME.search(name) or self.is_trash_place(name):
                return False
            if category and not re.search(r"아파트|오피스텔|주상복합|주거시설|주택관리|관리사무|관리소|공동주택|건물관리", category):
                return False
        return self._pairs_match(self._row_pair(item), self._address_pair(item, proof["roadAddress"], proof["jibunAddress"]))

    def _accept_proof(self, item, proof):
        if not self._proof_valid(item, proof):
            return False
        existing = item.phoneProof
        if self._proof_valid(item, existing):
            # A road-only target may have two proof records with the same
            # number but explicitly different lot numbers (or vice versa).
            previous = self._address_pair(item, existing["roadAddress"], existing["jibunAddress"])
            incoming = self._address_pair(item, proof["roadAddress"], proof["jibunAddress"])
            disagreement = any(a and b and a != b for a, b in zip(previous, incoming))
            if existing["number"] != proof["number"] or disagreement:
                item.phoneConflict = True
                self.finalize_phone_fields(item)
                return False
            if existing["kind"] == "KAPT" and proof["kind"] != "KAPT":
                return True
        item.phoneProof = dict(proof)
        self.finalize_phone_fields(item)
        return True

    def finalize_phone_fields(self, item: ComplexItem) -> ComplexItem:
        # Rebuild every legacy representation from one proof. Labels, prior scores,
        # shared reports and numbers found near a search term are never proof.
        item.phone, item.phones, item.phoneCandidates = "", [], []
        item.phoneStatus = "UNKNOWN"
        item.confidenceScore = 0
        item.verifiedAt = ""
        if not self._proof_valid(item, item.phoneProof):
            item.phoneProof = {}
            return item
        proof = item.phoneProof
        label = PHONE_PROVIDERS[proof["kind"]]
        item.phone = proof["number"]
        item.phones = [item.phone]
        item.phoneCandidates = [{"number": item.phone, "source": label, "sourceCounts": {label: 1},
                                 "hitCount": 1, "score": 0}]
        item.verifiedAt = label
        item.phoneStatus = "CONFIRMED"
        return item

    def kakao_address_search(self, query: str) -> dict:
        query = (query or "").strip()
        if not query:
            return {}

        cache_key = query
        if cache_key in self.address_cache:
            return self.address_cache[cache_key]

        try:
            r = self.kakao_get(
                KAKAO_ADDRESS_URL,
                headers=self.kakao_headers,
                params={"query": query},
                timeout=20,
            )
            r.raise_for_status()
            payload = r.json()
            docs = payload.get("documents", [])
            meta = payload.get("meta") or {}
            if len(docs) != 1 or int(meta.get("total_count", 1)) != 1 or meta.get("is_end") is False:
                self.address_cache[cache_key] = {}
                return {}

            first = docs[0]
            road_obj = first.get("road_address") or {}
            addr_obj = first.get("address") or {}

            result = {
                "roadAddress": (road_obj.get("address_name") or "").strip(),
                "jibunAddress": (addr_obj.get("address_name") or "").strip(),
                "sido": self.normalize_sido_name(addr_obj.get("region_1depth_name") or road_obj.get("region_1depth_name") or ""),
                "cityRaw": (addr_obj.get("region_2depth_name") or road_obj.get("region_2depth_name") or "").strip(),
                "dong": (addr_obj.get("region_3depth_h_name") or addr_obj.get("region_3depth_name") or road_obj.get("region_3depth_name") or "").strip(),
            }
            self.address_cache[cache_key] = result
            return result

        except QuotaStop:
            raise
        except Exception as e:
            print(f"  카카오 주소검색 실패: {query} / {e}")
            self.address_cache[cache_key] = {}
            return {}

    def normalize_item_address(self, item: ComplexItem, sido: str, sigungu: str) -> ComplexItem:
        # Do not use name-only search to overwrite addresses. For a missing side
        # require exactly one geocoder record returning the original key unchanged.
        self.mark_existing_address_quality(item)
        if not self.should_normalize_address_item(item):
            return item
        result = self.kakao_address_search(item.roadAddress or item.jibunAddress)
        road, lot = result.get("roadAddress", ""), result.get("jibunAddress", "")
        if road and lot and self._pairs_match(self._row_pair(item), self._address_pair(item, road, lot)):
            item.roadAddress = item.roadAddress or road
            item.jibunAddress = item.jibunAddress or lot
            item.address = self.build_dual_address(item.roadAddress, item.jibunAddress)
        return self.mark_existing_address_quality(item)

    def should_skip_region(self, sido: str, sigungu: str, force: bool, min_count: int) -> bool:
        if force:
            return False

        path = self.region_output_path(sido, sigungu)
        count = self.region_file_count(path)

        if count < min_count:
            return False
        root = json.loads(path.read_text(encoding="utf-8"))
        now = int(time.time() * 1000)
        return (root.get("phonePolicy") == 1 and
                0 <= now - int(root.get("generatedAt") or 0) < PROOF_TTL_MS)

    def _review_region_numbers(self):
        # Cross-region sweep before publishing metadata. Unverified historical files
        # cannot claim a number or suppress a verified record. They require regeneration.
        # Keep only locations in the first pass, avoiding a nationwide DB in RAM.
        owners, blocked = {}, {}
        for path in sorted(DATA_DIR.glob("*.json")):
            if path.name.startswith("_"):
                continue
            root = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(root, dict) or not root.get("sido") or not root.get("sigungu"):
                continue
            for idx, row in enumerate(root.get("items", [])):
                if not isinstance(row, dict) or not row.get("phoneProof"):
                    continue
                item = self.dict_to_item(row)
                if not item.phone or not self.item_belongs_to_region(item, root["sido"], root["sigungu"]):
                    blocked.setdefault(path, set()).add(idx)
                    continue
                owners.setdefault(item.phone, []).append((path, idx, item.phoneProof["kind"] == "KAPT"))
        for locations in owners.values():
            if len(locations) <= 1:
                continue
            single_official = sum(official for _, _, official in locations) == 1
            for path, idx, official in locations:
                if not single_official or not official:
                    blocked.setdefault(path, set()).add(idx)
        for path, indices in blocked.items():
            root = json.loads(path.read_text(encoding="utf-8"))
            for idx in indices:
                item = self.dict_to_item(root["items"][idx])
                item.phoneConflict = True
                root["items"][idx] = self.item_to_dict(item)
            root["version"] = max(int(root["version"]) + 1, int(time.time()))
            root["updatedAt"] = now_text()
            atomic_json(path, root)
            print(f"{path.name}: 근거 만료·주소 불일치·중복 번호 {len(indices)}개 격리")

    def rebuild_metadata_from_output(self, review: bool = True):
        if review:
            self._review_region_numbers()
        metadata_files = []

        DATA_DIR.mkdir(parents=True, exist_ok=True)

        for path in sorted(DATA_DIR.glob("*.json")):
            try:
                with path.open("r", encoding="utf-8") as f:
                    root = json.load(f)

                sido = root.get("sido", "")
                sigungu = root.get("sigungu", "")
                items = root.get("items", [])
                count = len(items) if isinstance(items, list) else int(root.get("count") or 0)

                if not sido or not sigungu:
                    continue

                metadata_files.append({
                    "sido": sido,
                    "sigungu": sigungu,
                    "file": f"data/{path.name}",
                    "version": int(root.get("version") or time.time()),
                    "updatedAt": root.get("updatedAt") or now_text(),
                    "count": count,
                })

            except Exception as e:
                print(f"metadata 스캔 실패: {path.name} / {e}")

        metadata = {
            "version": int(time.time()),
            "updatedAt": now_text(),
            "files": metadata_files,
        }

        OUTPUT_DIR.mkdir(exist_ok=True)
        atomic_json(OUTPUT_DIR / "metadata.json", metadata)

        print(f"metadata 재작성 완료: {len(metadata_files)}개 지역")

    def audit_output(self, regions: List[Tuple[str, str]], min_count: int = 1):
        missing = []
        weak = []

        for sido, sigungu in regions:
            path = self.region_output_path(sido, sigungu)
            count = self.region_file_count(path)

            if count < 0:
                missing.append((sido, sigungu, count))
            elif count < min_count:
                weak.append((sido, sigungu, count))

        print("\n===== DB 점검 결과 =====")
        print(f"전체 대상 지역: {len(regions)}")
        print(f"파일 없음/깨짐: {len(missing)}")
        print(f"기준 미달({min_count}개 미만): {len(weak)}")

        if missing:
            print("\n[파일 없음/깨짐]")
            for sido, sigungu, _ in missing:
                print(f"  {sido}|{sigungu}")

        if weak:
            print(f"\n[기준 미달]")
            for sido, sigungu, count in weak:
                print(f"  {sido}|{sigungu} count={count}")

        if not missing and not weak:
            print("누락 의심 지역 없음")

    def load_state(self) -> dict:
        if not STATE_PATH.exists():
            return {}
        try:
            with STATE_PATH.open("r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def save_state(
        self,
        group_key: str,
        completed: List[str],
        remaining: List[Tuple[str, str]],
        status: str,
        reason: str = ""
    ):
        OUTPUT_DIR.mkdir(exist_ok=True)
        state = {
            "group": group_key,
            "updatedAt": now_text(),
            "status": status,
            "reason": reason,
            "completed": completed,
            "remaining": [f"{sido}|{sigungu}" for sido, sigungu in remaining],
            "limits": self.limiter.snapshot(),
        }
        atomic_json(STATE_PATH, state)

    def clear_state_if_done(self):
        if STATE_PATH.exists():
            try:
                STATE_PATH.unlink()
            except Exception:
                pass

    def refresh_priority(self, skip_web_phone: bool = False):
        """One-shot regional refresh. Never read, replace, or clear update_state.json."""
        completed = []
        try:
            for city in PRIORITY_CITIES:
                print(f"우선 갱신 시작: 경기도 {city}")
                records = self.build_region("경기도", city, skip_web_phone=skip_web_phone)
                self.write_region_file("경기도", city, records)
                completed.append(city)
                print(f"우선 갱신 완료: 경기도 {city}")
        finally:
            # A quota stop or failure in a later region must not orphan earlier versions.
            if completed:
                self.rebuild_metadata_from_output()
            print(f"우선 갱신 지역: {', '.join(completed) or '없음'} · 전국 진행 상태 유지")

    def run_regions(
        self,
        regions: List[Tuple[str, str]],
        skip_web_phone: bool = False,
        force: bool = False,
        min_count: int = 1,
        resume: bool = False,
        group_key: str = ""
    ):
        OUTPUT_DIR.mkdir(exist_ok=True)
        DATA_DIR.mkdir(parents=True, exist_ok=True)

        group_key = group_key or "manual"
        completed = []

        if resume:
            state = self.load_state()
            if state.get("group") == group_key and state.get("remaining"):
                parsed_remaining = []
                for raw in state.get("remaining", []):
                    if "|" in raw:
                        parsed_remaining.append(parse_region_arg(raw))
                if parsed_remaining:
                    print(f"이전 중단 지점부터 이어서 실행: {len(parsed_remaining)}개 남음")
                    regions = parsed_remaining
                    completed = list(state.get("completed", []))

        processed = 0
        skipped = 0
        failed = 0
        
        start_time = time.monotonic()

        try:
            for idx, (sido, sigungu) in enumerate(regions, start=1):
                path = self.region_output_path(sido, sigungu)
                current_key = f"{sido}|{sigungu}"
                remaining_after_current = regions[idx:]

                if self.should_skip_region(sido, sigungu, force=force, min_count=min_count):
                    count = self.region_file_count(path)
                    skipped += 1
                    completed.append(current_key)
                    self.save_state(group_key, completed, remaining_after_current, "running")
                    print(f"\n[{idx}/{len(regions)}] {sido} {sigungu} 건너뜀 · 기존 {count}개")
                    continue

                elapsed = int(time.monotonic() - start_time)

                elapsed_h = elapsed // 3600
                elapsed_m = (elapsed % 3600) // 60
                elapsed_s = elapsed % 60

                done_count = max(1, processed + skipped)
                avg_sec = elapsed / done_count

                remaining_count = len(regions) - (processed + skipped)
                eta_sec = int(avg_sec * remaining_count)

                eta_h = eta_sec // 3600
                eta_m = (eta_sec % 3600) // 60

                print(
                f"\n[{idx}/{len(regions)}] {sido} {sigungu} 생성 시작 "
                f"| 경과 {elapsed_h}시간 {elapsed_m}분 {elapsed_s}초 "
                f"| 예상남음 {eta_h}시간 {eta_m}분"
                )

                try:
                    items = self.build_region(sido, sigungu, skip_web_phone=skip_web_phone)
                    file_path = self.write_region_file(sido, sigungu, items)
                    processed += 1
                    completed.append(current_key)
                    self.save_state(group_key, completed, remaining_after_current, "running")
                    print(f"완료: {sido} {sigungu} {len(items)}개 → {file_path}")

                except QuotaStop:
                    raise

                except Exception as e:
                    failed += 1
                    print(f"실패: {sido} {sigungu} / {e}")

                    self.save_state(
                        group_key,
                        completed,
                        [(sido, sigungu)] + remaining_after_current,
                        "stopped",
                        reason=f"지역 처리 실패: {sido}|{sigungu} / {e}"
                    )

                    self.rebuild_metadata_from_output()
                    print("\n지역 처리 실패로 중단했습니다.")
                    print("다음 실행 때 --resume 옵션으로 이어서 처리됩니다.")
                    print(f"남은 지역: {1 + len(remaining_after_current)}개")
                    # 지역 실패를 성공 종료(code 0)로 숨기지 않도록 CI에도 실패를 전달한다.
                    raise SystemExit(1)

            self.rebuild_metadata_from_output()
            self.clear_state_if_done()

            print("\n전체 완료")
            print(f"처리: {processed}개 / 건너뜀: {skipped}개 / 실패: {failed}개")
            print(f"GitHub 업로드 대상 폴더: {OUTPUT_DIR.resolve()}")

        except QuotaStop as e:
            # 현재 처리 중이던 지역은 완료된 게 아니므로
            # 다음 실행 때 같은 시/군/구를 처음부터 다시 처리하게 한다.
            try:
                remaining = [(sido, sigungu)] + remaining_after_current
            except Exception:
                remaining = regions

            self.save_state(group_key, completed, remaining, "stopped", reason=str(e))
            self.rebuild_metadata_from_output()

            print(f"\n호출량 보호로 정상 중단: {e}")
            print("현재 지역은 완료 처리하지 않았습니다.")
            print("다음 실행 때 --resume 옵션으로 현재 지역 처음부터 다시 처리됩니다.")
            print(f"남은 지역: {len(remaining)}개")

    def load_naver_queue(self) -> dict:
        if not NAVER_QUEUE_PATH.exists():
            return {"version": 2, "updatedAt": now_text(), "pending": [], "deepPending": [], "done": []}
        try:
            with NAVER_QUEUE_PATH.open("r", encoding="utf-8") as f:
                root = json.load(f)
            if not isinstance(root, dict):
                root = {}
            root.setdefault("version", 2)
            root.setdefault("updatedAt", now_text())
            root.setdefault("pending", [])
            root.setdefault("deepPending", [])
            root.setdefault("done", [])
            if not isinstance(root.get("pending"), list):
                root["pending"] = []
            if not isinstance(root.get("deepPending"), list):
                root["deepPending"] = []
            if not isinstance(root.get("done"), list):
                root["done"] = []
            return root
        except Exception:
            return {"version": 2, "updatedAt": now_text(), "pending": [], "deepPending": [], "done": []}

    def save_naver_queue(self, queue: dict):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        queue["version"] = 2
        queue["updatedAt"] = now_text()
        tmp_path = NAVER_QUEUE_PATH.with_suffix(NAVER_QUEUE_PATH.suffix + ".tmp")
        with tmp_path.open("w", encoding="utf-8") as f:
            json.dump(queue, f, ensure_ascii=False, indent=2)
        tmp_path.replace(NAVER_QUEUE_PATH)

    def should_enqueue_naver_deep(self, item: ComplexItem) -> bool:
        # HTML and snippet passes are intentionally disabled, including old queues.
        return False

    def queue_key_for_item(self, sido: str, sigungu: str, item: ComplexItem) -> str:
        return f"{sido}|{sigungu}|{self.make_shared_key(item)}"

    def should_queue_naver(self, item: ComplexItem) -> bool:
        return bool(not item.phone and self.should_enrich_phone_item(item))

    def enqueue_naver_candidates(self, sido: str, sigungu: str, items: List[ComplexItem]):
        queue = self.load_naver_queue()
        pending = queue.get("pending", [])
        done = queue.get("done", [])

        done_keys = set()
        for d in done:
            if isinstance(d, dict) and d.get("key"):
                done_keys.add(d.get("key"))
            elif isinstance(d, str):
                done_keys.add(d)

        pending_by_key = {}
        for p in pending:
            if isinstance(p, dict) and p.get("key"):
                pending_by_key[p["key"]] = p

        added = 0
        file_name = f"data/{self.region_output_path(sido, sigungu).name}"

        for item in items:
            if not self.should_queue_naver(item):
                continue

            key = self.queue_key_for_item(sido, sigungu, item)
            if key in done_keys:
                continue

            entry = {
                "key": key,
                "region": f"{sido}|{sigungu}",
                "file": file_name,
                "sharedKey": item.sharedKey or self.make_shared_key(item),
                "name": item.name,
                "address": item.address,
                "roadAddress": item.roadAddress,
                "jibunAddress": item.jibunAddress,
                "phone": item.phone,
                "confidenceScore": int(item.confidenceScore or 0),
                "phoneStatus": item.phoneStatus,
                "tries": int((pending_by_key.get(key) or {}).get("tries") or 0),
                "lastError": (pending_by_key.get(key) or {}).get("lastError", ""),
                "updatedAt": now_text(),
            }

            if key not in pending_by_key:
                added += 1
            pending_by_key[key] = entry

        queue["pending"] = list(pending_by_key.values())
        self.save_naver_queue(queue)

        if added > 0:
            print(f"네이버 보강 큐 추가: {sido} {sigungu} {added}개 / 전체 대기 {len(queue['pending'])}개")
        else:
            print(f"네이버 보강 큐 추가 없음 / 전체 대기 {len(queue['pending'])}개")


    def load_repair_queue(self) -> dict:
        if not REPAIR_QUEUE_PATH.exists():
            return {"version": 1, "updatedAt": now_text(), "pending": [], "done": [], "giveUp": []}
        try:
            with REPAIR_QUEUE_PATH.open("r", encoding="utf-8") as f:
                root = json.load(f)
            if not isinstance(root, dict):
                root = {}
            root.setdefault("version", 1)
            root.setdefault("updatedAt", now_text())
            root.setdefault("pending", [])
            root.setdefault("done", [])
            root.setdefault("giveUp", [])
            if not isinstance(root.get("pending"), list):
                root["pending"] = []
            if not isinstance(root.get("done"), list):
                root["done"] = []
            if not isinstance(root.get("giveUp"), list):
                root["giveUp"] = []
            return root
        except Exception:
            return {"version": 1, "updatedAt": now_text(), "pending": [], "done": [], "giveUp": []}

    def save_repair_queue(self, queue: dict):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        queue["version"] = 1
        queue["updatedAt"] = now_text()
        atomic_json(REPAIR_QUEUE_PATH, queue)

    def load_verify_queue(self) -> dict:
        if not VERIFY_QUEUE_PATH.exists():
            return {"version": 1, "updatedAt": now_text(), "pending": [], "done": [], "giveUp": []}
        try:
            with VERIFY_QUEUE_PATH.open("r", encoding="utf-8") as f:
                root = json.load(f)
            if not isinstance(root, dict):
                root = {}
            root.setdefault("version", 1)
            root.setdefault("updatedAt", now_text())
            root.setdefault("pending", [])
            root.setdefault("done", [])
            root.setdefault("giveUp", [])
            if not isinstance(root.get("pending"), list):
                root["pending"] = []
            if not isinstance(root.get("done"), list):
                root["done"] = []
            if not isinstance(root.get("giveUp"), list):
                root["giveUp"] = []
            return root
        except Exception:
            return {"version": 1, "updatedAt": now_text(), "pending": [], "done": [], "giveUp": []}

    def save_verify_queue(self, queue: dict):
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        queue["version"] = 1
        queue["updatedAt"] = now_text()
        atomic_json(VERIFY_QUEUE_PATH, queue)

    def verify_key_for_item(self, file_name: str, sido: str, sigungu: str, item: ComplexItem) -> str:
        return f"VERIFY_KAPT|{file_name}|{self.make_shared_key(item)}|{item.phone}"

    def should_queue_verify(self, item: ComplexItem) -> bool:
        return bool(valid_kapt_code(item.kaptCode) and not item.phoneConflict and self._row_pair(item))

    def build_verify_queue_from_files(self, max_items: int = 999999999):
        queue = self.load_verify_queue()
        pending = queue.get("pending", [])
        done = queue.get("done", [])
        give_up = queue.get("giveUp", [])

        blocked_keys = set()
        for group in (done, give_up):
            for x in group:
                if isinstance(x, dict) and x.get("key"):
                    blocked_keys.add(x.get("key"))
                elif isinstance(x, str):
                    blocked_keys.add(x)

        pending_by_key = {}
        for p in pending:
            if isinstance(p, dict) and p.get("key"):
                pending_by_key[p["key"]] = p

        added = 0
        scanned_files = 0

        for path in sorted(DATA_DIR.glob("*.json")):
            if path.name.startswith("_"):
                continue
            try:
                with path.open("r", encoding="utf-8") as f:
                    root = json.load(f)
                items = root.get("items", [])
                if not isinstance(items, list):
                    continue
                sido = root.get("sido", "")
                sigungu = root.get("sigungu", "")
                file_name = f"data/{path.name}"
                scanned_files += 1

                for obj in items:
                    if added >= max_items:
                        break
                    item = self.dict_to_item(obj if isinstance(obj, dict) else {})
                    item.sido = item.sido or sido
                    item.city = item.city or sigungu
                    item.sharedKey = item.sharedKey or self.make_shared_key(item)

                    if not self.should_queue_verify(item):
                        continue

                    key = self.verify_key_for_item(file_name, sido, sigungu, item)
                    if key in blocked_keys:
                        continue

                    old = pending_by_key.get(key) or {}
                    entry = {
                        "key": key,
                        "type": "VERIFY_KAPT_SINGLE",
                        "region": f"{sido}|{sigungu}",
                        "file": file_name,
                        "sharedKey": item.sharedKey,
                        "name": item.name,
                        "address": item.address,
                        "roadAddress": item.roadAddress,
                        "jibunAddress": item.jibunAddress,
                        "phone": item.phone,
                        "confidenceScore": int(item.confidenceScore or 0),
                        "phoneStatus": item.phoneStatus,
                        "tries": int(old.get("tries") or 0),
                        "lastError": old.get("lastError", ""),
                        "updatedAt": now_text(),
                    }
                    if key not in pending_by_key:
                        added += 1
                    pending_by_key[key] = entry

                if added >= max_items:
                    break
            except Exception as e:
                print(f"검증 큐 스캔 실패: {path.name} / {e}")

        queue["pending"] = list(pending_by_key.values())
        self.save_verify_queue(queue)
        print(f"K-apt 단독번호 검증 큐 생성/갱신 완료: 스캔 {scanned_files}개 파일 / 신규 {added}개 / 대기 {len(queue['pending'])}개")

    def verify_kapt_single_item(self, item: ComplexItem) -> Tuple[ComplexItem, bool]:
        before = self.item_to_dict(item)
        if self.should_queue_verify(item):
            # On a transient provider error, keep the original evidence clock.
            fresh = self.fetch_kapt_detail(
                item.kaptCode, {"kaptCode": item.kaptCode, "kaptName": item.name},
                int(time.time() * 1000), item.sido, item.city
            )
            if not fresh.detailUpdatedAt:
                # Transport failures raise and are retried by the queue. A completed
                # response with missing or conflicting identity withdraws old proof.
                item.phoneConflict = True
                self.finalize_phone_fields(item)
            else:
                if fresh.phoneProof and self._proof_valid(item, fresh.phoneProof):
                    self._accept_proof(item, fresh.phoneProof)
                elif item.phoneProof.get("kind") == "KAPT" or not self._pairs_match(self._row_pair(item), self._row_pair(fresh)):
                    item.phoneConflict = True
                    self.finalize_phone_fields(item)
        return item, before != self.item_to_dict(item)

    def update_item_in_region_file_for_verify(self, file_path: Path, entry: dict) -> bool:
        if not file_path.exists():
            raise FileNotFoundError(f"지역 파일 없음: {file_path}")

        with file_path.open("r", encoding="utf-8") as f:
            root = json.load(f)

        items = root.get("items", [])
        if not isinstance(items, list):
            raise ValueError("items 배열 없음")

        sido = root.get("sido", "")
        sigungu = root.get("sigungu", "")
        target_key = entry.get("key", "")

        changed = False
        matched = False
        new_items = []

        for obj in items:
            item = self.dict_to_item(obj if isinstance(obj, dict) else {})
            item.sido = item.sido or sido
            item.city = item.city or sigungu
            item.sharedKey = item.sharedKey or self.make_shared_key(item)
            item_key = self.verify_key_for_item(f"data/{file_path.name}", sido, sigungu, item)

            same = item_key == target_key

            if same and not matched:
                matched = True
                item, item_changed = self.verify_kapt_single_item(item)
                changed = changed or item_changed

            new_items.append(self.item_to_dict(item))

        if not matched:
            raise ValueError("검증 대상 항목 매칭 실패")

        if changed:
            rows = [self.dict_to_item(row) for row in new_items]
            self._quarantine_conflicts(rows)
            root["items"] = [self.item_to_dict(item) for item in rows]
            root["count"] = len(rows)
            root["version"] = max(int(root.get("version") or 0) + 1, int(time.time()))
            root["updatedAt"] = now_text()
            atomic_json(file_path, root)

        return changed

    def process_verify_queue(self, max_items: int = 500, max_per_region: int = 60):
        queue = self.load_verify_queue()
        pending = queue.get("pending", [])
        done = queue.get("done", [])
        give_up = queue.get("giveUp", [])

        if not pending:
            print("K-apt 단독번호 검증 큐 없음")
            return

        print(f"K-apt 단독번호 검증 큐 처리 시작: 대기 {len(pending)}개 / 이번 실행 최대 {max_items}개 / 지역당 최대 {max_per_region}개")

        new_pending = []
        processed_count = 0
        changed_count = 0
        region_counts: Dict[str, int] = {}

        i = 0
        while i < len(pending):
            entry = pending[i]
            i += 1

            if not isinstance(entry, dict):
                continue

            region = entry.get("region", "")
            if processed_count >= max_items:
                new_pending.append(entry)
                continue

            if max_per_region > 0 and int(region_counts.get(region, 0)) >= max_per_region:
                new_pending.append(entry)
                continue

            key = entry.get("key", "")
            # A failed queue attempt consumes the same work budget as a successful attempt.
            processed_count += 1
            region_counts[region] = int(region_counts.get(region, 0)) + 1
            file_raw = entry.get("file", "")
            file_path = OUTPUT_DIR / file_raw if file_raw else None

            try:
                if not key or file_path is None:
                    raise ValueError("검증 큐 key/file 없음")

                changed = self.update_item_in_region_file_for_verify(file_path, entry)
                if changed:
                    changed_count += 1

                done.append({
                    "key": key,
                    "type": entry.get("type", ""),
                    "region": region,
                    "file": entry.get("file", ""),
                    "name": entry.get("name", ""),
                    "processedAt": now_text(),
                    "changed": changed,
                })

                queue["pending"] = new_pending + pending[i:]
                queue["done"] = done
                queue["giveUp"] = give_up
                self.save_verify_queue(queue)

                if processed_count % 20 == 0:
                    print(f"  검증 큐 처리 {processed_count}개 / 변경 {changed_count}개 / 남은 {len(queue['pending'])}개")

            except QuotaStop as e:
                entry["tries"] = int(entry.get("tries") or 0) + 1
                entry["lastError"] = str(e)
                entry["updatedAt"] = now_text()
                new_pending.append(entry)
                new_pending.extend(pending[i:])
                queue["pending"] = new_pending
                queue["done"] = done
                queue["giveUp"] = give_up
                self.save_verify_queue(queue)
                self.rebuild_metadata_from_output()
                print(f"\n검증 큐 처리 중단: {e}")
                print(f"처리 {processed_count}개 / 변경 {changed_count}개 / 남은 {len(new_pending)}개")
                return

            except Exception as e:
                entry["tries"] = int(entry.get("tries") or 0) + 1
                entry["lastError"] = str(e)
                entry["updatedAt"] = now_text()
                if int(entry.get("tries") or 0) < 3:
                    new_pending.append(entry)
                else:
                    give_up.append({
                        "key": key,
                        "type": entry.get("type", ""),
                        "region": region,
                        "file": entry.get("file", ""),
                        "name": entry.get("name", ""),
                        "processedAt": now_text(),
                        "changed": False,
                        "error": str(e),
                    })

                queue["pending"] = new_pending + pending[i:]
                queue["done"] = done
                queue["giveUp"] = give_up
                self.save_verify_queue(queue)

        queue["pending"] = new_pending
        queue["done"] = done
        queue["giveUp"] = give_up
        self.save_verify_queue(queue)
        self.rebuild_metadata_from_output()
        print(f"K-apt 단독번호 검증 큐 처리 완료: 처리 {processed_count}개 / 변경 {changed_count}개 / 남은 {len(new_pending)}개 / 포기 {len(give_up)}개")

    def repair_key_for_item(self, file_name: str, sido: str, sigungu: str, item: ComplexItem, repair_type: str) -> str:
        return f"{repair_type}|{file_name}|{self.make_shared_key(item)}"

    def repair_types_for_item(self, item: ComplexItem) -> List[str]:
        out = []
        if self.should_normalize_address_item(item):
            out.append("ADDRESS_WEAK")
        if not item.phone and self.should_enrich_phone_item(item):
            out.append("PHONE_MISSING")
        return out

    def build_repair_queue_from_files(self, max_items: int = 999999999):
        queue = self.load_repair_queue()
        pending = queue.get("pending", [])
        done = queue.get("done", [])
        give_up = queue.get("giveUp", [])

        blocked_keys = set()
        for group in (done, give_up):
            for x in group:
                if isinstance(x, dict) and x.get("key"):
                    blocked_keys.add(x.get("key"))
                elif isinstance(x, str):
                    blocked_keys.add(x)

        pending_by_key = {}
        for p in pending:
            if isinstance(p, dict) and p.get("key"):
                pending_by_key[p["key"]] = p

        added = 0
        scanned_files = 0

        for path in sorted(DATA_DIR.glob("*.json")):
            if path.name.startswith("_"):
                continue
            try:
                with path.open("r", encoding="utf-8") as f:
                    root = json.load(f)
                items = root.get("items", [])
                if not isinstance(items, list):
                    continue
                sido = root.get("sido", "")
                sigungu = root.get("sigungu", "")
                file_name = f"data/{path.name}"
                scanned_files += 1

                for obj in items:
                    if added >= max_items:
                        break
                    item = self.dict_to_item(obj if isinstance(obj, dict) else {})
                    item.sido = item.sido or sido
                    item.city = item.city or sigungu
                    item.sharedKey = item.sharedKey or self.make_shared_key(item)
                    for repair_type in self.repair_types_for_item(item):
                        key = self.repair_key_for_item(file_name, sido, sigungu, item, repair_type)
                        if key in blocked_keys:
                            continue
                        old = pending_by_key.get(key) or {}
                        entry = {
                            "key": key,
                            "type": repair_type,
                            "region": f"{sido}|{sigungu}",
                            "file": file_name,
                            "sharedKey": item.sharedKey,
                            "name": item.name,
                            "address": item.address,
                            "roadAddress": item.roadAddress,
                            "jibunAddress": item.jibunAddress,
                            "phone": item.phone,
                            "confidenceScore": int(item.confidenceScore or 0),
                            "phoneStatus": item.phoneStatus,
                            "tries": int(old.get("tries") or 0),
                            "lastError": old.get("lastError", ""),
                            "updatedAt": now_text(),
                        }
                        if key not in pending_by_key:
                            added += 1
                        pending_by_key[key] = entry
                if added >= max_items:
                    break
            except Exception as e:
                print(f"보강 큐 스캔 실패: {path.name} / {e}")

        queue["pending"] = list(pending_by_key.values())
        self.save_repair_queue(queue)
        print(f"보강 큐 생성/갱신 완료: 스캔 {scanned_files}개 파일 / 신규 {added}개 / 대기 {len(queue['pending'])}개")

    def update_item_for_repair(self, item: ComplexItem, repair_type: str, sido: str, sigungu: str) -> Tuple[ComplexItem, bool]:
        before = json.dumps(self.item_to_dict(item), ensure_ascii=False, sort_keys=True)

        if repair_type == "ADDRESS_WEAK":
            if self.should_normalize_address_item(item):
                item = self.normalize_item_address(item, sido, sigungu)
            else:
                item = self.mark_existing_address_quality(item)

        elif repair_type in ("PHONE_MISSING", "PHONE_LOW_CONFIDENCE"):
            item = self.enrich_phone(
                item,
                skip_web_phone=False,
                use_kakao=True,
                use_naver_local=True,
                use_naver_web=True,
            )

        else:
            # 알 수 없는 타입은 안전하게 변경하지 않는다.
            item = self.finalize_phone_fields(item)

        item.sharedKey = item.sharedKey or self.make_shared_key(item)
        after = json.dumps(self.item_to_dict(item), ensure_ascii=False, sort_keys=True)
        return item, before != after

    def update_item_in_region_file_for_repair(self, file_path: Path, entry: dict) -> bool:
        if not file_path.exists():
            raise FileNotFoundError(f"지역 파일 없음: {file_path}")

        with file_path.open("r", encoding="utf-8") as f:
            root = json.load(f)

        items = root.get("items", [])
        if not isinstance(items, list):
            raise ValueError("items 배열 없음")

        sido = root.get("sido", "")
        sigungu = root.get("sigungu", "")
        target_key = entry.get("key", "")
        repair_type = entry.get("type", "")

        changed = False
        matched = False
        new_items = []

        for obj in items:
            item = self.dict_to_item(obj if isinstance(obj, dict) else {})
            item.sido = item.sido or sido
            item.city = item.city or sigungu
            item.sharedKey = item.sharedKey or self.make_shared_key(item)

            item_key = self.repair_key_for_item(f"data/{file_path.name}", sido, sigungu, item, repair_type)
            same = item_key == target_key

            if same and not matched:
                matched = True
                item, item_changed = self.update_item_for_repair(item, repair_type, sido, sigungu)
                changed = changed or item_changed

            new_items.append(self.item_to_dict(item))

        if not matched:
            raise ValueError("대상 항목 매칭 실패")

        if changed:
            rows = [self.dict_to_item(row) for row in new_items]
            self._quarantine_conflicts(rows)
            root["items"] = [self.item_to_dict(item) for item in rows]
            root["count"] = len(rows)
            root["version"] = max(int(root.get("version") or 0) + 1, int(time.time()))
            root["updatedAt"] = now_text()
            atomic_json(file_path, root)

        return changed

    def process_repair_queue(self, max_items: int = 300, max_per_region: int = 80):
        queue = self.load_repair_queue()
        pending = queue.get("pending", [])
        done = queue.get("done", [])
        give_up = queue.get("giveUp", [])

        if not pending:
            print("보강 큐 없음")
            return

        print(f"보강 큐 처리 시작: 대기 {len(pending)}개 / 이번 실행 최대 {max_items}개 / 지역당 최대 {max_per_region}개")

        new_pending = []
        processed_count = 0
        changed_count = 0
        region_counts: Dict[str, int] = {}

        i = 0
        while i < len(pending):
            entry = pending[i]
            i += 1

            if not isinstance(entry, dict):
                continue

            region = entry.get("region", "")
            if processed_count >= max_items:
                new_pending.append(entry)
                continue

            if max_per_region > 0 and int(region_counts.get(region, 0)) >= max_per_region:
                new_pending.append(entry)
                continue

            key = entry.get("key", "")
            # A failed queue attempt consumes the same work budget as a successful attempt.
            processed_count += 1
            region_counts[region] = int(region_counts.get(region, 0)) + 1
            file_raw = entry.get("file", "")
            file_path = OUTPUT_DIR / file_raw if file_raw else None

            try:
                if not key or file_path is None:
                    raise ValueError("큐 key/file 없음")

                changed = self.update_item_in_region_file_for_repair(file_path, entry)
                if changed:
                    changed_count += 1

                done.append({
                    "key": key,
                    "type": entry.get("type", ""),
                    "region": region,
                    "file": entry.get("file", ""),
                    "name": entry.get("name", ""),
                    "processedAt": now_text(),
                    "changed": changed,
                })

                # 정확한 이어하기를 위해 항목 1개 처리할 때마다 큐 저장
                queue["pending"] = new_pending + pending[i:]
                queue["done"] = done
                queue["giveUp"] = give_up
                self.save_repair_queue(queue)

                if processed_count % 20 == 0:
                    print(f"  보강 큐 처리 {processed_count}개 / 변경 {changed_count}개 / 남은 {len(queue['pending'])}개")

            except QuotaStop as e:
                entry["tries"] = int(entry.get("tries") or 0) + 1
                entry["lastError"] = str(e)
                entry["updatedAt"] = now_text()
                new_pending.append(entry)
                new_pending.extend(pending[i:])
                queue["pending"] = new_pending
                queue["done"] = done
                queue["giveUp"] = give_up
                self.save_repair_queue(queue)
                self.rebuild_metadata_from_output()
                print(f"\n보강 큐 처리 중단: {e}")
                print(f"처리 {processed_count}개 / 변경 {changed_count}개 / 남은 {len(new_pending)}개")
                return

            except Exception as e:
                entry["tries"] = int(entry.get("tries") or 0) + 1
                entry["lastError"] = str(e)
                entry["updatedAt"] = now_text()
                if int(entry.get("tries") or 0) < 3:
                    new_pending.append(entry)
                else:
                    give_up.append({
                        "key": key,
                        "type": entry.get("type", ""),
                        "region": region,
                        "file": entry.get("file", ""),
                        "name": entry.get("name", ""),
                        "processedAt": now_text(),
                        "changed": False,
                        "error": str(e),
                    })

                queue["pending"] = new_pending + pending[i:]
                queue["done"] = done
                queue["giveUp"] = give_up
                self.save_repair_queue(queue)

        queue["pending"] = new_pending
        queue["done"] = done
        queue["giveUp"] = give_up
        self.save_repair_queue(queue)
        self.rebuild_metadata_from_output()
        print(f"보강 큐 처리 완료: 처리 {processed_count}개 / 변경 {changed_count}개 / 남은 {len(new_pending)}개 / 포기 {len(give_up)}개")

    def item_to_dict(self, item: ComplexItem) -> dict:
        # Android 1.6.19 treats a present but empty proof as malformed.
        # Omit absent evidence. Never discard an explicit conflict flag.
        row = asdict(self.finalize_phone_fields(item))
        if not row["phoneProof"]:
            del row["phoneProof"]
        return row

    def dict_to_item(self, obj: dict) -> ComplexItem:
        allowed = {f.name for f in ComplexItem.__dataclass_fields__.values()}
        clean = {k: v for k, v in (obj or {}).items() if k in allowed}
        item = ComplexItem(**clean)
        item.sharedKey = self.make_shared_key(item)
        # A conflicting payload cannot be "repaired" by silently choosing a field.
        # Empty objects were the original 1.6.19 writer's no-proof placeholder.
        # Reject malformed nonempty evidence before finalization could erase it.
        if "phoneConflict" in clean and type(clean["phoneConflict"]) is not bool:
            item.phoneConflict = True
        if item.phoneProof is not None and item.phoneProof != {} and not self._proof_valid(item, item.phoneProof):
            item.phoneConflict = True
        if item.phoneProof and isinstance(item.phoneProof, dict):
            expected = item.phoneProof.get("number")
            if (item.phone != expected or item.phones != [expected] or
                    not isinstance(item.phoneCandidates, list) or
                    any(not isinstance(c, dict) or c.get("number") != expected for c in item.phoneCandidates)):
                item.phoneConflict = True
        return self.finalize_phone_fields(item)

    def update_item_in_region_file(self, file_path: Path, target_key: str, naver_mode: str = "fast") -> Tuple[bool, bool]:
        if not file_path.exists():
            return False, False

        with file_path.open("r", encoding="utf-8") as f:
            root = json.load(f)

        items = root.get("items", [])
        if not isinstance(items, list):
            return False, False

        naver_mode = (naver_mode or "fast").strip().lower()
        use_naver_web = naver_mode in ("deep", "all", "full")
        use_naver_local = True
        skip_web_phone = False

        changed = False
        needs_deep = False
        new_items = []

        for obj in items:
            item = self.dict_to_item(obj if isinstance(obj, dict) else {})
            item_key = self.queue_key_for_item(item.sido or root.get("sido", ""), item.city or root.get("sigungu", ""), item)

            if item_key == target_key:
                before = self.item_to_dict(item)
                item = self.enrich_phone(
                    item,
                    skip_web_phone=skip_web_phone,
                    use_kakao=False,
                    use_naver_local=use_naver_local,
                    use_naver_web=use_naver_web,
                )
                item.sharedKey = item.sharedKey or self.make_shared_key(item)
                changed = changed or before != self.item_to_dict(item)
                needs_deep = needs_deep or (naver_mode == "fast" and self.should_enqueue_naver_deep(item))

            new_items.append(self.item_to_dict(item))

        if changed:
            rows = [self.dict_to_item(row) for row in new_items]
            self._quarantine_conflicts(rows)
            root["items"] = [self.item_to_dict(item) for item in rows]
            root["count"] = len(rows)
            root["version"] = max(int(root.get("version") or 0) + 1, int(time.time()))
            root["updatedAt"] = now_text()
            tmp_path = file_path.with_suffix(file_path.suffix + ".tmp")
            with tmp_path.open("w", encoding="utf-8") as f:
                json.dump(root, f, ensure_ascii=False, indent=2)
            tmp_path.replace(file_path)

        return changed, needs_deep

    def process_naver_queue(self, max_items: int = 999999999, mode: str = "fast"):
        queue = self.load_naver_queue()
        mode = (mode or "fast").strip().lower()
        if mode not in ("fast", "deep", "all", "full"):
            mode = "fast"
        if mode == "full":
            mode = "all"

        source_key = "deepPending" if mode == "deep" else "pending"
        pending = queue.get(source_key, [])
        done = queue.get("done", [])
        deep_pending = queue.get("deepPending", [])

        if not pending:
            print(f"네이버 보강 큐 없음: mode={mode} / source={source_key}")
            return

        print(
            f"네이버 보강 큐 처리 시작: mode={mode} / "
            f"대기 {len(pending)}개 / deep대기 {len(deep_pending)}개 / 이번 실행 최대 {max_items}개"
        )

        new_pending = []
        processed_count = 0
        changed_count = 0
        deep_added_count = 0
        deep_keys = set()
        for d in deep_pending:
            if isinstance(d, dict) and d.get("key"):
                deep_keys.add(d.get("key"))

        def add_deep_pending(entry: dict):
            nonlocal deep_added_count
            key = entry.get("key", "")
            if not key or key in deep_keys:
                return
            copied = dict(entry)
            copied["stage"] = "deep"
            copied["updatedAt"] = now_text()
            copied["lastError"] = copied.get("lastError", "")
            deep_pending.append(copied)
            deep_keys.add(key)
            deep_added_count += 1

        def checkpoint(next_index: int, reason: str = "checkpoint"):
            # 현재 처리 중인 소스 큐만 갱신한다. fast 처리 중 deepPending은 별도 유지/추가된다.
            queue[source_key] = new_pending + pending[next_index:]
            if source_key != "deepPending":
                queue["deepPending"] = deep_pending
            queue["done"] = done
            self.save_naver_queue(queue)
            print(
                f"  네이버 큐 저장({reason}): mode={mode} / 처리 {processed_count}개 / "
                f"변경 {changed_count}개 / deep추가 {deep_added_count}개 / "
                f"남은 {len(queue[source_key])}개 / deep대기 {len(queue.get('deepPending', []))}개"
            )

        for i, entry in enumerate(pending):
            if processed_count >= max_items:
                new_pending.extend(pending[i:])
                break

            if not isinstance(entry, dict):
                continue

            key = entry.get("key", "")
            # A failed queue attempt consumes the same work budget as a successful attempt.
            processed_count += 1
            file_raw = entry.get("file", "")
            file_path = OUTPUT_DIR / file_raw if file_raw else None

            try:
                if not key or file_path is None or not file_path.exists():
                    raise FileNotFoundError("지역 파일 또는 큐 키 없음")

                changed, needs_deep = self.update_item_in_region_file(file_path, key, naver_mode=mode)
                if changed:
                    changed_count += 1
                if mode == "fast" and needs_deep:
                    add_deep_pending(entry)

                done.append({
                    "key": key,
                    "stage": mode,
                    "region": entry.get("region", ""),
                    "file": entry.get("file", ""),
                    "name": entry.get("name", ""),
                    "processedAt": now_text(),
                    "changed": changed,
                    "needsDeep": bool(needs_deep),
                })

                # GitHub 강제취소 대비: 5개마다 저장한다.
                if processed_count % 5 == 0:
                    print(
                        f"  네이버 큐 처리 {processed_count}개 / 변경 {changed_count}개 / "
                        f"deep추가 {deep_added_count}개 / 남은 {len(pending) - i - 1}개"
                    )
                    checkpoint(i + 1, "5-items")

            except QuotaStop as e:
                entry["tries"] = int(entry.get("tries") or 0) + 1
                entry["lastError"] = str(e)
                entry["updatedAt"] = now_text()
                new_pending.append(entry)

                checkpoint(i + 1, "quota-stop")
                self.rebuild_metadata_from_output()
                print(f"\n네이버 보강 큐 처리 중단: {e}")
                print(
                    f"처리 {processed_count}개 / 변경 {changed_count}개 / "
                    f"deep추가 {deep_added_count}개 / 남은 {len(queue.get(source_key, []))}개"
                )
                return

            except Exception as e:
                entry["tries"] = int(entry.get("tries") or 0) + 1
                entry["lastError"] = str(e)
                entry["updatedAt"] = now_text()

                if int(entry.get("tries") or 0) < 3:
                    new_pending.append(entry)
                else:
                    done.append({
                        "key": key,
                        "stage": mode,
                        "region": entry.get("region", ""),
                        "file": entry.get("file", ""),
                        "name": entry.get("name", ""),
                        "processedAt": now_text(),
                        "changed": False,
                        "error": str(e),
                    })

                checkpoint(i + 1, "exception")

        queue[source_key] = new_pending
        if source_key != "deepPending":
            queue["deepPending"] = deep_pending
        queue["done"] = done
        self.save_naver_queue(queue)
        self.rebuild_metadata_from_output()
        print(
            f"네이버 보강 큐 처리 완료: mode={mode} / 처리 {processed_count}개 / "
            f"변경 {changed_count}개 / deep추가 {deep_added_count}개 / "
            f"남은 {len(new_pending)}개 / deep대기 {len(deep_pending)}개"
        )

    def mark_existing_address_quality(self, item: ComplexItem) -> ComplexItem:
        for line in (item.address or "").splitlines():
            line = line.strip()
            if not item.roadAddress and self._address_key(line, item.sido, item.city, "road"):
                item.roadAddress = line
            if not item.jibunAddress and self._address_key(line, item.sido, item.city, "jibun"):
                item.jibunAddress = line
        item.addressQuality = (
            "ROAD_AND_JIBUN" if item.roadAddress and item.jibunAddress else
            "ROAD_ONLY" if item.roadAddress else "JIBUN_ONLY" if item.jibunAddress else
            "RAW" if item.address else "UNKNOWN"
        )
        item.district = item.district or self.extract_district(item.address)
        item.dong = item.dong or self.extract_dong(item.jibunAddress)
        item.sharedKey = self.make_shared_key(item)
        return self.finalize_phone_fields(item)

    def should_normalize_address_item(self, item: ComplexItem) -> bool:
        return bool(self._row_pair(item) and not (item.roadAddress and item.jibunAddress))

    def should_enrich_phone_item(self, item: ComplexItem) -> bool:
        return bool(item.name and self._row_pair(item) and not item.phoneConflict
                    and (not item.phone or self.enrich_strong_phone))

    def _legacy_hints(self, sido: str, city: str):
        path = self.region_output_path(sido, city)
        if not path.is_file():
            return []
        try:
            root = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(root, dict) or root.get("sido") != sido or root.get("sigungu") != city:
            return []
        rows = root.get("items")
        if not isinstance(rows, list):
            return []
        result = []
        for raw in rows:
            if not isinstance(raw, dict) or raw.get("kaptCode") or raw.get("phoneConflict"):
                continue
            if raw.get("source") not in ("카카오 장소검색", "네이버 장소검색", "기존 DB 주소 단서"):
                continue
            if raw.get("sido") != sido or raw.get("city") != city:
                continue
            if any(not isinstance(raw.get(k, ""), str) for k in ("name","type","address","roadAddress","jibunAddress")):
                continue
            name = raw.get("name", "").strip()
            base, suffix = self._name_parts(name)
            house_type = raw.get("type", "")
            if len(base)<2 or not (suffix or OFFICE_SUFFIX.search(name)) or (suffix and house_type != suffix):
                continue
            if (not self._names_match(name, name) or self.is_trash_place(name)
                    or BAD_POI.search(name) or OFFICE_REJECT_NAME.search(name)
                    or re.search(r"[\x00-\x1f|;<>]|도서관|예정|홍보관|학원", name)):
                continue
            road, lot = raw.get("roadAddress","").strip(), raw.get("jibunAddress","").strip()
            if any(line.strip() not in (road,lot) for line in raw.get("address","").splitlines() if line.strip()):
                continue
            if road and lot and not self._address_key(lot, sido, city, "jibun"):
                lot = self._complete_partial_lot(road, lot, name, sido, city)
                if not lot:
                    continue
            row = ComplexItem(name=name, city=city, sido=sido, type=house_type, source="기존 DB 주소 단서",
                              roadAddress=road, jibunAddress=lot, address=self.build_dual_address(road,lot))
            if self._row_pair(row):
                result.append(row)
        return result

    def build_region(self, sido: str, sigungu: str, skip_web_phone: bool = False) -> List[ComplexItem]:
        print(f"수집 정책: scan_profile={self.scan_profile}")
        print(
            "  기본 전략: K-apt 우선 → 제한된 카카오 후보 → "
            "주소 한쪽 누락/약한 항목 보강 → 번호 없는/낮은 신뢰도만 전화 보강"
        )

        apt_items = self.fetch_kapt_region(sido, sigungu)
        extra_items = self.collect_extra_complexes(sido, sigungu)

        kapt_count = sum(1 for item in apt_items if (item.kaptCode or "").strip())
        kakao_count = sum(1 for item in extra_items if "카카오" in (item.source or ""))
        naver_count = sum(1 for item in extra_items if "네이버" in (item.source or ""))
        print(
            f"수집원 점검: K-apt {len(apt_items)}개(단지코드 {kapt_count}개) / "
            f"카카오 추가 {kakao_count}개 / 네이버 추가 {naver_count}개"
        )
        if apt_items and kapt_count == 0:
            raise RuntimeError(
                f"{sido} {sigungu}: K-apt 결과가 있지만 단지코드가 없습니다. "
                "응답/변환 오류 가능성이 있어 지역 파일을 저장하지 않습니다."
            )

        # A previous local file can suggest buildings missed by broad map
        # searches. Its scores, aliases, phone numbers and codes are never copied.
        hints = self._legacy_hints(sido, sigungu)
        merged = self.merge_items(apt_items + extra_items + hints)

        normalize_targets = [x for x in merged if self.should_normalize_address_item(x)]
        skip_count = len(merged) - len(normalize_targets)
        print(f"주소 보강 대상: {len(normalize_targets)}개 / 스킵: {skip_count}개 / 전체: {len(merged)}개")

        addressed = []
        target_ids = {id(x) for x in normalize_targets}
        done_addr = 0
        for item in merged:
            if id(item) in target_ids:
                item = self.normalize_item_address(item, sido, sigungu)
                done_addr += 1
                if done_addr % 100 == 0 or done_addr == len(normalize_targets):
                    print(f"  주소 보강 {done_addr}/{len(normalize_targets)}")
                time.sleep(self.address_search_sleep)
            else:
                item = self.mark_existing_address_quality(item)
            addressed.append(item)

        merged = self.merge_items(addressed)

        phone_targets = [x for x in merged if self.should_enrich_phone_item(x)]
        phone_skip_count = len(merged) - len(phone_targets)
        print(f"전화번호 후보 수집 대상: {len(phone_targets)}개 / 스킵: {phone_skip_count}개 / 전체: {len(merged)}개")
        if not self.enrich_strong_phone:
            print("  정책: K-apt 등 강한 번호 보유 단지는 기본 생성에서 추가 전화검색 생략")
        else:
            print("  정책: deep 모드/명시 옵션으로 강한 번호 보유 단지도 추가 전화검색")

        enriched = []
        phone_target_ids = {id(x) for x in phone_targets}
        done_phone = 0
        for item in merged:
            if id(item) in phone_target_ids:
                item = self.enrich_phone(
                    item,
                    skip_web_phone=skip_web_phone,
                    use_kakao=True,
                    use_naver_local=False,
                    use_naver_web=False
                )
                done_phone += 1
                if done_phone % 100 == 0 or done_phone == len(phone_targets):
                    print(f"  전화번호 후보 수집 {done_phone}/{len(phone_targets)}")
            else:
                item = self.finalize_phone_fields(item)
            enriched.append(item)

        final_items = self.merge_items(enriched)
        self.print_watch_summary(sido, sigungu, final_items)
        self.enqueue_naver_candidates(sido, sigungu, final_items)
        return final_items

    def print_watch_summary(self, sido: str, sigungu: str, items: List[ComplexItem]):
        watch_terms = [x for x in self.debug_watch_terms if x]
        if not watch_terms:
            return
        hits = []
        for item in items:
            text = " ".join([item.name or "", item.address or "", item.roadAddress or "", item.jibunAddress or ""])
            if any(term in text for term in watch_terms):
                hits.append(item)

        if hits:
            print(f"  감시어 매칭 항목: {len(hits)}개")
            for item in hits[:20]:
                addr = (item.roadAddress or item.jibunAddress or item.address or "").replace("\n", " / ")
                print(f"    - {item.name} | {addr} | {item.phone or '번호없음'}")
        else:
            print("  감시어 매칭 항목 없음")
            print("  → data/_debug_discovery_지역.jsonl에서 '래미안/화서/클래식' 검색 결과의 탈락 사유를 확인하세요.")

    def _national_list(self):
        # One coherent nation-wide snapshot per execution. Never cache a failed
        # page or share the cache across invocations or API configurations.
        if self._kapt_national is not None:
            return self._kapt_national
        page = 1
        num = 1000
        total = None
        seen, records = set(), []
        print("K-apt 전체 단지 목록 수집 중...")

        # Servers may cap numOfRows below the requested size. Only actual unique
        # rows count towards the snapshot, including cities outside this region.
        while total is None or len(seen) < total:
            params = {
                "serviceKey": self.kapt_key,
                "pageNo": page,
                "numOfRows": num,
            }

            try:
                root = self._kapt_response(KAPT_LIST_URL, params, timeout=60)
                response = root.get("response", root) if isinstance(root, dict) else None
                if not isinstance(response, dict):
                    raise RuntimeError("K-apt 응답에 response 객체가 없습니다")

                header = response.get("header") or {}
                result_code = str(header.get("resultCode") or "").strip()
                if result_code and result_code not in {"00", "0", "0000"}:
                    result_msg = str(header.get("resultMsg") or "응답 오류").strip()
                    raise RuntimeError(f"K-apt API 오류 {result_code}: {result_msg}")

                body = response.get("body")
                if not isinstance(body, dict) or "totalCount" not in body:
                    raise RuntimeError("K-apt 응답에 body.totalCount가 없습니다")
                observed = int(body.get("totalCount") or 0)
                if observed <= 0 or (total is not None and total != observed):
                    raise RuntimeError("K-apt 전체 목록 건수가 비었거나 조회 중 변경됐습니다")
                if int(body.get("pageNo", page)) != page:
                    raise RuntimeError("K-apt 목록 페이지 순서 오류")
                total = observed

                items_raw = body.get("items", [])

                if isinstance(items_raw, dict):
                    items_any = items_raw.get("item", items_raw if "kaptCode" in items_raw else [])
                elif isinstance(items_raw, list):
                    items_any = items_raw
                else:
                    items_any = []

                if isinstance(items_any, dict):
                    items_any = [items_any]

                if not isinstance(items_any, list):
                    raise RuntimeError(f"K-apt items 형식 오류: {type(items_any).__name__}")
                if not items_any or len(seen) + len(items_any) > total:
                    raise RuntimeError("K-apt 전체 건수와 수신 건수가 일치하지 않습니다")
                for obj in items_any:
                    if not isinstance(obj, dict):
                        raise RuntimeError("K-apt 목록 항목 형식 오류")
                    code = str(obj.get("kaptCode") or "").strip()
                    if not code or code in seen:
                        raise RuntimeError("K-apt 단지코드 누락 또는 중복")
                    seen.add(code)
                    records.append((self.address_from_list(obj), obj))
                print(f"  K-apt page {page} 누적 {len(seen)}/{total}")
                page += 1
                if len(seen) < total:
                    time.sleep(0.2)
            except QuotaStop:
                raise
            except Exception as e:
                raise RuntimeError(f"K-apt 전국 목록 조회 중단 / page={page} / {type(e).__name__}") from None

        if not any(len(address.split()) >= 2 for address, _ in records):
            raise RuntimeError("K-apt 목록의 지역 식별 정보를 확인할 수 없습니다.")
        self._kapt_national = records
        return records

    def _kapt_response(self, operation: str, params: dict, timeout: int):
        for attempt in range(2):
            try:
                r = self.kapt_get(operation, params=params, timeout=timeout)
                r.raise_for_status()
                return r.json()
            except OSError as error:
                status = getattr(getattr(error, "response", None), "status_code", 0) or 0
                if attempt or 400 <= status < 500:
                    raise
                time.sleep(0.5)

    def fetch_kapt_region(self, sido: str, sigungu: str) -> List[ComplexItem]:
        results = []
        for address, obj in self._national_list():
            if not self.is_target_address(address, sido, sigungu):
                continue
            code = obj.get("kaptCode")
            if not valid_kapt_code(code) or not (obj.get("kaptName") or obj.get("kaptNm")):
                raise RuntimeError("K-apt 목록의 단지명 또는 단지코드 형식 오류")
            try:
                detail = self.fetch_kapt_detail(code, obj, int(time.time() * 1000), sido, sigungu)
            except Exception:
                # A fresh attempt after an interrupted detail scan rechecks the index.
                self._kapt_national = None
                raise
            results.append(detail)
        print(f"K-apt 결과: {len(results)}개")
        return self.merge_items(results)

    def fetch_kapt_detail(self, kapt_code: str, fallback: dict, now: int, sido: str, sigungu: str) -> ComplexItem:
        if not kapt_code:
            return self.item_from_kapt_list(fallback, now, sido, sigungu)

        try:
            params = {
                "serviceKey": self.kapt_key,
                "kaptCode": kapt_code,
            }
            root = self._kapt_response(KAPT_DETAIL_URL, params, timeout=40)
            response = root.get("response", root)
            header = response.get("header") or {}
            body = response.get("body") or {}
            result_code = str(header.get("resultCode", "00")).strip()
            if result_code in {"03", "3"}:
                return self.item_from_kapt_list(fallback, now, sido, sigungu)
            if result_code not in {"00", "0", "0000"}:
                raise RuntimeError("K-apt 상세 응답 상태 오류")
            item = body.get("item") or body.get("items")
            if isinstance(item, dict) and "item" in item:
                item = item["item"]
            if isinstance(item, list) and len(item) == 1:
                item = item[0]
            if not isinstance(item, dict) or not item:
                raise RuntimeError("K-apt 상세 응답이 비었거나 여러 건입니다")
            if (not valid_kapt_code(kapt_code) or item.get("kaptCode") != kapt_code
                    or fallback.get("kaptCode", kapt_code) != kapt_code):
                return self.item_from_kapt_list(fallback, now, sido, sigungu)
            name = (item.get("kaptName") or item.get("kaptNm") or "").strip()
            expected = fallback.get("kaptName") or fallback.get("kaptNm") or ""
            road = (item.get("doroJuso") or "").strip()
            lot = (item.get("kaptAddr") or "").strip()
            road = self._clean_kapt_address(road, name)
            lot = self._clean_kapt_address(lot, name)
            if not name or not self._names_match(name, expected):
                return self.item_from_kapt_list(fallback, now, sido, sigungu)
            if not (road or lot) or not all(self.is_target_address(a, sido, sigungu) for a in (road, lot) if a):
                return self.item_from_kapt_list(fallback, now, sido, sigungu)
            # Check the list's legal dong and any full list address against the detail.
            # The API may split a district differently across as2/as3/as4.
            listed = self.address_from_list(fallback)
            if listed and not self.is_target_address(listed, sido, sigungu):
                return self.item_from_kapt_list(fallback, now, sido, sigungu)
            if fallback.get("bjdCode") and item.get("bjdCode") and str(fallback["bjdCode"]) != str(item["bjdCode"]):
                return self.item_from_kapt_list(fallback, now, sido, sigungu)
            listed_area = [w for w in listed.split()[2:] if re.fullmatch(r"[가-힣0-9]+(?:구|읍|면)", w)]
            if any(w not in (road + " " + lot).split() for w in listed_area):
                return self.item_from_kapt_list(fallback, now, sido, sigungu)
            listed_road = self._clean_kapt_address((fallback.get("doroJuso") or "").strip(), expected)
            if listed_road and road:
                identity = ComplexItem(name=name, sido=sido, city=sigungu, roadAddress=road, jibunAddress=lot)
                listed_address = self._address_pair(identity, listed_road, "")
                if not listed_address or listed_address[0] != self._address_key(road, sido, sigungu, "road"):
                    return self.item_from_kapt_list(fallback, now, sido, sigungu)
            if lot:
                dongs = [part for part in listed.split()[2:] if re.fullmatch(r"[가-힣0-9]+(?:동|리|가)", part)]
                if dongs and dongs[-1] not in lot.split():
                    return self.item_from_kapt_list(fallback, now, sido, sigungu)
            for key, detail in [("road", road), ("jibun", lot)]:
                listed_key = self._address_key(listed, sido, sigungu, key)
                if listed_key and listed_key != self._address_key(detail, sido, sigungu, key):
                    return self.item_from_kapt_list(fallback, now, sido, sigungu)
            proof_lot = lot
            if road and lot and not self._address_key(lot, sido, sigungu, "jibun"):
                # Retain the original numbered road as the sole phone evidence.
                # A repaired secondary address may help search, not authenticate a phone.
                repaired = self._complete_partial_lot(road, lot, name, sido, sigungu)
                if repaired:
                    lot, proof_lot = repaired, ""
            address = self.build_dual_address(road, lot)
            households = str(item.get("kaptdaCnt") or item.get("hoCnt") or "").split(".")[0]
            out = ComplexItem(
                kaptCode=kapt_code, name=name, type=self.infer_type(item.get("codeAptNm", "")),
                city=sigungu, sido=sido, district=self.extract_district(address), dong=self.extract_dong(lot),
                address=address, roadAddress=road, jibunAddress=lot,
                households=households if households.isdigit() else "",
                source="공공데이터 K-apt", detailUpdatedAt=now, listUpdatedAt=now,
            )
            # JSON integers cannot retain the leading domestic trunk zero.
            # Apply this conversion only to official typed office fields. Never
            # infer an area code from arbitrary digit strings or map results.
            values = [item[k] for k in ("kaptTel", "kaptTelNo") if item.get(k)]
            numbers = {normalize_phone("0" + str(v) if type(v) is int else v) for v in values}
            fax = item.get("kaptFax")
            fax = normalize_phone("0" + str(fax) if type(fax) is int else fax)
            if len(numbers) == 1 and "" not in numbers and fax not in numbers:
                self._accept_proof(out, {
                    "kind": "KAPT", "version": 1, "code": kapt_code, "name": name,
                    "roadAddress": road, "jibunAddress": proof_lot, "observedAt": now,
                    "number": next(iter(numbers))
                })
            elif numbers:
                out.phoneConflict = True
            return self.finalize_phone_fields(out)

        except QuotaStop:
            raise
        except Exception as e:
            # An unavailable official detail must never publish an apparently
            # complete region. The unchanged region is safe to retry.
            raise RuntimeError(f"K-apt 상세 조회 실패 {kapt_code} / {type(e).__name__}") from None

    def item_from_kapt_list(self, obj: dict, now: int, sido: str, sigungu: str) -> ComplexItem:
        address = self.address_from_list(obj)
        return ComplexItem(
            kaptCode=obj.get("kaptCode") or "",
            name=obj.get("kaptName") or obj.get("kaptNm") or "",
            type="아파트",
            city=sigungu,
            sido=sido,
            district=self.extract_district(address),
            dong=self.extract_dong(address),
            address=address,
            source="공공데이터 K-apt",
            verifiedAt="",
            listUpdatedAt=now,
        )

    def local_area_keywords(self, sido: str, sigungu: str) -> List[str]:
        # API 호출량을 통제하면서 실제 누락이 잦은 생활권/신도시/택지지구만 선별한다.
        # 없는 지역은 빈 리스트로 두고 시군구 광역 키워드만 사용한다.
        mapping = {
            ("경기도", "수원시"): ["영통", "광교", "권선", "인계", "정자", "화서", "매탄", "원천", "호매실", "망포"],
            ("경기도", "화성시"): ["동탄", "봉담", "향남", "병점", "남양", "송산", "능동", "반월", "새솔"],
            ("경기도", "오산시"): ["세교", "궐동", "원동", "부산동", "금암동"],
            ("경기도", "용인시"): ["수지", "기흥", "동백", "구성", "죽전", "보정", "흥덕", "역북", "신봉", "성복"],
            ("경기도", "성남시"): ["분당", "판교", "위례", "정자", "서현", "야탑", "수내", "태평", "금광"],
            ("경기도", "고양시"): ["일산", "탄현", "주엽", "화정", "행신", "삼송", "원흥", "덕은", "지축"],
            ("경기도", "남양주시"): ["다산", "별내", "진접", "평내", "호평", "마석", "오남", "화도"],
            ("경기도", "김포시"): ["한강신도시", "구래", "장기", "운양", "마산", "풍무", "사우"],
            ("경기도", "파주시"): ["운정", "교하", "금촌", "문산", "야당", "목동동"],
            ("경기도", "평택시"): ["고덕", "소사벌", "비전", "동삭", "청북", "안중", "서정"],
            ("경기도", "시흥시"): ["배곧", "정왕", "은계", "장현", "능곡", "월곶"],
            ("경기도", "안산시"): ["고잔", "초지", "선부", "사동", "월피", "본오", "원곡"],
            ("경기도", "안양시"): ["평촌", "범계", "관양", "비산", "호계", "박달"],
            ("경기도", "부천시"): ["중동", "상동", "옥길", "범박", "소사", "역곡"],
            ("서울특별시", "강남구"): ["개포", "대치", "도곡", "삼성", "역삼", "압구정", "수서"],
            ("서울특별시", "강동구"): ["고덕", "상일", "명일", "천호", "암사", "둔촌"],
            ("서울특별시", "송파구"): ["잠실", "문정", "장지", "가락", "방이", "오금", "위례"],
            ("인천광역시", "연수구"): ["송도", "동춘", "옥련", "청학"],
            ("인천광역시", "서구"): ["청라", "검단", "검암", "가정", "루원", "마전"],
            ("부산광역시", "해운대구"): ["센텀", "마린시티", "좌동", "반여", "재송"],
            ("대구광역시", "수성구"): ["범어", "만촌", "황금", "지산", "시지"],
            ("세종특별자치시", "세종시"): ["고운동", "아름동", "종촌동", "도담동", "새롬동", "나성동", "다정동", "보람동", "소담동", "반곡동"],
        }
        return mapping.get((sido, sigungu), [])

    def allow_brand_single_search(self, brand: str) -> bool:
        """
        래미안/자이/푸르지오처럼 브랜드 단독 검색이 효과적인 것만 단독 검색한다.
        현대/삼성/LG/SK 같은 너무 일반적인 단어는 매장/상호가 폭증하므로
        지역명/생활권과 조합해서만 검색한다.
        """
        normalized = self.normalize_housing_name(brand)
        too_generic = {
            "현대", "삼성", "대우", "쌍용", "동아", "한신", "한양", "우성", "벽산",
            "극동", "삼익", "삼환", "동부", "대림", "금호", "코오롱", "태영", "성원",
            "청구", "우방", "진흥", "남광", "신성", "서광", "건영", "풍림", "동성",
            "임광", "일성", "동익", "라이프", "미주", "대주", "부영", "효성", "동원",
            "일신", "한일", "대성", "삼부", "선경", "럭키", "LG", "SK", "LH", "린",
            "뷰", "파크", "시티", "타워", "홈", "더원", "더휴", "더샵",
        }
        too_generic_norm = {self.normalize_housing_name(x) for x in too_generic}
        return len(normalized) >= 3 and normalized not in too_generic_norm

    def build_manual_seed_keywords(self, sido: str, sigungu: str) -> List[str]:
        # API 검색 결과 정렬이 흔들려도 검증된 누락 케이스는 반드시 직접 찔러본다.
        # 이건 DB를 수동으로 만들자는 뜻이 아니라, 자동 수집기의 보험장치다.
        seeds = {
            ("경기도", "수원시"): [
                "수원화서래미안클래식",
                "화서동 래미안 클래식",
                "수원시 화서동 래미안",
                "수원시 래미안 클래식",
                "경기 수원시 팔달구 화서동 330-10",
                "경기 수원시 팔달구 수성로232번길 7",
            ],
        }
        return seeds.get((sido, sigungu), [])

    def build_extra_search_keywords(self, sido: str, sigungu: str) -> List[str]:
        """
        전국 안정형 후보확장.

        예전 방식은 생활권 × 전체 브랜드 조합 때문에 수원시 같은 곳에서
        검색어가 수백~수천 개로 폭증했다. 이제 기본 생성은 다음만 수행한다.

        1) 지역 대표 주거 키워드
        2) 주요 생활권 + 주거 키워드
        3) 강한 브랜드 일부만 지역명과 조합
        4) 검증된 수동 seed

        부족한 번호/누락 후보는 앱 즉시검색 또는 네이버 큐/딥스캔에서 보강한다.
        """
        keywords: List[str] = []

        def add(q: str):
            q = re.sub(r"\s+", " ", (q or "").strip())
            if q:
                keywords.append(q)

        # 기본 1회전에서 꼭 필요한 대표 키워드만 사용한다.
        base_terms = [
            "아파트", "아파트 관리사무소",
            "오피스텔", "오피스텔 관리사무소",
            "주상복합", "생활형숙박시설",
        ]

        for prefix in [sigungu, f"{sido} {sigungu}"]:
            for term in base_terms:
                add(f"{prefix} {term}")

        # 단독/조합 검색 효과가 큰 브랜드만 기본 스캔에 포함한다.
        # 현대/삼성/LG/대우 같은 일반명사는 여기서 제외한다.
        strong_brands = [
            "래미안", "자이", "푸르지오", "힐스테이트", "롯데캐슬", "더샵", "아이파크",
            "e편한세상", "이편한세상", "포레나", "위브", "두산위브", "스위첸", "데시앙",
            "베르디움", "풍경채", "해링턴", "파밀리에", "수자인", "호반써밋",
            "호반베르디움", "우미린", "센트레빌", "KCC스위첸", "한라비발디",
            "금강펜테리움", "서희스타힐스", "중흥S클래스", "반도유보라", "한화포레나",
        ]

        for brand in strong_brands:
            add(f"{sigungu} {brand}")
            # deep 모드에서만 시도까지 붙인 중복성 검색을 추가한다.
            if self.scan_profile == "deep":
                add(f"{sido} {sigungu} {brand}")
                if self.allow_brand_single_search(brand):
                    add(brand)

        # 생활권은 브랜드와 곱하지 않는다. 생활권 × 브랜드가 전국 수집 폭발의 원인이다.
        for area in self.local_area_keywords(sido, sigungu):
            add(f"{sigungu} {area} 아파트")
            add(f"{sigungu} {area} 오피스텔")
            add(f"{sigungu} {area} 주상복합")
            if self.scan_profile == "deep":
                add(f"{sigungu} {area} 관리사무소")

        for seed in self.build_manual_seed_keywords(sido, sigungu):
            add(seed)

        deduped = list(dict.fromkeys(keywords))
        if len(deduped) > self.max_extra_keywords:
            print(f"  추가 후보 검색어 제한: {len(deduped)}개 → {self.max_extra_keywords}개")
            deduped = deduped[:self.max_extra_keywords]
        return deduped

    def collect_extra_complexes(self, sido: str, sigungu: str) -> List[ComplexItem]:
        print("지도/검색 기반 추가 후보 수집 중...")

        keywords = self.build_extra_search_keywords(sido, sigungu)
        self.print_debug_hint(sido, sigungu)
        print(
            f"  스캔모드={self.scan_profile} / 추가 후보 검색어={len(keywords)}개 "
            f"/ 후보상한={self.max_extra_candidates}개"
        )

        results: List[ComplexItem] = []
        seen_merge_keys = set()

        for idx, kw in enumerate(list(dict.fromkeys(keywords)), start=1):
            found = self.kakao_places(kw, sido, sigungu)
            for item in found:
                key = self.make_merge_key(item)
                if key in seen_merge_keys:
                    continue
                seen_merge_keys.add(key)
                results.append(item)

            if idx % 20 == 0 or idx == len(keywords):
                print(f"  추가 후보 검색 {idx}/{len(keywords)} · 누적 {len(results)}개")

            if self.max_extra_candidates > 0 and len(results) >= self.max_extra_candidates:
                print(f"  추가 후보 상한 도달: {len(results)}개 → 후보검색 조기 종료")
                break

            time.sleep(self.place_search_sleep)

            # 기본 자동 생성에서는 네이버를 쓰지 않는다.
            if self.use_naver_during_generation and self.scan_profile == "deep":
                results.extend(self.naver_local_places(kw, sido, sigungu))
                time.sleep(self.place_search_sleep)

        results = self.merge_items(results)
        if self.max_extra_candidates > 0 and len(results) > self.max_extra_candidates:
            results = results[:self.max_extra_candidates]
        print(f"추가 후보 결과: {len(results)}개")
        return results

    # 기존 이름으로 호출해도 동작하도록 별칭 유지
    def collect_officetels(self, sido: str, sigungu: str) -> List[ComplexItem]:
        return self.collect_extra_complexes(sido, sigungu)

    def normalize_housing_name(self, text: str) -> str:
        text = clean_html(text or "")
        text = text.upper()
        text = text.replace("Ｅ", "E")
        text = text.replace("Ⅱ", "2").replace("Ⅲ", "3").replace("Ⅳ", "4")
        text = text.replace("（", "(").replace("）", ")")
        text = re.sub(r"[\s\-_.·,()/\[\]{}'\"+]+", "", text)
        return text

    def infer_place_type(self, text: str) -> str:
        text = text or ""
        if "생활형숙박시설" in text:
            return "생활형숙박시설"
        if "오피스텔" in text:
            return "오피스텔"
        if "주상복합" in text:
            return "주상복합"
        if "도시형생활주택" in text:
            return "도시형생활주택"
        if "연립" in text or "빌라형" in text or "빌라" in text:
            return "연립/빌라형"
        if "레지던스" in text:
            return "레지던스"
        return "아파트"

    def housing_name_score(self, text: str) -> int:
        raw = text or ""
        n = self.normalize_housing_name(raw)
        score = 0

        strong_words = [
            "아파트", "오피스텔", "주상복합", "생활형숙박시설", "도시형생활주택",
            "공동주택", "관리사무소", "관리사무실", "관리실", "관리단",
            "입주자대표회의", "생활지원센터",
        ]
        for word in strong_words:
            if word in raw:
                score += 80

        suffix_hits = 0
        for word in HOUSING_NAME_KEYWORDS:
            w = self.normalize_housing_name(word)
            if w and w in n:
                suffix_hits += 1

        # 브랜드명은 강력한 수집 근거다.
        # 단, LG/SK/현대/삼성 같은 일반 상호는 통신매장/자동차/상가가 폭증하므로
        # 단독으로는 점수를 주지 않고 주거 꼬리표가 같이 있을 때만 인정한다.
        generic_brand_norm = {
            self.normalize_housing_name(x)
            for x in ["현대", "삼성", "대우", "쌍용", "동아", "한신", "한양", "우성", "벽산",
                      "극동", "삼익", "삼환", "동부", "대림", "금호", "코오롱", "태영", "성원",
                      "청구", "우방", "진흥", "남광", "신성", "서광", "건영", "풍림", "동성",
                      "임광", "일성", "동익", "라이프", "미주", "대주", "부영", "효성", "동원",
                      "일신", "한일", "대성", "삼부", "선경", "럭키", "LG", "SK", "LH", "린"]
        }

        for brand in FORCE_HOUSING_BRANDS:
            b = self.normalize_housing_name(brand)
            if not b or b not in n:
                continue
            if b in generic_brand_norm and suffix_hits == 0 and not any(w in raw for w in strong_words):
                continue
            score += 95
            break

        if suffix_hits:
            score += 45 + min(40, suffix_hits * 8)

        if re.search(r"[가-힣]+(동|읍|면|역|시|구)", raw) and suffix_hits:
            score += 15

        return min(score, 100)

    def is_complex_candidate_text(self, text: str) -> bool:
        if not text:
            return False

        raw = text or ""

        # 명백한 비주거 업종은 후보 점수 계산 전에 차단.
        if self.is_trash_place(raw):
            return False

        return self.housing_name_score(raw) >= 70


    def kakao_places(self, keyword: str, sido: str, sigungu: str) -> List[ComplexItem]:
        out = []
        total_docs = 0
        accepted_count = 0
        debug_keyword = self.should_debug_keyword(keyword)
        seen_place_keys = set()

        keyword = re.sub(r"\s+", " ", (keyword or "").strip())
        if not keyword:
            return out

        if self.is_address_like_keyword(keyword):
            self.log_discovery_event(
                sido, sigungu, "카카오", keyword, 0,
                status="SKIPPED", reason="주소형키워드는 keyword 장소검색 스킵"
            )
            return out

        for page in range(1, max(1, self.max_kakao_place_pages) + 1):
            param_variants = self.kakao_keyword_param_variants(keyword, sido, sigungu, page=page, size=10)
            page_had_docs = False

            for params in param_variants:
                try:
                    r = self.kakao_get(
                        KAKAO_KEYWORD_URL,
                        headers=self.kakao_headers,
                        params=params,
                        timeout=20,
                    )

                    if r.status_code == 400:
                        self.log_discovery_event(
                            sido, sigungu, "카카오", keyword, page,
                            status="ERROR", reason="400_BAD_REQUEST_SKIPPED", params=params
                        )
                        if debug_keyword:
                            print(f"  카카오 400 스킵: '{keyword}' params={params}")
                        continue

                    r.raise_for_status()
                    docs = r.json().get("documents", [])

                    if not docs:
                        self.log_discovery_event(
                            sido, sigungu, "카카오", keyword, page,
                            status="NO_DOCS", reason="카카오 결과 없음", params=params
                        )
                        continue

                    page_had_docs = True
                    total_docs += len(docs)

                    for rank, p in enumerate(docs, start=1):
                        name = p.get("place_name", "").strip()
                        road = (p.get("road_address_name") or "").strip()
                        jibun = (p.get("address_name") or "").strip()
                        address = road or jibun
                        category = (p.get("category_name") or "").strip()
                        phone = normalize_phone(p.get("phone") or "")

                        place_key = (
                            name, road, jibun, phone, category,
                        )
                        if place_key in seen_place_keys:
                            continue
                        seen_place_keys.add(place_key)

                        candidate_text = f"{name} {category} {address}"
                        score = self.housing_name_score(candidate_text)

                        strong_kakao_housing = (
                            ("주거시설" in category or "아파트" in category or "오피스텔" in category or "주상복합" in category)
                            and self.is_target_address(address, sido, sigungu)
                        )

                        status = "REJECTED"
                        reason = ""
                        if not self.is_target_address(address, sido, sigungu):
                            reason = "지역불일치"
                        elif self.is_trash_place(name) or BAD_POI.search(name) or OFFICE_REJECT_NAME.search(name):
                            reason = "비주거업종필터"
                        elif score < 70 and not strong_kakao_housing:
                            reason = f"주거후보점수부족:{score}"
                        else:
                            status = "ACCEPTED"
                            reason = "카카오주거카테고리강제통과" if strong_kakao_housing else "주거후보통과"

                        self.log_discovery_event(
                            sido=sido,
                            sigungu=sigungu,
                            provider="카카오",
                            keyword=keyword,
                            page=page,
                            status=status,
                            name=name,
                            category=category,
                            road=road,
                            jibun=jibun,
                            phone=phone,
                            reason=f"rank={rank};{reason};x={params.get('x','')};y={params.get('y','')};radius={params.get('radius','')}",
                            score=score,
                            params=params,
                        )

                        if status != "ACCEPTED":
                            continue

                        item = ComplexItem(
                            name=name,
                            type=self.infer_place_type(candidate_text),
                            city=sigungu,
                            sido=sido,
                            district=self.extract_district(address),
                            dong=self.extract_dong(address),
                            address=self.build_dual_address(road, jibun, address),
                            roadAddress=road,
                            jibunAddress=jibun,
                            source="카카오 장소검색",
                            addressQuality="ROAD_AND_JIBUN" if road and jibun else ("ROAD_ONLY" if road else ("JIBUN_ONLY" if jibun else "RAW")),
                        )
                        item.sharedKey = self.make_shared_key(item)
                        self._accept_proof(item, self._poi_proof("KAKAO", p))
                        out.append(item)
                        accepted_count += 1

                    time.sleep(0.08)

                except QuotaStop:
                    raise
                except Exception as e:
                    self.log_discovery_event(
                        sido, sigungu, "카카오", keyword, page,
                        status="ERROR", reason=str(e), params=params
                    )
                    if debug_keyword:
                        print(f"  카카오 실패 {keyword}: {e}")
                    continue

            if not page_had_docs:
                break

        if debug_keyword or accepted_count > 0:
            print(f"  카카오 후보검색: '{keyword}' 결과 {total_docs}개 / 채택 {accepted_count}개")
        return out

    def naver_local_places(self, keyword: str, sido: str, sigungu: str) -> List[ComplexItem]:
        out = []
        total_docs = 0
        accepted_count = 0
        debug_keyword = self.should_debug_keyword(keyword)
        try:
            r = self.naver_get(
                NAVER_LOCAL_URL,
                headers=self.naver_headers,
                params={"query": keyword, "display": 5, "start": 1},
                timeout=20,
            )
            r.raise_for_status()
            items = r.json().get("items", [])
            total_docs = len(items)
            for rank, p in enumerate(items, start=1):
                name = clean_html(p.get("title", ""))
                road = (p.get("roadAddress") or "").strip()
                jibun = (p.get("address") or "").strip()
                address = road or jibun
                category = p.get("category") or ""
                phone = normalize_phone(p.get("telephone") or "")
                candidate_text = f"{name} {category} {address}"
                score = self.housing_name_score(candidate_text)

                status = "REJECTED"
                reason = ""
                if not self.is_target_address(address, sido, sigungu):
                    reason = "지역불일치"
                elif self.is_trash_place(name) or BAD_POI.search(name) or OFFICE_REJECT_NAME.search(name):
                    reason = "비주거업종필터"
                elif score < 70:
                    reason = f"주거후보점수부족:{score}"
                else:
                    status = "ACCEPTED"
                    reason = "주거후보통과"

                self.log_discovery_event(
                    sido=sido,
                    sigungu=sigungu,
                    provider="네이버Local",
                    keyword=keyword,
                    page=1,
                    status=status,
                    name=name,
                    category=category,
                    road=road,
                    jibun=jibun,
                    phone=phone,
                    reason=f"rank={rank};{reason}",
                    score=score,
                    params={"query": keyword, "display": 5, "start": 1},
                )

                if status != "ACCEPTED":
                    continue

                item = ComplexItem(
                    name=name,
                    type=self.infer_place_type(candidate_text),
                    city=sigungu,
                    sido=sido,
                    district=self.extract_district(address),
                    dong=self.extract_dong(address),
                    address=self.build_dual_address(road, jibun, address),
                    roadAddress=road,
                    jibunAddress=jibun,
                    source="네이버 장소검색",
                    addressQuality="ROAD_AND_JIBUN" if road and jibun else ("ROAD_ONLY" if road else ("JIBUN_ONLY" if jibun else "RAW")),
                )
                self._accept_proof(item, self._poi_proof("NAVER", p))
                out.append(item)
                accepted_count += 1
        except QuotaStop:
            raise
        except Exception as e:
            print(f"  네이버 Local 실패 {keyword}: {e}")
            self.log_discovery_event(
                sido, sigungu, "네이버Local", keyword, 1,
                status="ERROR", reason=str(e), params={"query": keyword, "display": 5, "start": 1}
            )

        if debug_keyword or accepted_count > 0:
            print(f"  네이버 후보검색: '{keyword}' 결과 {total_docs}개 / 채택 {accepted_count}개")
        return out

    def _poi_proof(self, kind: str, obj: dict):
        kakao = kind == "KAKAO"
        return {
            "version": 1, "kind": kind,
            "code": str(obj.get("id") or "") if kakao else "",
            "name": clean_html(obj.get("place_name" if kakao else "title") or ""),
            "roadAddress": (obj.get("road_address_name" if kakao else "roadAddress") or "").strip(),
            "jibunAddress": (obj.get("address_name" if kakao else "address") or "").strip(),
            "number": normalize_phone(obj.get("phone" if kakao else "telephone")),
            "observedAt": int(time.time() * 1000),
            "category": obj.get("category_name" if kakao else "category") or "",
        }

    def _lookup_pois(self, kind: str, query: str):
        cache_key = (kind, query)
        if cache_key in self.poi_cache:
            return self.poi_cache[cache_key]
        try:
            if kind == "KAKAO":
                # Read bounded continuations as one result. Never publish a number
                # from a partial, repeating or explicitly truncated response.
                data, snapshots = [], set()
                for page in range(1, 4):
                    response = self.kakao_get(KAKAO_KEYWORD_URL, headers=self.kakao_headers,
                                              params={"query": query, "page": page, "size": 15}, timeout=20)
                    response.raise_for_status()
                    payload = response.json()
                    batch = payload.get("documents") or []
                    meta = payload.get("meta") or {}
                    if not isinstance(batch, list) or not batch:
                        return []
                    fingerprint = json.dumps(batch, sort_keys=True, ensure_ascii=False)
                    if fingerprint in snapshots:
                        return []
                    snapshots.add(fingerprint)
                    data.extend(batch)
                    if meta.get("is_end", True):
                        if int(meta.get("total_count", len(data))) != len(data):
                            return []
                        break
                else:
                    return []
            else:
                response = self.naver_get(NAVER_LOCAL_URL, headers=self.naver_headers,
                                          params={"query": query, "display": 5, "start": 1}, timeout=20)
                response.raise_for_status()
                payload = response.json()
                data = payload.get("items", [])
                if int(payload.get("total", len(data))) != len(data):
                    return []
            records = [self._poi_proof(kind, p) for p in data if isinstance(p, dict)]
            self.poi_cache[cache_key] = records
            return records
        except QuotaStop:
            raise
        except Exception as exc:
            print(f"  {kind} 구조화된 관리사무소 조회 실패: {type(exc).__name__}")
            return []

    def enrich_phone(self, item: ComplexItem, skip_web_phone: bool = False, use_kakao: bool = True,
                     use_naver_local: bool = False, use_naver_web: bool = False) -> ComplexItem:
        """Accept only explicit management offices in one structured record.

        The historic web flags remain accepted by queue callers. Neither grants
        permission to convert snippets, search HTML or a general POI into a phone.
        """
        self.finalize_phone_fields(item)
        if not self.should_enrich_phone_item(item):
            return item
        base = OFFICE_SUFFIX.sub("", item.name.strip()).strip()
        if not base or BAD_POI.search(base) or OFFICE_REJECT_NAME.search(base) or self.is_trash_place(base):
            return item
        # Try both title variants for properties whose official listing uses 관리실.
        queries = [f"{item.city} {base} 관리사무소", f"{item.city} {base} 관리실"]
        for kind, enabled in (("KAKAO", use_kakao), ("NAVER", use_naver_local)):
            if not enabled:
                continue
            office_queries = list(queries)
            if kind == "KAKAO":
                location = item.roadAddress or item.jibunAddress
                if location:
                    office_queries.append(f"{location} {base} 관리사무소")
            for i, query in enumerate(office_queries):
                if i >= len(queries) and item.phone:
                    break
                for proof in self._lookup_pois(kind, query):
                    self._accept_proof(item, proof)
                    if item.phoneConflict:
                        return item
                time.sleep(self.phone_enrich_sleep)
        return self.finalize_phone_fields(item)

    def _should_score_merge(self, old: ComplexItem, item: ComplexItem) -> bool:
        if old.kaptCode and item.kaptCode and old.kaptCode != item.kaptCode:
            return False
        return bool(old.sido == item.sido and old.city == item.city
                    and old.type == item.type and self._names_match(old.name, item.name)
                    and self._row_pair(item)
                    and self._pairs_match(self._row_pair(old), self._address_pair(old, item.roadAddress, item.jibunAddress)))

    def _merge_item_into(self, old: ComplexItem, item: ComplexItem) -> ComplexItem:
        if not self._should_score_merge(old, item):
            return old
        if not old.kaptCode and item.kaptCode:
            old, item = item, old
        old.phoneConflict = old.phoneConflict or item.phoneConflict
        self._accept_proof(old, item.phoneProof)
        # Never overwrite a K-apt address, even if a more complete row was retrieved.
        for row in (old, item):
            alias = {"name": row.name, "source": row.source}
            if alias not in old.aliases:
                old.aliases.append(alias)
        old.sharedKey = self.make_shared_key(old)
        return self.finalize_phone_fields(old)

    def merge_items(self, items: List[ComplexItem]) -> List[ComplexItem]:
        merged = []
        by_key = {}
        for item in sorted((x for x in items if x), key=lambda x: (not x.kaptCode, not (x.roadAddress and x.jibunAddress))):
            self.mark_existing_address_quality(item)
            keys = [(self._name_parts(item.name)[0], key) for key in self._row_pair(item) if key]
            possible = {idx for key in keys for idx in by_key.get(key, [])}
            matches = [idx for idx in possible if self._should_score_merge(merged[idx], item)]
            if len(matches) == 1:
                idx = matches[0]
                merged[idx] = self._merge_item_into(merged[idx], item)
                continue
            if len(matches) > 1:
                # A weak single-address row may not bridge two different identities.
                item.phoneConflict = True
                self.finalize_phone_fields(item)
            for key in keys:
                by_key.setdefault(key, []).append(len(merged))
            merged.append(item)
        self._quarantine_conflicts(merged)
        return merged

    def _quarantine_conflicts(self, rows):
        # An independently keyed official record outranks a reused map number.
        # Equal-strength disagreements suppress both, never choose by frequency.
        by_number, by_identity = {}, {}
        for idx, row in enumerate(rows):
            if row.phone:
                by_number.setdefault(row.phone, []).append(idx)
                for address in self._row_pair(row):
                    if address:
                        by_identity.setdefault((self._name_parts(row.name)[0], address), []).append(idx)
        blocked = set()
        for ids in by_number.values():
            if len(ids) < 2:
                continue
            official = [i for i in ids if rows[i].phoneProof["kind"] == "KAPT"]
            blocked.update(set(ids) - set(official) if len(official) == 1 else ids)
        for ids in by_identity.values():
            if len({rows[i].phone for i in ids}) > 1:
                blocked.update(ids)
        for i in blocked:
            rows[i].phoneConflict = True
            self.finalize_phone_fields(rows[i])

    def write_region_file(self, sido: str, sigungu: str, items: List[ComplexItem]) -> Path:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        slug = region_slug(sido, sigungu)
        path = DATA_DIR / f"{slug}.json"

        safe_items = [x for x in items if x.name.strip() and self.item_belongs_to_region(x, sido, sigungu)]
        if not safe_items:
            raise ValueError("정상 지역 항목이 없어 기존 파일을 유지합니다.")
        removed = len(items) - len(safe_items)
        if removed > 0:
            print(f"  지역 불일치 항목 제거: {removed}개")

        codes = set()
        for item in safe_items:
            item.sido, item.city = sido, sigungu
            if item.kaptCode != "" and not valid_kapt_code(item.kaptCode):
                raise ValueError("K-apt 단지코드가 잘못되어 지역 파일을 유지합니다.")
            self.mark_existing_address_quality(item)
            if item.kaptCode:
                if item.kaptCode in codes:
                    raise ValueError(f"K-apt 단지코드 충돌: {item.kaptCode}")
                codes.add(item.kaptCode)
        self._quarantine_conflicts(safe_items)

        safe_items.sort(key=lambda x: (self.normalize_for_key(x.dong), self.normalize_for_key(x.name)))

        # Keep versions monotone even when applying a correction in the same second.
        version = int(time.time())
        if path.exists():
            try:
                old = json.loads(path.read_text(encoding="utf-8"))
                version = max(version, int(old.get("version") or 0) + 1)
            except (ValueError, AttributeError, TypeError):
                old = {}
            if not codes and any(isinstance(x, dict) and x.get("kaptCode") for x in old.get("items", [])):
                raise ValueError("기존 지역의 K-apt 단지 전체가 누락돼 이전 파일을 유지합니다.")
        root = {
            "version": version,
            "updatedAt": now_text(),
            "sido": sido,
            "sigungu": sigungu,
            "count": len(safe_items),
            "items": [self.item_to_dict(x) for x in safe_items],
            "generatedAt": int(time.time() * 1000),
            "phonePolicy": 1,
        }

        atomic_json(path, root)
        return path

    def is_target_address(self, address: str, sido: str, sigungu: str) -> bool:
        if not address or not sido or not sigungu:
            return False
        words = address.strip().removeprefix("대한민국 ").split()
        if len(words) < 2 or self.normalize_sido_name(words[0]) != sido:
            return False
        if sido == "세종특별자치시":
            return sigungu == "세종시"
        return words[1] == sigungu

    def item_belongs_to_region(self, item: ComplexItem, sido: str, sigungu: str) -> bool:
        if (item.sido and self.normalize_sido_name(item.sido) != sido) or (item.city and item.city != sigungu):
            return False
        lines = [x.strip() for text in [item.address, item.roadAddress, item.jibunAddress]
                 for x in (text or "").splitlines() if x.strip()]
        return bool(lines and all(self.is_target_address(x, sido, sigungu) for x in lines))

    def is_trash_place(self, text: str) -> bool:
        # 누락 방지가 중요해도, 일반 매장/음식점/정비소가 반복 검색으로 100점이 되는 건 막아야 한다.
        # 단지명/관리소 탐색에 섞일 수 있는 '분양', '모델하우스', '부동산' 일반 단어는 여기서 막지 않는다.
        trash = [
            "호텔", "모텔", "펜션", "게스트하우스", "고시원", "원룸텔", "리빙텔",
            "인테리어", "청소", "이사", "도배", "장판", "누수", "설비",
            "철거", "리모델링", "세탁", "방역", "부동산중개", "공인중개사사무소",

            # 실제로 DB에 섞인 유형
            "김밥", "분식", "치킨", "피자", "중국집", "짜장", "족발", "보쌈",
            "카페", "커피", "베이커리", "빵집", "편의점", "마트", "슈퍼",
            "약국", "병원", "의원", "한의원", "미용실", "네일", "피부관리",
            "노래방", "pc방", "PC방", "당구장", "스크린골프",

            # 통신/매장/정비/자동차
            "LG유플러스", "유플러스", "SK텔레콤", "T월드", "KT플라자", "KT대리점",
            "휴대폰", "핸드폰", "대리점", "직영점", "판매점",
            "자동차공업사", "공업사", "카센터", "정비소", "타이어", "세차", "렌트카",
        ]
        # "스마트시티" contains the two syllables 마트 but is not a store.
        checked = (text or "").replace("스마트", "")
        return any(x in checked for x in trash)

    def address_from_list(self, obj: dict) -> str:
        values = []
        for k in ["as1", "as2", "as3", "as4"]:
            value = str(obj.get(k, "")).strip()
            if value and value.lower() not in ("none", "null"):
                if k == "as2" and values:
                    # Only split a compact district behind an exact known city.
                    for city in REGION_MAP.get(self.normalize_sido_name(values[0]), ()):
                        if city.endswith("시") and value.startswith(city) and re.fullmatch(r"[가-힣0-9]+구", value[len(city):]):
                            value = city + " " + value[len(city):]
                            break
                values.append(value)
        structured = str(obj.get("doroJuso") or obj.get("kaptAddr") or "").strip()
        if not values:
            return structured
        if len(values) == 1 and structured and self.normalize_sido_name(values[0]) == self.normalize_sido_name(structured.split()[0]):
            return structured
        return " ".join(values)

    def infer_type(self, type_text: str) -> str:
        if "생활형숙박시설" in (type_text or ""):
            return "생활형숙박시설"
        if "오피스텔" in (type_text or ""):
            return "오피스텔"
        if "주상복합" in (type_text or ""):
            return "주상복합"
        return "아파트"

    def extract_sigungu(self, text: str) -> str:
        for cities in REGION_MAP.values():
            for city in cities:
                if city.replace("세종시", "세종") in (text or ""):
                    return city
        return ""

    def extract_district(self, text: str) -> str:
        m = re.search(r"([가-힣0-9]+구)", text or "")
        return m.group(1) if m else ""

    def extract_dong(self, text: str) -> str:
        m = re.search(r"([가-힣0-9]+동|[가-힣0-9]+읍|[가-힣0-9]+면)", text or "")
        return m.group(1) if m else ""


def now_text() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def all_regions_ordered() -> List[Tuple[str, str]]:
    ordered_sidos = ["경기도"] + [sido for sido in REGION_MAP.keys() if sido != "경기도"]
    return [
        (sido, city)
        for sido in ordered_sidos
        for city in REGION_MAP.get(sido, [])
    ]


def resolve_region_group(group_name: str) -> List[Tuple[str, str]]:
    group_name = (group_name or "all").strip().lower()

    if group_name in ("today", "all", "full", "전국"):
        return all_regions_ordered()

    if group_name in ("missing", "retry", "missing_retry"):
        missing = []
        dummy_config = load_config()
        gen = AptFinderGenerator(dummy_config)
        for sido, sigungu in all_regions_ordered():
            count = gen.region_file_count(gen.region_output_path(sido, sigungu))
            if count < 1:
                missing.append((sido, sigungu))
        return missing

    idx = int(group_name)
    targets = REGION_GROUPS.get(idx, [])

    if targets == ["MISSING_RETRY"]:
        missing = []
        dummy_config = load_config()
        gen = AptFinderGenerator(dummy_config)
        for sido, sigungu in all_regions_ordered():
            count = gen.region_file_count(gen.region_output_path(sido, sigungu))
            if count < 1:
                missing.append((sido, sigungu))
        return missing

    return [
        (sido, city)
        for sido in targets
        for city in REGION_MAP.get(sido, [])
    ]


def resolve_regions(args) -> List[Tuple[str, str]]:
    if getattr(args, "region_group", None):
        return resolve_region_group(args.region_group)
    if args.all:
        return all_regions_ordered()
    if args.region:
        return [parse_region_arg(args.region)]
    if args.sido:
        if args.sido not in REGION_MAP:
            raise SystemExit(f"알 수 없는 시도: {args.sido}")
        return [(args.sido, city) for city in REGION_MAP[args.sido]]
    return [("경기도", "성남시")]


def main():
    parser = argparse.ArgumentParser()

    parser.add_argument("--refresh-priority", action="store_true",
                        help="수원시·오산시·화성시를 순서대로 강제 갱신하고 전국 이어하기 상태를 유지")
    parser.add_argument("--region", help='특정 지역만 생성. 예: "경기도|성남시"')
    parser.add_argument("--sido", help='시도 전체 생성. 예: "경기도"')
    parser.add_argument("--all", action="store_true", help="전국 전체 생성")

    parser.add_argument(
        "--skip-web-phone",
        action="store_true",
        help="이전 실행 옵션 호환용. 웹 본문 번호 추출은 항상 차단"
    )

    parser.add_argument(
        "--force",
        action="store_true",
        help="기존 JSON이 있어도 강제로 다시 생성"
    )

    parser.add_argument(
        "--min-count",
        type=int,
        default=1,
        help="이 개수 이상 들어있는 지역 JSON은 정상으로 보고 건너뜀"
    )

    parser.add_argument(
        "--audit",
        action="store_true",
        help="생성하지 않고 현재 output/data 누락 상태만 점검"
    )

    parser.add_argument(
        "--region-group",
        help="자동 생성. today/all은 전국 전체를 순서대로 처리하고, 한도 도달 시 다음 실행에서 이어서 처리"
    )

    parser.add_argument(
        "--resume",
        action="store_true",
        help="이전 중단 지점부터 이어서 실행"
    )

    parser.add_argument(
        "--max-kakao",
        type=int,
        default=env_int("KAKAO_DAILY_QUOTA", 100000) - env_int("KAKAO_RESERVED_FOR_APP", 500),
        help="카카오 호출 보호 상한"
    )

    parser.add_argument(
        "--max-naver",
        type=int,
        default=max(0, env_int("NAVER_DAILY_QUOTA", 25000) - env_int("NAVER_RESERVED_FOR_APP", 1000)),
        help="네이버 호출 보호 상한"
    )

    parser.add_argument(
        "--max-kapt",
        type=int,
        default=999999999,
        help="K-apt 호출 보호 상한"
    )

    parser.add_argument(
        "--max-runtime-minutes",
        type=int,
        default=330,
        help="GitHub Actions 강제 종료 전 안전정지 시간(분). 기본 330분"
    )

    parser.add_argument(
        "--use-naver-during-generation",
        action="store_true",
        help="기본 생성 중에도 네이버를 사용. 기본값은 사용 안 함. 네이버는 큐 보강에서만 처리 권장"
    )

    parser.add_argument(
        "--naver-queue-only",
        action="store_true",
        help="지역 생성 없이 data/_naver_queue.json 대기 항목만 네이버로 보강"
    )

    parser.add_argument(
        "--max-naver-queue-items",
        type=int,
        default=999999999,
        help="이번 실행에서 네이버 큐를 최대 몇 항목 처리할지 제한"
    )

    parser.add_argument(
        "--naver-queue-mode",
        choices=["fast", "deep", "all"],
        default="fast",
        help="모든 모드에서 네이버 지역검색의 관리사무소 항목만 사용"
    )


    parser.add_argument(
        "--build-repair-queue",
        action="store_true",
        help="기존 data/*.json을 스캔해서 주소/전화번호 보강 큐(data/_repair_queue.json)를 생성/갱신"
    )

    parser.add_argument(
        "--repair-queue-only",
        action="store_true",
        help="지역 생성 없이 data/_repair_queue.json 보강 큐만 처리"
    )

    parser.add_argument(
        "--max-repair-items",
        type=int,
        default=300,
        help="이번 실행에서 보강 큐를 최대 몇 항목 처리할지 제한"
    )

    parser.add_argument(
        "--max-repair-per-region",
        type=int,
        default=80,
        help="이번 실행에서 한 지역당 보강 큐를 최대 몇 항목 처리할지 제한"
    )

    parser.add_argument(
        "--build-verify-queue",
        action="store_true",
        help="K-apt 단독번호 단지를 data/_verify_queue.json 검증 큐로 생성/갱신"
    )

    parser.add_argument(
        "--verify-queue-only",
        action="store_true",
        help="지역 생성 없이 data/_verify_queue.json K-apt 단독번호 검증 큐만 처리"
    )

    parser.add_argument(
        "--max-verify-items",
        type=int,
        default=500,
        help="이번 실행에서 K-apt 단독번호 검증 큐를 최대 몇 항목 처리할지 제한"
    )

    parser.add_argument(
        "--max-verify-per-region",
        type=int,
        default=60,
        help="이번 실행에서 한 지역당 K-apt 단독번호 검증 큐를 최대 몇 항목 처리할지 제한"
    )

    parser.add_argument(
        "--debug-discovery",
        action="store_true",
        help="카카오/네이버 후보 수집의 채택/탈락 사유를 data/_debug_discovery_지역.jsonl에 저장"
    )

    parser.add_argument(
        "--debug-watch",
        default="",
        help="진단 로그를 남길 감시어. 쉼표로 구분. 예: 래미안,화서,클래식"
    )

    args = parser.parse_args()
    if args.refresh_priority and any((args.region, args.sido, args.all, args.region_group, args.resume,
                                      args.audit, args.build_repair_queue, args.repair_queue_only,
                                      args.build_verify_queue, args.verify_queue_only, args.naver_queue_only)):
        parser.error("--refresh-priority는 다른 지역 선택, 이어하기 또는 큐 작업과 함께 사용할 수 없습니다.")

    config = load_config()
    regions = resolve_regions(args)

    limiter = ApiCallLimiter(
        max_kakao=args.max_kakao,
        max_naver=args.max_naver,
        max_kapt=args.max_kapt,
    )

    gen = AptFinderGenerator(
        config,
        limiter=limiter,
        max_runtime_minutes=args.max_runtime_minutes,
        use_naver_during_generation=args.use_naver_during_generation,
        debug_discovery=args.debug_discovery,
        debug_watch=args.debug_watch,
    )

    print(f"SCAN_PROFILE={gen.scan_profile}")
    print(f"KAKAO_LIMIT={args.max_kakao} / NAVER_LIMIT={args.max_naver} / KAPT_LIMIT={args.max_kapt}")
    print(f"MAX_EXTRA_KEYWORDS={gen.max_extra_keywords} / MAX_EXTRA_CANDIDATES={gen.max_extra_candidates} / KAKAO_PLACE_PAGES={gen.max_kakao_place_pages}")

    if args.refresh_priority:
        gen.refresh_priority(skip_web_phone=args.skip_web_phone)
        return

    if args.audit:
        gen.audit_output(regions, min_count=args.min_count)
        gen.rebuild_metadata_from_output(review=False)
        return

    gen.max_naver_queue_items = args.max_naver_queue_items

    if args.build_repair_queue:
        gen.build_repair_queue_from_files()
        if not args.repair_queue_only:
            return

    if args.repair_queue_only:
        gen.process_repair_queue(
            max_items=args.max_repair_items,
            max_per_region=args.max_repair_per_region,
        )
        return

    if args.build_verify_queue:
        gen.build_verify_queue_from_files()
        if not args.verify_queue_only:
            return

    if args.verify_queue_only:
        gen.process_verify_queue(
            max_items=args.max_verify_items,
            max_per_region=args.max_verify_per_region,
        )
        return

    if args.naver_queue_only:
        gen.process_naver_queue(max_items=args.max_naver_queue_items, mode=args.naver_queue_mode)
        return

    gen.run_regions(
        regions,
        skip_web_phone=args.skip_web_phone,
        force=args.force,
        min_count=args.min_count,
        resume=args.resume,
        group_key=args.region_group or args.sido or args.region or ("all" if args.all else "manual")
    )


if __name__ == "__main__":
    import sys
    import traceback
    import faulthandler

    try:
        faulthandler.enable()
    except Exception:
        pass

    try:
        main()
    except KeyboardInterrupt:
        print("\n[중단] KeyboardInterrupt 감지", file=sys.stderr, flush=True)
        traceback.print_exc()
        raise
    except QuotaStop as e:
        print("\n[안전정지/호출한도] QuotaStop 발생", file=sys.stderr, flush=True)
        print(str(e), file=sys.stderr, flush=True)
        traceback.print_exc()
        raise
    except SystemExit as e:
        print(f"\n[종료] SystemExit 발생: code={getattr(e, 'code', None)}", file=sys.stderr, flush=True)
        raise
    except BaseException:
        print("\n[치명 오류] 처리되지 않은 예외 발생", file=sys.stderr, flush=True)
        traceback.print_exc()
        raise
