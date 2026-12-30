"""영업의 사양 변경과 재분석 의뢰. 견적 잠금과 트랜잭션은 호출자가 소유한다."""
from copy import deepcopy

from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.common.documents import Conflict, Invalid
from backend.quote_requests import service as requests
from migrations.quote_prices_0038 import DIMENSIONS, SPECS, effective, sync

from . import sheet


def size_cell(cells):
    return cells.get("pcs_size") or (cells.get("kit_size") if cells.get("array") == "무" else None)


def cleared_fields(rows, previous):
    """이미 입력한 제작 사양을 지운 경우에만 이전 값으로의 자동 보충을 막는다."""
    old = {row["quote_item"]: cells for row, cells in zip(previous, effective(previous)) if row.get("quote_item")}
    for row, cells in zip(rows, effective(rows)):
        before = old.get(row.get("quote_item"))
        if not before or row.get("legacy_price"):
            continue
        cleared = [k for k in SPECS[2:7] + ("finish",) if before.get(k) and not cells.get(k)]
        for k in ("psr", "silk"):
            if before.get(k) and not cells.get(k):
                cleared.extend([k + "_top", k + "_bottom"])
        if size_cell(before) and not size_cell(cells):
            cleared.extend(["width", "height"])
        if cleared:
            row["_clear"] = cleared


def snapshot(db, qid):
    """조합 공통 크기와 개별 크기를 구분한다. 품목별 수량·단가·비고는 비교하지 않는다."""
    with db.cursor(row_factory=dict_row) as cur:
        return {r.pop("id"): r for r in cur.execute("""
            SELECT i.id,i.product_id,i.type,i.spec,i.array_none,i.array_cols,i.array_rows,
                   i.kit_width,i.kit_height,i.combo_id,c.kit_width combo_width,c.kit_height combo_height
            FROM quote_item i LEFT JOIN quote_combo c ON c.id=i.combo_id
            WHERE i.quote_id=%s AND NOT i.sales_removed ORDER BY i.id""", (qid,))}


def members(items):
    result = {}
    for iid, item in items.items():
        if item["combo_id"]:
            result.setdefault(item["combo_id"], set()).add(iid)
    return result


def changed(before, after):
    old, new = members(before), members(after)
    affected = set()
    for cid in old.keys() | new.keys():
        if old.get(cid) != new.get(cid):
            affected.update(old.get(cid, set()) | new.get(cid, set()))
    for iid, current in after.items():
        previous = before.get(iid)
        if not previous or current != previous:
            affected.add(iid)
    return affected & after.keys()


def collect(db, qid, before, pending, *, record):
    after = snapshot(db, qid)
    affected = changed(before, after)
    waiting = {p["item"]: p for p in pending if p["item"] in after}
    if affected:
        for item in requests.review_items(db, qid):
            iid = item["id"]
            if iid not in affected:
                continue
            prior = waiting.get(iid, {})
            new = (item["type"] == "신규" or not item["product_id"]) and not item["initial_done"]
            proof = item["available_source"]
            if new and proof and iid not in before and proof != {"kind": "quote_item", "id": iid}:
                requests.lock_sources(db, [proof])
                fresh = next(i for i in requests.review_items(db, qid) if i["id"] == iid)
                if fresh["available_source"] == proof:
                    db.execute("""UPDATE quote_item SET analysis_source=%s,analysis_result='승계',
                                  analysis_required=false,confirmed_at=now(),initial_done=true WHERE id=%s""",
                               (Jsonb(proof), iid))
                    if record:
                        record(db, "estimate", qid, "analysis_inherit", related=iid)
                    continue
            waiting[iid] = dict(item=iid, state="판단", mandatory=new or prior.get("mandatory", False),
                                before=prior.get("before", before.get(iid)))
            if prior.get("state") == "가격" or prior.get("price_pending"):
                waiting[iid]["price_pending"] = True
    result = list(waiting.values())
    db.execute("UPDATE quote SET reanalysis=%s WHERE id=%s", (Jsonb(result), qid))
    return result


def decide(db, qid, draft, data, record):
    if draft["changed"] or draft["status"] not in ("작성 중", "견적 대기"):
        raise Conflict("다른 화면에서 견적을 먼저 바꿨습니다. 새로고침해 주세요.")
    pending = draft["reanalysis"]
    checking = data["action"] == "confirm_prices"
    target = "가격" if checking else "판단"
    seen = data["items"] if checking else data["decisions"]
    if not isinstance(seen, list) or not seen:
        raise Invalid("대상 품목을 모두 확인해 주세요.")
    if checking:
        ids = seen
    else:
        if not all(isinstance(p, dict) and type(p.get("required")) is bool for p in seen):
            raise ValueError
        ids = [p["item"] for p in seen]
    expected = {p["item"] for p in pending if p["state"] == target}
    if any(type(i) is not int for i in ids) or len(ids) != len(expected) or set(ids) != expected:
        raise Conflict("확인 대상이 바뀌었습니다. 품목을 모두 다시 확인해 주세요.")
    required = set() if checking else {p["item"] for p in seen if p["required"]}
    requested = snapshot(db, qid) if required else {}
    rest = []
    for p in pending:
        iid = p["item"]
        if p["state"] != target:
            rest.append(p)
            continue
        if checking:
            action = "price_confirm"
        elif iid in required:
            action = "analysis_request"
            rest.append({**p, "state": "분석", "requested": requested[iid]})
            db.execute("""UPDATE quote_item SET analysis_required=true,analysis_result='분석',confirmed_at=NULL,
                          analysis_source=NULL,update_product=false WHERE id=%s""", (iid,))
        else:
            if p["mandatory"]:
                raise Conflict("신규 품목의 최초 분석은 생략할 수 없습니다.")
            action = "analysis_skip"
            if p.get("price_pending"):
                rest.append({**p, "state": "가격"})
            db.execute("""UPDATE quote_item SET analysis_required=false,analysis_result='불필요',confirmed_at=now(),
                          analysis_source=NULL,update_product=false WHERE id=%s""", (iid,))
        if record:
            record(db, "estimate", qid, action, related=iid)
    db.execute("""UPDATE quote SET reanalysis=%s,version=version+1,review_version=review_version+1,
                  stage=CASE WHEN %s THEN '분석 중' ELSE '작성 중' END WHERE id=%s""",
               (Jsonb(rest), bool(required), qid))


