"""로컬 데모용 합성 자료."""

import app

MAIL = [
    (
        "김지훈",
        "한빛전자",
        "제어 보드 PCB 조립 견적 요청",
        "제어 보드 시제품 제작을 준비하고 있습니다.\n\n•  4층 PCB 100 × 80 mm\n•  SMT 조립 포함 200세트\n•  납품처 경기 성남시\n\n수량별 단가와 가장 빠른 납기일을 회신 부탁드립니다.",
        "10:42",
    ),
    (
        "이수민",
        "세림테크",
        "산업용 센서 모듈 단가 문의",
        "온도 센서 모듈 500개와 1,000개 기준으로 견적을 부탁드립니다. 샘플 구매 가능 여부도 알려주세요.",
        "09:28",
    ),
    (
        "박현우",
        "다온시스템",
        "전원 공급 장치 추가 발주 건",
        "지난번 공급받은 24V 전원 장치 80대의 추가 구매 견적을 요청드립니다.",
        "어제",
    ),
    (
        "정유진",
        "모아로보틱스",
        "로봇용 케이블 하네스 제작 문의",
        "길이 1.5m 케이블 하네스 300개 제작 비용과 소요 기간을 알려주세요.",
        "어제",
    ),
    (
        "최민준",
        "유진산업",
        "알루미늄 케이스 가공 견적",
        "알루미늄 케이스 50개 기준으로 흑색 아노다이징 비용을 포함해 견적 부탁드립니다.",
        "어제",
    ),
]

INQUIRIES = [
    (
        "최민준",
        "유진산업",
        "LED 조명 기판 600개 제작 문의",
        "11:32",
        "방열용 기판입니다. 제작 기간도 함께 알려 주세요.",
        [("YJ-LED12 · LED 조명 기판", "알루미늄 PCB · 1층 · 두께 1.5 mm", "120 × 20 mm", "1 × 6", "600개")],
    ),
    (
        "정유진",
        "모아로보틱스",
        "로봇 관절용 엔코더 보드 시제품 견적",
        "11:48",
        "조립 전 동작 검증용 소량 주문입니다. 빠른 출고가 가능한지 궁금합니다.",
        [("MR-ENC02 · 엔코더 보드", "FR-4 · 4층 · 두께 0.8 mm", "32.5 × 28 mm", "3 × 4", "50개")],
    ),
    (
        "박현우",
        "다온시스템",
        "산업용 게이트웨이 메인 보드 단가 요청",
        "13:05",
        "개별 기판으로 납품해 주세요. 초도 물량 기준으로 부탁드립니다.",
        [("DS-GW10 · 게이트웨이 메인 보드", "FR-4 · 8층 · 두께 1.6 mm", "160 × 105 mm", "1 × 1", "35개")],
    ),
    (
        "이수민",
        "세림테크",
        "압력 센서와 신호 변환 보드 2종 견적",
        "13:27",
        "두 품목은 별도 배열로 제작하고 견적서는 한 장으로 부탁드립니다.",
        [
            ("SR-PS01 · 압력 센서 보드", "FR-4 · 4층 · 두께 1.0 mm", "45 × 25 mm", "4 × 3", "360개"),
            ("SR-AD03 · 신호 변환 보드", "FR-4 · 2층 · 두께 1.6 mm", "65 × 40 mm", "2 × 2", "120개"),
        ],
    ),
    (
        "정유진",
        "모아로보틱스",
        "그리퍼용 연성 회로 기판 제작 문의",
        "14:10",
        "아래 배열 기준으로 견적 부탁드립니다. 수량은 낱개 기준입니다.",
        [("MR-FPC07 · 그리퍼 연결 기판", "폴리이미드 · 2층 · 두께 0.2 mm", "85.2 × 12.5 mm", "2 × 8", "320개")],
    ),
    (
        "김지훈",
        "한빛전자",
        "모터 제어 보드 120개와 전원 보드 45개 견적 요청",
        "14:35",
        "아래 두 품목의 견적과 납기를 부탁드립니다. 배열 단위로 수량을 올려도 됩니다.",
        [
            ("HB-MC04 · 모터 제어 보드", "FR-4 · 4층 · 두께 1.6 mm", "100 × 80 mm", "3 × 2", "120개"),
            ("HB-PW02 · 전원 보드", "FR-4 · 2층 · 두께 2.0 mm", "70 × 50 mm", "2 × 2", "45개"),
        ],
    ),
]

