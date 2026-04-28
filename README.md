# koreanair_sdk

CDP로 제어하는 Chrome 위에서 동작하는 **Korean Air 비공식 Python SDK**

## 요구 사항

- Windows
- Python 3.10+
- Google Chrome

## 빠른 시작

### 검색

```python
import asyncio
import logging

from koreanair_sdk import (
    BookingApi, BookingRequest, BrowserBridge, Contact, GiftCardPayment,
    KEClient, Traveler, iter_options,
)
from koreanair_sdk.booking import fares


async def main():
    logging.basicConfig(level=logging.INFO)

    bridge = await BrowserBridge.launch_and_connect(prompt_login=True)
    try:
        api = BookingApi(KEClient(bridge))

        req = BookingRequest(
            origin="GMP",
            destination="CJU",
            departure_date="2026-04-29",
            travelers=[Traveler(
                first_name="길동", last_name="홍",
                gender="male", date_of_birth="YYYYMMDD",
                nationality="KOR",
            )],
            contacts=[
                Contact(contact_type="Phone", value="01000000000"),
                Contact(contact_type="Email", value="user@example.com"),
            ],
            payment=GiftCardPayment(amount=0),
            fare_families=fares.DOMESTIC,
            domestic=True,
        )

        resp = await api.search_air_bounds(req)
        for opt in iter_options(resp):
            print(opt.flight_number, opt.departure_dt[11:16],
                  opt.fare_family_code, opt.total_price,
                  "soldOut" if opt.is_sold_out else "available")

    finally:
        await bridge.close()


asyncio.run(main())
```

### 발권까지의 전체 흐름

`BookingApi`가 검색 → 카트 → 주문 → 발권을 차례로 노출합니다:

```python
api = BookingApi(KEClient(bridge))

# 1) 검색
search = await api.search_air_bounds(req)
chosen = next(o for o in iter_options(search) if not o.is_sold_out)

# 2) 카트 락
cart = await api.create_cart([chosen.air_bound_id])
cart_id = cart["data"]["id"]
req.office_id = cart["data"]["creationPointOfSale"]["pointOfSaleId"]

# 3) 카트에 탑승자/연락처 첨부
await api.patch_cart(cart_id, req.travelers, req.contacts)

# 4) 주문 생성
order = await api.create_order(cart_id, req.travelers)
order_id = order["data"][0]["id"]

# 5) 결제 페이지 sensor 갱신
await bridge.goto(BookingApi.PAYMENT_REFERER)
await bridge.wait_for_sensor(count=1, timeout_ms=3000)

# 6) iata_number 자동 추출
info = await api.get_available_payment_types()
req.iata_number = info["iataNumber"]

# 7) 결제 + 발권
req.payment.amount = chosen.total_price
await api.log_duplicate_payment_popup()
await api.auth_refresh()
issue = await api.issue_ticket(req, order_id, req.payment)

eticket_id = issue["travelDocumentsListReply"]["data"]["travelDocuments"][0]["id"]
print(f"발권 완료: e-ticket={eticket_id}")
```

## 패키지 구조

```
koreanair_sdk/
├── browser.py        BrowserBridge — Chrome/CDP 연결, sensor 추출
├── client.py         KEClient, KEHttpError — HTTP 코어
├── models.py         공통 도메인 (Traveler, Contact, FrequentFlyerCard, GiftCardPayment)
└── booking/
    ├── api.py        BookingApi — 검색/카트/주문/발권 엔드포인트
    ├── fares.py      commercialFareFamilies 코드 상수
    ├── models.py     BookingRequest, Option, iter_options
    └── payloads.py   요청 본문 빌더
```

## 새 feature 추가

`koreanair_sdk.booking`과 같은 패턴을 따라 마일리지, 환불, 프로필 등 다른 기능들을 추가할 수 있습니다:

```python
# koreanair_sdk/mileage/api.py
from ..client import KEClient


class MileageApi:
    def __init__(self, client: KEClient):
        self.client = client

    async def get_balance(self) -> dict:
        return await self.client.call(
            "GET", "/api/.../mileage/balance",
            referer="/mypage/mileage",
        )
```

## 로깅

표준 `logging` 모듈 사용. 모든 로거는 `koreanair_sdk` 하위:

- `koreanair_sdk.client` — HTTP 요청, 복구
- `koreanair_sdk.browser` — Chrome 연결, sensor 추출/회전
- `koreanair_sdk.booking.api` — long-running 폴링

라이브러리 본체에는 `NullHandler`만 부착되어 있습니다.

```python
import logging
logging.basicConfig(level=logging.INFO)
logging.getLogger("koreanair_sdk").setLevel(logging.INFO)
```

## 동작 모델

| 단계                        | 책임                                                               |
| --------------------------- | ------------------------------------------------------------------ |
| `BrowserBridge`           | Chrome 실행/attach, 쿠키·sessionStorage·sensor fragment 추출     |
| `KEClient.call()`         | 매 요청마다 브라우저 상태 sync, 401/403/419/429면 reload 후 재시도 |
| `BookingApi.<endpoint>()` | payload 조립 →`KEClient.call()` → long-running 폴링            |

## 안내 사항

본 소프트웨어는 비공식 SDK이며 내부 API에 의존하므로 작동을 보장하지 않습니다.

자동화된 사용은 약관에 위배될 수 있습니다. 본 소프트웨어의 사용으로 인해 발생하는 모든 결과에 대한 책임은 전적으로 사용자에게 있으며, 개발자는 이에 대해 어떠한 법적 책임도 부담하지 않습니다.