def start_revision(db, qid):
    db.execute("""UPDATE quote SET revision_analysis=(
                    SELECT coalesce(jsonb_agg(to_jsonb(i)),'[]') FROM quote_item i
                    WHERE i.quote_id=quote.id AND NOT i.sales_removed),
                  reanalysis=(SELECT coalesce(jsonb_agg(jsonb_build_object(
                    'item',id,'state','판단','mandatory',true,'before',NULL) ORDER BY id),'[]')
                    FROM quote_item WHERE quote_id=quote.id AND NOT sales_removed AND NOT initial_done
                    AND (type='신규' OR product_id IS NULL)) WHERE id=%s""", (qid,))


def restore_links(db, qid):
    # 개정 중 처음 등록한 제품은 남겨 두되 직전 발행본의 미연결 품목을 다시 연결하지 않는다.
    db.execute("""UPDATE quote_item i SET product_id=NULL FROM quote q,
                  LATERAL jsonb_populate_recordset(NULL::quote_item,q.revision_analysis) b
                  WHERE q.id=%s AND i.quote_id=q.id AND i.id=b.id AND b.product_id IS NULL
                  AND i.product_id IS NOT NULL""", (qid,))


def restore(db, qid):
    db.execute("""UPDATE quote_item i SET analysis_required=b.analysis_required,analysis_source=b.analysis_source,
                  analysis_result=b.analysis_result,confirmed_at=b.confirmed_at,initial_done=b.initial_done,
                  update_product=b.update_product FROM quote q,
                  LATERAL jsonb_populate_recordset(NULL::quote_item,q.revision_analysis) b
                  WHERE q.id=%s AND i.quote_id=q.id AND i.id=b.id""", (qid,))
    db.execute("""UPDATE quote SET reanalysis='[]',revision_analysis=NULL,review_version=review_version+1
                  WHERE id=%s""", (qid,))


def handback(db, qid, document, pending, *, record):
    """사양팀이 확인한 품목만 갱신하고 모든 수량별 가격과 거래조건을 유지한다."""
    active = {p["item"] for p in pending if p["state"] == "분석"}
    values = snapshot(db, qid)
    updated_items = {p["item"] for p in pending if p["item"] in active and
                     any(v != values[p["item"]][k] for k, v in p["requested"].items() if k != "product_id")}
    before = deepcopy(document)
    rows = document["rows"]
    # 병합한 제작 사양을 직접 고칠 때 아래쪽 다른 품목에 변경이 전파되지 않게 먼저 풀어 둔다.
    for key in SPECS:
        for start, end in sheet.blocks(rows, key):
            block = rows[start:end]
            if len(block) < 2 or block[0].get("combo") and key in sheet.COMBO_COLUMNS:
                continue
            if any(r.get("quote_item") in updated_items for r in block):
                for member in block[1:]:
                    member["merged"].remove(key)
                    sheet.put(member, key, block[0]["cells"].get(key))
    for row in rows:
        iid = row.get("quote_item")
        if iid not in active:
            continue
        item = values[iid]
        spec = item["spec"]
        if item["product_id"]:
            row["product"] = item["product_id"]
        row["spec"] = spec
        if iid not in updated_items:
            continue
        part = dict(**spec, id=item["product_id"], type=item["type"], combo=None,
                    **{k: item[k] for k in DIMENSIONS})
        if row.get("combo"):
            row["item_kit"] = [item["kit_width"], item["kit_height"]]
            part.update(kit_width=None, kit_height=None, array_none=False)
        updated = sheet.product_rows([part])[0]["cells"]
        for key in SPECS:
            if row.get("combo") and key in ("array", "kit_size") or sheet.is_merged(row, key):
                continue
            sheet.put(row, key, updated.get(key))
        if row.get("combo"):
            row["own"] = "무" if item["array_none"] else updated.get("array", "")
    sheet.calculate(rows)
    sync(db, qid, document, previous=before)
    if db.execute("""SELECT 1 FROM quote_item WHERE quote_id=%s AND id=ANY(%s)
                     AND confirmed_at IS NULL""", (qid, list(active))).fetchone():
        raise Conflict("확정한 사양과 견적서가 일치하지 않습니다. 품목을 다시 확인해 주세요.")
    remaining = [dict(item=p["item"], state="가격", mandatory=False, before=p["before"])
                 if p["item"] in active else p for p in pending]
    db.execute("""UPDATE quote SET stage='견적 대기',version=version+1,review_version=review_version+1,
                  reanalysis=%s,sheet=%s WHERE id=%s""", (Jsonb(remaining), Jsonb(document), qid))
    if record:
        record(db, "quote", qid, "reanalysis_handoff")
    return qid
