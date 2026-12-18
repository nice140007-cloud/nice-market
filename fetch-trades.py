"""Fetch reported apartment sales for the business card."""
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlencode
from urllib.request import urlopen
from xml.etree import ElementTree

ENDPOINT = "https://apis.data.go.kr/1613000/RTMSDataSvcAptTradeDev/getRTMSDataSvcAptTradeDev"
KST = timezone(timedelta(hours=9))
COMPLEXES = {
    "평촌트리지아": ("평촌트리지아",),
    "무궁화금호": ("무궁화금호",),
    "무궁화경남": ("무궁화경남",),
    "무궁화한양효성": ("무궁화한양효성", "무궁화효성한양"),
    "무궁화진흥": ("무궁화진흥",),
    "무궁화코오롱": ("무궁화코오롱",),
    "무궁화건영": ("무궁화건영",),
    "무궁화태영": ("무궁화태영",),
}


def read_trade(item):
    def field(name):
        return (item.findtext(name) or "").strip()

    if field("umdNm") != "호계동" or field("cdealDay") or field("cdealType") not in {"", "N"}:
        return None
    name = re.sub(r"[\s()·-]", "", field("aptNm")).removesuffix("아파트")
    for display_name, aliases in COMPLEXES.items():
        if name in aliases:
            contract_date = date(*(int(field(key)) for key in ("dealYear", "dealMonth", "dealDay")))
            return {
                "name": display_name,
                "date": contract_date.isoformat(),
                "area": field("excluUseAr"),
                "amount": int(field("dealAmount").replace(",", "")),
            }
    return None


def response_code(root):
    code = (root.findtext("header/resultCode") or root.findtext(".//returnReasonCode") or "").strip()
    return code if re.fullmatch(r"[0-9]{1,4}", code) else ""


def request_page(service_key, month, page):
    query = urlencode({
        "serviceKey": service_key, "LAWD_CD": "41173",
        "DEAL_YMD": month, "pageNo": page, "numOfRows": 200,
    })
    try:
        with urlopen(f"{ENDPOINT}?{query}", timeout=25) as response:
            payload = response.read()
    except HTTPError as error:
        message = f"국토부 API HTTP {error.code}"
        with error:
            try:
                root = ElementTree.fromstring(error.read())
                code = response_code(root)
                if code:
                    message += f" · 응답 코드 {code}"
            except (OSError, ElementTree.ParseError):
                pass
        raise RuntimeError(message) from None
    except (URLError, OSError):
        raise RuntimeError("국토부 API에 연결하지 못했습니다.") from None

    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError:
        raise RuntimeError("국토부 API가 XML 형식의 응답을 반환하지 않았습니다.") from None

    code = response_code(root)
    if root.find("body") is None or code not in {"000", "00"}:
        raise RuntimeError(f"국토부 API 응답 코드 {code or '확인 불가'}")
    return root.findall("body/items/item"), int(root.findtext("body/totalCount", "0"))


def collect(service_key, today, fetch=request_page):
    trades = []
    month = today.replace(day=1)
    for _ in range(3):
        page = 1
        while True:
            items, total = fetch(service_key, month.strftime("%Y%m"), page)
            for item in items:
                trade = read_trade(item)
                if trade:
                    trades.append(trade)
            if page * 200 >= total:
                break
            if not items:
                raise RuntimeError("국토부 API에서 일부 거래 페이지가 누락되었습니다.")
            page += 1
        month = (month - timedelta(days=1)).replace(day=1)
    return sorted(trades, key=lambda trade: trade["date"], reverse=True)[:8]


def main():
    key = unquote(os.environ.get("SERVICE_KEY", "").strip())
    if not key:
        sys.exit("GitHub Actions의 SERVICE_KEY Secret을 확인하세요.")
    now = datetime.now(KST)
    output = {"updatedAt": now.isoformat(timespec="seconds"), "trades": collect(key, now.date())}
    Path(sys.argv[1]).write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()



