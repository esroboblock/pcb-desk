"""로컬 데모용 합성 자료."""

import os

import app
from backend.customers.service import create_customer, find_or_create_customer as find_customer
from backend.mail import tags
from backend.processes import service as processes
from database import connect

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


# 수주 예시 네 가지. 메일에 적는 값과 화면에 보이는 값이 같도록 메일 본문을 이 값으로 만든다.
def board(name, kind, layers, thickness, finish, size, array, kit, quantity, due=None, price=None, quoted=None):
    """발주 모델 하나. array가 없으면 배열하지 않는 단품이다. quoted는 견적 때 물은 수량이다."""
    (width, height), (cols, rows), (kit_width, kit_height) = size, array or (None, None), kit or (None, None)
    spec = {"name": name, "note": None, "material": "FR-4", "layers": layers, "thickness": thickness, "cu_outer": "1",
            "cu_inner": "1" if layers > 2 else None, "psr_top": "GREEN", "psr_bottom": "GREEN", "silk_top": "WHITE",
            "silk_bottom": "WHITE", "finish": finish, "width": width, "height": height, "array_none": not array,
            "array_cols": cols, "array_rows": rows, "kit_width": kit_width, "kit_height": kit_height}
    return {"spec": spec, "type": kind, "quantity": quantity, "due_date": due, "price": price, "quoted": quoted or quantity}


QUOTED = [
    board("HB-PD05 전원 분배 보드", "신규", 4, 1.6, "금도금", (120, 80), (2, 2), (250, 180), 200, "2027-01-15", 4200),
    board("HB-DP01 표시 보드", "반복", 2, 1.2, "HASL", (60, 45), (4, 3), (250, 150), 500, "2027-01-15", 950, 300),
]
ORDERED = [
    board("DS-CM03 통신 모듈 보드", "반복", 2, 1.6, "HASL", (50, 30), (5, 4), (260, 135), 1000, "2027-01-12"),
    board("DS-IO08 입출력 보드", "신규", 4, 1.6, "무연납", (140, 90), None, None, 60, "2027-01-22"),
]
BOTH = [
    board("SR-HM01 습도 센서 보드", "반복", 2, 1.0, "무연납", (30, 20), (6, 5), (190, 110), 900, "2027-01-18", 430),
    board("SR-HM02 습도 센서 연결 보드", "신규", 2, 1.6, "HASL", (45, 25), (4, 3), (190, 85), 300, "2027-01-20", 780),
]
LATER = [
    board("MR-DV06 구동 보드", "반복", 4, 1.6, "금도금", (80, 60), (3, 2), (250, 130), 240, "2027-01-19"),
    board("MR-SW02 스위치 보드", "신규", 2, 1.0, "HASL", (40, 25), (4, 4), (170, 110), 480, "2027-01-26"),
]
STARTED = [
    board("YJ-LT01 조명 보드", "반복", 2, 1.6, "HASL", (90, 30), (2, 4), (200, 140), 400, "2027-01-08"),
    board("YJ-LT02 조명 연결 보드", "반복", 2, 1.6, "HASL", (45, 30), (4, 4), (200, 140), 800, "2027-01-08"),
    board("YJ-RL04 릴레이 보드", "신규", 4, 1.6, "금도금", (100, 70), (2, 2), (220, 160), 120, "2027-01-11"),
    board("YJ-SG07 표시등 보드", "반복", 2, 1.0, "무연납", (25, 25), (6, 6), (170, 170), 720, "2027-01-13"),
]
# 사양서마다 넣을 STARTED의 줄과 차례로 찍은 공정
SHEETS = [((0, 1), ("P1", "P2", "P3")), ((2,), ("P1", "P2")), ((3,), ("P1",))]


def letter(greeting, models, closing, quantity="quantity"):
    """모델마다 사양과 수량, 정한 납기를 적은 메일 본문."""
    parts = [greeting]
    for model in models:
        spec = model["spec"]
        array = "배열 없이 낱장으로 납품" if spec["array_none"] else (
            f"배열 {spec['array_cols']} × {spec['array_rows']} (가로 × 세로) · KIT {spec['kit_width']} × {spec['kit_height']} mm")
        due = f" · 납기 {model['due_date']}" if quantity == "quantity" else ""
        copper = "내층·외층 동박 1oz" if spec["cu_inner"] else "외층 동박 1oz"
        parts.append(f"• {spec['name']} ({model['type']})\n{spec['material']} · {spec['layers']}층 · 두께 {spec['thickness']} mm · {copper}\n"
                     f"PSR {spec['psr_top']} · SILK {spec['silk_top']} · 표면처리 {spec['finish']}\n"
                     f"제품 크기 {spec['width']} × {spec['height']} mm · {array}\n수량 {model[quantity]:,}개{due}")
    return "\n\n".join([*parts, closing])