MIXED = (
    "[혼합 키트] 로봇 제어 보드와 통신 보드 2종 동시 배열 요청",
    """로봇 한 대에 제어 보드 2개와 통신 보드 1개가 들어갑니다.
두 제품을 한 키트에 함께 배열해 100키트 기준으로 견적 부탁드립니다.

• MR-CTRL01 · 로봇 제어 보드
FR-4 · 4층 · 두께 1.6 mm
제품 크기 60 × 40 mm · 요청 수량 200개

• MR-COM01 · 통신 보드
FR-4 · 4층 · 두께 1.6 mm
제품 크기 60 × 40 mm · 요청 수량 100개

희망 배열은 가로 3개 × 세로 1개입니다.
왼쪽부터 [제어 보드] [제어 보드] [통신 보드] 순서로 배치해 주세요.
간격과 외곽 여백을 제외한 키트 크기는 180 × 40 mm입니다.

혼합 키트당 단가와 100키트 전체 금액, 납기일을 알려 주세요.""",
)


def insert(db):
    owners = {}
    for sender, company, title, body, time in MAIL:
        owners[company] = db.execute(
            "INSERT INTO customer(name) VALUES (%s) RETURNING id", (company,)
        ).fetchone()[0]
        add_mail(db, owners[company], sender, title, body, time)

    owner = owners["한빛전자"]
    mid = add_mail(
        db,
        owner,
        "김지훈",
        "제어 보드와 전원 공급 장치 견적 요청",
        "제어 보드 PCB 120개와 24V 전원 공급 장치 30개의 견적을 부탁드립니다.",
        "11:15",
    )
    qid = db.execute("INSERT INTO quote(mid, customer_id) VALUES (%s,%s) RETURNING id", (mid, owner)).fetchone()[
        0
    ]
    for code, name, qty in [("PCB-001", "제어 보드 PCB", 120), ("PWR-024", "24V 전원 공급 장치", 30)]:
        pid = app.create_product(db, {"code": code, "name": name}, owner)
        app.update_item(db, {"quote": qid, "action": "add", "product": pid, "quantity": qty})

    for company, code, name in [
        ("세림테크", "SEN-001", "산업용 온도 센서 모듈"),
        ("다온시스템", "PWR-024", "24V 전원 공급 장치"),
        ("모아로보틱스", "CBL-015", "로봇용 케이블 하네스 1.5m"),
        ("유진산업", "CAS-001", "알루미늄 케이스"),
    ]:
        app.create_product(db, {"code": code, "name": name}, owners[company])

    for sender, company, title, time, message, products in INQUIRIES:
        body = message + "\n\n"
        for product, specs, size, grid, quantity in products:
            body += (
                f"• {product}\n{specs}\n제품 크기 {size} · 배열 {grid} (가로 × 세로)\n요청 수량 {quantity}\n\n"
            )
        add_mail(db, owners[company], sender, title, body.strip(), time)

    owner = owners["모아로보틱스"]
    items = []
    for code, name, qty in [("MR-CTRL01", "로봇 제어 보드", 2), ("MR-COM01", "통신 보드", 1)]:
        pid = app.create_product(
            db,
            {
                "code": code,
                "name": name,
                "material": "FR-4",
                "layers": 4,
                "thickness": 1.6,
                "width": 60,
                "height": 40,
            },
            owner,
        )
        items.append({"product": pid, "quantity": qty})
    app.save_kit(db, {"name": "로봇 혼합 키트", "cols": 3, "rows": 1, "width": 180, "height": 40, "items": items})
    add_mail(db, owner, "정유진", *MIXED, "15:20")


def add_mail(db, owner, sender, title, body, time):
    return db.execute(
        """
        INSERT INTO mail(sender_company_id, sender, title, body, time)
        VALUES (%s,%s,%s,%s,%s) RETURNING id
    """,
        (owner, sender, title, body, time),
    ).fetchone()[0]
