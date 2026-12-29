"""수주 근거는 개정 중인 가격표가 아닌 선택한 발행본에서 읽는다."""
from psycopg.types.json import Jsonb

from backend.common.analysis import EVIDENCE, lock_sources
from backend.common.documents import Conflict, Invalid


def bind(model, previous, prices, indexed):
    """요청의 실제 사양·수량을 가격 선택 조건으로 쓰지 않는다. 기존 근거는 교체할 수 없다."""
    if previous:
        for key, column in (("estimate", "estimate_id"), ("revision", "revision"),
                            ("quote_item_id", "quote_item_id"), ("price_id", "price_id")):
            if model[key] is not None and model[key] != previous[column]:
                raise Conflict("이미 접수한 발주의 견적 근거를 바꿀 수 없습니다.")
            model[key] = previous[column]
    eid, revision, iid, price_id = (model[k] for k in ("estimate", "revision", "quote_item_id", "price_id"))
    line = prices.get((eid, revision, iid, price_id))
    if iid is not None or price_id is not None:
        if not line or line["product_id"] and line["product_id"] != model["product"]:
            raise Invalid("발행본의 품목과 가격 행을 다시 선택해 주세요.")
    elif not previous and ((eid, revision) in indexed or revision is None and any(q == eid for q, _ in indexed)):
        raise Invalid("발행본의 품목과 가격 행을 선택해 주세요.")
    model["line"] = line


def production(spec):
    return {k: v for k, v in spec.items() if k not in ("name", "note")}


def proof(db, model, pid):
    line = model["line"]
    specs = production(model["spec"])
    origin = production(line["spec"]) if line else None
    if line and line["combo_id"]:
        origin.update(kit_width=line["kit_width"], kit_height=line["kit_height"])
    if line and line["proof"] and line["product_id"] == pid and origin == specs:
        return dict(kind="quote_revision", id=line["quote_id"], revision=line["revision"],
                    item=line["item_id"], price=line["price_id"])
    # 다른 발주 또는 견적에서 완료한 동일 사양을 승계한다. 기다리는 사이 변경되면 다시 분석한다.
    def source():
        return db.execute(f"""SELECT kind,id FROM ({EVIDENCE}) proof WHERE product_id=%s AND specs=%s
                              ORDER BY kind DESC,id LIMIT 1""", (pid, Jsonb(specs))).fetchone()

    ref = source()
    if ref:
        evidence = dict(kind=ref[0], id=ref[1])
        lock_sources(db, [evidence])
        if ref == source():
            return evidence
    return None


def analysis(db, model, pid):
    before, requested = model["previous"], model["analysis_required"]
    same = before and production(before["spec"]) == production(model["spec"])
    if same and before["type"] == model["type"] and requested is None:
        return before["analysis"], before["analysis_source"]
    if before and before["analysis"] == "분석":
        return "분석", None
    if model["type"] == "신규":
        if same and before["analysis"] == "완료":
            return "완료", before["analysis_source"]
        source = proof(db, model, pid)
        return ("", source) if source else ("분석", None)
    # 일단 분석에 들어간 줄은 모델 구분을 바꾸거나 다시 저장해도 완료까지 투입할 수 없다.
    if requested or model["product"] is None:
        return "분석", None
    if same and before["analysis"] == "완료":
        return "완료", before["analysis_source"]
    return "", None