QUOTE_FIRST = "[견적 요청] 전원 분배 보드와 표시 보드 2종"


def insert_orders(db):
    """견적과 발주의 순서가 다른 네 경우를 만든다. 이미 만들었으면 아무것도 바꾸지 않고 False를 돌려준다."""
    with db.transaction():
        if db.execute("SELECT 1 FROM mail WHERE title=%s", (QUOTE_FIRST,)).fetchone():
            return False

        # 견적 후 발주. 견적보다 반복 모델의 수량이 늘었다.
        owner = find_customer(db, "한빛전자")
        asked = add_mail(db, owner, "김지훈", QUOTE_FIRST,
                         letter("아래 두 모델의 견적을 부탁드립니다. 표시 보드는 지난번과 같은 사양입니다.", QUOTED, "단가를 확인한 뒤 발주하겠습니다.", "quoted"), "15:40")
        quote = app.create_quote(db, asked, owner)
        for model, product in zip(QUOTED, register(db, owner, QUOTED)):
            app.update_item(db, {"quote": quote, "action": "add" if product else "create", "product": product, "type": model["type"], **model["spec"]})
        for item in app.quote_requests.review_items(db, quote):
            version, = db.execute("SELECT review_version FROM quote WHERE id=%s", (quote,)).fetchone()
            app.quote_requests.review_item(db, dict(quote=quote, version=version, item=item["id"], decision="완료"), record=app.record)
        version, = db.execute("SELECT review_version FROM quote WHERE id=%s", (quote,)).fetchone()
        estimate = app.create_estimate(db, {"quote": quote, "version": version})
        fill_prices(db, estimate, QUOTED)
        for action in ("complete", "send"):
            app.change_status(db, {"estimate": estimate, "action": action, "revision": 1, "version": version_of(db, estimate)})
        ordered = add_mail(db, owner, "김지훈", "[발주] 전원 분배 보드와 표시 보드 2종",
                           letter("보내 주신 견적서로 발주합니다. 표시 보드는 수량을 500개로 늘렸습니다.", QUOTED, "납기를 확인해 회신 부탁드립니다."), "16:20")
        place(db, owner, [ordered], [{**read, "quantity": model["quantity"], "due_date": model["due_date"]}
                                     for read, model in zip(app.estimate_models(db, estimate)["models"], QUOTED)])

        # 견적서 없이 발주만.
        owner = find_customer(db, "다온시스템")
        mail = add_mail(db, owner, "박현우", "[발주] 통신 모듈 보드 재발주와 신규 입출력 보드",
                        letter("아래와 같이 발주합니다. 통신 모듈 보드는 지난번과 같은 사양입니다.", ORDERED, "두 모델은 나누어 납품해 주셔도 됩니다."), "16:35")
        # 새 모델은 제품 분석에서 직접 마쳐 볼 수 있게 두었다. 아래의 다른 발주는 마친 것으로 둔다.
        place(db, owner, [mail], with_products(db, owner, ORDERED))

        # 발주하면서 견적서도 요청.
        owner = find_customer(db, "세림테크")
        mail = add_mail(db, owner, "이수민", "[발주] 습도 센서 보드 2종 발주와 견적서 요청",
                        letter("아래 두 모델을 발주합니다. 내부 결재에 필요하니 같은 내용의 견적서도 보내 주세요.", BOTH, "견적서를 받는 대로 결재를 올리겠습니다."), "16:50")
        order = place(db, owner, [mail], with_products(db, owner, BOTH))
        finish_analysis(db, order)
        models = [row[0] for row in db.execute("SELECT id FROM order_model WHERE order_id=%s ORDER BY id", (order,))]
        fill_prices(db, app.create_estimate(db, {"order_models": models}), BOTH)

        # 발주한 뒤 다른 메일로 견적서를 요청. 견적서는 직접 만들어 볼 수 있게 두었다.
        owner = find_customer(db, "모아로보틱스")
        first = add_mail(db, owner, "정유진", "[발주] 구동 보드와 스위치 보드 2종",
                         letter("아래 두 모델을 발주합니다. 구동 보드는 지난번과 같은 사양입니다.", LATER, "진행 일정을 알려 주세요."), "17:05")
        second = add_mail(db, owner, "정유진", "구동 보드와 스위치 보드 견적서 요청",
                          "앞서 발주한 MR-DV06 구동 보드 240개와 MR-SW02 스위치 보드 480개의 견적서를 보내 주세요. 사양과 수량은 발주 메일과 같습니다.", "17:30")
        finish_analysis(db, place(db, owner, [first, second], with_products(db, owner, LATER)))
        return True


