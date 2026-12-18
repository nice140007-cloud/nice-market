"""Fetch reported apartment sales for the business card."""
import json
import os
import re
import sys
from datetime import date, datetime, timedelta, timezone
from http.client import HTTPException
from pathlib import Path
from time import sleep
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

    if field("cdealDay") or field("cdealType") not in {"", "N"}:
        return None
    contract_date = date(*(int(field(key)) for key in ("dealYear", "dealMonth", "dealDay")))
    return {
        "neighborhood": field("umdNm"),
        "name": field("aptNm"),
        "date": contract_date.isoformat(),
        "area": field("excluUseAr"),
        "amount": int(field("dealAmount").replace(",", "")),
    }


def neighborhood_highlights(trades):
    highlights = []
    for trade in trades:
        if trade["neighborhood"] != "호계동":
            continue
        name = re.sub(r"[\s()·-]", "", trade["name"]).removesuffix("아파트")
        for display_name, aliases in COMPLEXES.items():
            if name in aliases:
                highlights.append({**trade, "name": display_name})
                break
        if len(highlights) == 8:
            break
    return highlights


def response_code(root):
    code = (root.findtext("header/resultCode") or root.findtext(".//returnReasonCode") or "").strip()
    return code if re.fullmatch(r"[0-9]{1,4}", code) else ""


def download_xml(url):
    for attempt, delay in enumerate((2, 5, 0), start=1):
        try:
            with urlopen(url, timeout=25) as response:
                return response.read()
        except HTTPError as error:
            message = f"국토부 API HTTP {error.code}"
            with error:
                try:
                    code = response_code(ElementTree.fromstring(error.read()))
                    if code:
                        message += f" · 응답 코드 {code}"
                except (OSError, HTTPException, ElementTree.ParseError):
                    pass
            if error.code not in {500, 502, 503, 504}:
                raise RuntimeError(message) from None
        except (OSError, HTTPException) as error:
            reason = error.reason if isinstance(error, URLError) else error
            message = f"국토부 API 연결 실패 ({type(reason).__name__})"

        if not delay:
            raise RuntimeError(f"{message} · {attempt}회 시도") from None
        print(f"{message} · {delay}초 후 다시 시도합니다.", file=sys.stderr, flush=True)
        sleep(delay)


def request_page(service_key, month, page):
    query = urlencode({
        "serviceKey": service_key, "LAWD_CD": "41173",
        "DEAL_YMD": month, "pageNo": page, "numOfRows": 200,
    })
    payload = download_xml(f"{ENDPOINT}?{query}")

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
    return sorted(trades, key=lambda trade: trade["date"], reverse=True)


def main():
    key = unquote(os.environ.get("SERVICE_KEY", "").strip())
    if not key:
        sys.exit("GitHub Actions의 SERVICE_KEY Secret을 확인하세요.")
    now = datetime.now(KST)
    district_trades = collect(key, now.date())
    output = {
        "updatedAt": now.isoformat(timespec="seconds"),
        "trades": neighborhood_highlights(district_trades),
        "districtTrades": district_trades,
    }
    Path(sys.argv[1]).write_text(json.dumps(output, ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()