def register(db, owner, models):
    """반복 모델은 전에 등록한 제품이 있어야 하므로 먼저 등록한다. 신규 모델의 자리는 비워 둔다."""
    return [app.insert_product(db, owner, model["spec"]["name"], app.product_specs(model["spec"]), None)
            if model["type"] == "반복" else None for model in models]


def with_products(db, owner, models):
    return [{**model, "product_id": product} for model, product in zip(models, register(db, owner, models))]


def place(db, owner, mails, models):
    return app.create_order(db, {"customer": owner, "memo": "", "mails": [{"mail": mid, "note": ""} for mid in mails], "models": [
        {"id": None, "product": model["product_id"], "type": model["type"], "spec": model["spec"], "quantity": model["quantity"],
         "due_date": model["due_date"], "changed": False, "estimate": model.get("estimate_id"), "revision": model.get("revision"),
         "quote_item_id": model.get("quote_item_id"), "price_id": model.get("price_id"), "analysis_required": False}
        for model in models]})


def finish_analysis(db, order):
    """발주에 올린 신규 모델의 제품 분석을 적은 사양 그대로 마친다."""
    for model, spec, kind in db.execute("SELECT id,spec,type FROM order_model WHERE order_id=%s AND analysis='분석' ORDER BY id", (order,)).fetchall():
        app.analyze_model(db, {"model": model, "seen": {"spec": spec, "type": kind}, "spec": spec, "type": kind, "done": True})


def version_of(db, estimate):
    return db.execute("SELECT version FROM estimate WHERE id=%s", (estimate,)).fetchone()[0]


def fill_prices(db, estimate, models):
    """견적서의 줄마다 물은 수량과 단가를 적어 저장한다."""
    document = db.execute("SELECT sheet FROM estimate WHERE id=%s", (estimate,)).fetchone()[0]
    for row, model in zip(document["rows"], models):
        row["cells"].update(pcs=str(model["quoted"]), price=str(model["price"]))
    app.save_sheet(db, {"estimate": estimate, "version": version_of(db, estimate), **document})


def make_sheet(db, models):
    """사양 탭에서 모델을 불러와 바로 저장한 것과 같은 사양서."""
    found = db.execute("""SELECT m.id,m.spec,m.quantity,m.due_date::text,c.name FROM order_model m JOIN sales_order o ON o.id=order_id
                          JOIN customer c ON c.id=customer_id WHERE m.id=ANY(%s) ORDER BY m.id""", (models,)).fetchall()
    rows = []
    for mid, spec, quantity, due, _ in found:
        kits = -(-quantity // (spec["array_cols"] * spec["array_rows"]))
        cells = {"name": spec["name"], "quantity": f"{quantity:,}", "kit": f"{kits:,}", "cu_outer": spec["cu_outer"] + "oz", "due": due,
                 **{key: spec[key] for key in ("psr_top", "psr_bottom", "silk_top", "silk_bottom", "finish")}}
        rows.append({"model": mid, "cells": cells, "seen": {"spec": spec, "quantity": quantity, "due_date": due}})
    _, first, _, _, company = found[0]
    head = {"company": company, "layers": str(first["layers"]), "thickness": str(first["thickness"]), "cu_outer": first["cu_outer"] + "oz",
            "cu_inner": first["cu_inner"] + "oz" if first["cu_inner"] else "", "due": min(row[3] for row in found)}
    sheet = app.save_spec(db, {"head": {"cells": head, "manual": []}, "rows": rows})
    app.save_spec(db, dict(sheet=sheet, version=1, action="issue"))
    return sheet


def insert_sheets(db):
    """사양서로 투입해 공정에 들어 있는 발주를 만든다."""
    owner = find_customer(db, "유진산업")
    mail = add_mail(db, owner, "최민호", "[발주] 조명 보드와 릴레이 보드 4종",
                    letter("아래 네 모델을 발주합니다. 릴레이 보드만 새 모델입니다.", STARTED, "조명 보드를 먼저 납품해 주세요."), "13:20")
    order = place(db, owner, [mail], with_products(db, owner, STARTED))
    finish_analysis(db, order)
    models = [row[0] for row in db.execute("SELECT id FROM order_model WHERE order_id=%s ORDER BY id", (order,))]
    for lines, codes in SHEETS:
        sheet = make_sheet(db, [models[i] for i in lines])
        number = db.execute("SELECT number FROM spec_sheet WHERE id=%s", (sheet,)).fetchone()[0]
        for code in codes:
            processes.scan(db, {"text": number, "process": code}, record=app.record)


# 태그 이름과 설명, 그 태그를 붙일 메일의 제목
TAGS = [
    ("견적요청", "단가나 견적서를 물은 메일", ("제어 보드 PCB 조립 견적 요청", "로봇용 케이블 하네스 제작 문의", "로봇 관절용 엔코더 보드 시제품 견적", QUOTE_FIRST)),
    ("발주요청", "제작을 맡긴 메일. 견적서를 함께 물어도 붙입니다.", ("[발주] 구동 보드와 스위치 보드 2종", "[발주] 조명 보드와 릴레이 보드 4종")),
    ("납기문의", "제작 기간이나 출고일을 물은 메일", ("로봇용 케이블 하네스 제작 문의", "로봇 관절용 엔코더 보드 시제품 견적", "[발주] 구동 보드와 스위치 보드 2종")),
    ("긴급", "오늘 안에 답해야 하는 메일", ("로봇 관절용 엔코더 보드 시제품 견적",)),
]


def insert_tags(db):
    """메일을 분류하는 태그와, 태그가 하나에서 셋까지 붙은 메일을 만든다."""
    for name, description, titles in TAGS:
        tag = tags.add_tag(db, {"name": name, "description": description})
        for mail, in db.execute("SELECT id FROM mail WHERE title=ANY(%s) ORDER BY id", (list(titles),)).fetchall():
            tags.change_mail_tag(db, {"action": "add", "mail": mail, "tag": tag})


def insert(db):
    owners = {}
    for sender, company, title, body, time in MAIL:
        owners[company] = create_customer(db, company)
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
    qid = app.create_quote(db, mid, owner)
    for code, name in [("PCB-001", "제어 보드 PCB"), ("PWR-024", "24V 전원 공급 장치")]:
        pid = app.create_product(db, {"name": name}, owner, code)
        app.update_item(db, {"quote": qid, "action": "add", "product": pid})

    for company, code, name in [
        ("세림테크", "SEN-001", "산업용 온도 센서 모듈"),
        ("다온시스템", "PWR-024", "24V 전원 공급 장치"),
        ("모아로보틱스", "CBL-015", "로봇용 케이블 하네스 1.5m"),
        ("유진산업", "CAS-001", "알루미늄 케이스"),
    ]:
        app.create_product(db, {"name": name}, owners[company], code)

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
                "name": name,
                "material": "FR-4",
                "layers": 4,
                "thickness": 1.6,
                "width": 60,
                "height": 40,
            },
            owner,
            code,
        )
        items.append({"product": pid, "quantity": qty})
    app.save_kit(db, {"name": "로봇 혼합 키트", "cols": 3, "rows": 1, "width": 180, "height": 40, "items": items})
    add_mail(db, owner, "정유진", *MIXED, "15:20")
    insert_orders(db)
    insert_sheets(db)
    insert_tags(db)


def add_mail(db, owner, sender, title, body, time):
    return db.execute(
        """
        INSERT INTO mail(sender_company_id, sender, title, body, time)
        VALUES (%s,%s,%s,%s,%s) RETURNING id
    """,
        (owner, sender, title, body, time),
    ).fetchone()[0]


if __name__ == "__main__":
    # 이미 쓰고 있는 데모에 수주 예시만 한 번 더한다.
    from demo import DEMO_URL

    if os.environ.get("DATABASE_URL") != DEMO_URL:
        raise SystemExit("Compose 전용 데모 DB에서만 실행할 수 있습니다.")
    with connect() as db:
        print("수주 예시를 더했습니다." if insert_orders(db) else "수주 예시가 이미 있어 아무것도 바꾸지 않았습니다.")
