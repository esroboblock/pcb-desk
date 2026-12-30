"""견적서와 품목, 리비전의 데이터 소유자. 연결과 트랜잭션은 호출자가 소유하고 이력은 넘겨받는다. 수주는 읽기만 한다."""
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from backend.common.documents import MAX_TEXT, Conflict, Invalid, next_number, read_cancel_reason, read_reason
from backend.customers import party
from backend.customers import service as customers
from backend.kits.service import kit_snapshot, parts
from backend.mail import service as mail
from backend.common import publication
from backend.common import quote_prices as basis
from backend.products.service import FIELD_NAMES, ITEM_TYPES, MAX_INTEGER, MODEL_FIELDS
from backend.quote_requests.service import ITEM_ORDER, confirm_items, lock_open_quote

from migrations.quote_prices_0038 import DIMENSIONS, signature, sync

from . import reanalysis, sheet

# 취소한 동안에도 직전 단계는 유지한다. 개정 초안과 발행본의 발송 여부는 독립적이다.
LATEST_REVISION = """LEFT JOIN LATERAL (SELECT revision,sent FROM quote_revision
                         WHERE quote_id=e.id ORDER BY revision DESC LIMIT 1) r ON true"""
STATUS = """CASE WHEN e.canceled THEN '취소' ELSE e.stage END AS status"""
EDITABLE = ("견적 대기", "작성 중")


def insert_line(db, eid, kid, qty, price=None):
    db.execute("""INSERT INTO estimate_item(estimate_id,kit_id,quantity,price,code,name,composition,parts)
                  VALUES(%s,%s,%s,%s,%s,%s,%s,%s)""",
               (eid,kid,qty,price,*kit_snapshot(db,kid),Jsonb(parts(db,kid))))


def insert(db, qid, document, customer=None, *, written=None, copied_from=None, record=None):
    """의뢰는 원래 견적에 작성 양식을 붙이고, 직접 작성·발주 후 작성·복사는 독립 견적을 만든다. written은 독립 견적에 남길 거래처(party)다."""
    value = Jsonb(document) if document is not None else None
    if qid is not None:
        lock_open_quote(db, qid)
        db.execute("""UPDATE quote SET stage='견적 대기',estimate_created=now(),sheet=%s,
                      version=version+1 WHERE id=%s""", (value, qid))
        db.execute("""INSERT INTO quote_mail(quote_id,mid) SELECT id,mid FROM quote
                      WHERE id=%s AND mid IS NOT NULL ON CONFLICT DO NOTHING""", (qid,))
        eid = qid
    else:
        eid, = db.execute("""INSERT INTO quote(customer_id,sheet,stage,estimate_created,copied_from,party)
                             VALUES(%s,%s,'작성 중',now(),%s,%s) RETURNING id""",
                          (customer, value, copied_from, Jsonb(written or customers.party(db, customer)))).fetchone()
    if document and document.get("rows"):
        sync(db, eid, document, copying=copied_from is not None)
        if qid is None:
            reanalysis.collect(db, eid, {}, [], record=record)
        db.execute("UPDATE quote SET sheet=%s WHERE id=%s", (Jsonb(document), eid))
    if record is not None:
        record(db, "estimate", eid, "copy" if copied_from is not None else "create", related=copied_from)
    return eid


def lock_estimate(db, eid, version):
    """현재 단계를 먼저 잠근 뒤에 최신 발행본을 읽는다."""
    if type(eid) is not int or version is not None and type(version) is not int:
        raise ValueError
    if not db.execute("SELECT 1 FROM quote WHERE id=%s FOR UPDATE", (eid,)).fetchone():
        raise Conflict("견적을 찾을 수 없습니다.")
    with db.cursor(row_factory=dict_row) as cursor:
        estimate = cursor.execute(f"""
            SELECT e.sheet,e.version,e.reanalysis,e.stage,e.customer_id AS customer,r.revision,r.sent,{STATUS}
            FROM quote e {LATEST_REVISION} WHERE e.id=%s
        """, (eid,)).fetchone()
    if estimate["stage"] in ("접수", "분석 중") and not estimate["reanalysis"]:
        raise Conflict("분석 중인 견적은 제품 분석 화면에서 처리해 주세요.")
    estimate["changed"] = estimate["version"] != version
    return estimate


def lock_editable(db, eid, version=None):
    estimate = lock_estimate(db, eid, version)
    if estimate["status"] not in EDITABLE:
        raise Conflict(f"{estimate['status']} 상태의 견적서는 고칠 수 없습니다. 새로고침해 확인해 주세요.")
    return estimate


def lock_draft(db, eid, version):
    estimate = lock_editable(db, eid, version)
    if estimate["changed"]:
        raise Conflict("다른 화면에서 이 견적서를 먼저 저장했습니다.")
    return estimate


def check_complete(rows):
    if not rows:
        raise Invalid("견적서에 품목을 입력해 주세요.")
    missing = sheet.missing(rows)
    if missing:
        raise Invalid("빠진 값을 입력해 주세요: " + ", ".join(missing))


def refresh_sent(db, eid, revision):
    """마지막 유효 발신 시각을 발행본에 반영한다. 과거 발행본과 개정 중인 초안은 현재 단계를 바꾸지 않는다."""
    sent, = db.execute("""UPDATE quote_revision SET sent=(
                             SELECT max(s.sent) FROM quote_send s
                             WHERE s.quote_id=%s AND s.revision=%s
                             AND NOT EXISTS(SELECT 1 FROM quote_unsend u WHERE u.send_id=s.id))
                          WHERE quote_id=%s AND revision=%s RETURNING sent""",
                       (eid, revision, eid, revision)).fetchone()
    db.execute("""UPDATE quote SET stage=%s WHERE id=%s AND NOT canceled AND NOT drafting
                  AND %s=(SELECT max(revision) FROM quote_revision WHERE quote_id=%s)""",
               ("발송 완료" if sent else "발행 완료", eid, revision, eid))


def dispatch(db, data, *, record=None, actor=None):
    eid = data["estimate"]
    draft = lock_estimate(db, eid, data.get("version"))
    revision = data["revision"]
    if type(revision) is not int or draft["status"] == "취소" or not db.execute(
            "SELECT 1 FROM quote_revision WHERE quote_id=%s AND revision=%s", (eid, revision)).fetchone():
        raise Conflict("발행본을 확인해 주세요.")
    action = data["action"]
    if action == "send":
        if draft["changed"]:
            raise Conflict("다른 화면에서 견적을 먼저 바꿨습니다.")
        related, = db.execute("""INSERT INTO quote_send(quote_id,revision,sender)
                                 VALUES(%s,%s,%s) RETURNING id""", (eid, revision, actor)).fetchone()
        if draft["status"] in ("발행 완료", "발송 완료") and revision == draft["revision"]:
            db.execute("UPDATE quote SET version=version+1 WHERE id=%s", (eid,))
    else:
        reason = read_reason(data["reason"], "되돌리는 사유")
        seen = data.get("orders", [])
        if type(seen) is not list or any(type(n) is not int for n in seen):
            raise ValueError
        sid = data.get("send_id")
        if type(sid) is not int:
            raise ValueError
        orders = db.execute("""SELECT id,number FROM sales_order WHERE id IN
                               (SELECT order_id FROM order_model WHERE estimate_id=%s AND revision=%s)
                               ORDER BY id DESC""", (eid, revision)).fetchall()
        added = [number or "번호 없음" for oid, number in orders if oid not in seen]
        if added:
            raise Conflict(f"이 리비전으로 올린 발주가 더 있어 되돌리지 않았습니다: {', '.join(added)}. 발주 번호를 확인하고 다시 눌러 주세요.",
                           orders=[{"id": oid, "number": number} for oid, number in orders])
        result = db.execute("""INSERT INTO quote_unsend(quote_id,revision,send_id,sent,reason,actor)
                               SELECT quote_id,revision,id,sent,%s,%s FROM quote_send s
                               WHERE quote_id=%s AND revision=%s AND id=%s
                               AND NOT EXISTS(SELECT 1 FROM quote_unsend u WHERE u.send_id=s.id)
                               RETURNING id""", (reason, actor, eid, revision, sid)).fetchone()
        if not result:
            raise Conflict("다른 화면에서 이 발신 기록을 먼저 바꿨습니다. 새로고침해 확인해 주세요.")
        related, = result
    refresh_sent(db, eid, revision)
    if record is not None:
        record(db, "estimate", eid, action, related=related)


def change_status(db, data, *, record=None, actor=None):
    with db.transaction():
        return transition(db, data, record=record, actor=actor)


def transition(db, data, *, record, actor):
    eid, action = data["estimate"], data["action"]
    if action in ("send", "unsend"):
        return dispatch(db, data, record=record, actor=actor)

    if action == "complete":
        if set(data) - {"estimate", "action", "version", "revision", "reason"}:
            raise ValueError
        if publication.replay(db, "estimate", eid, data["version"]):
            return
        draft = lock_draft(db, eid, data["version"])
        if not draft["sheet"]:
            raise ValueError
        if draft["reanalysis"]:
            raise Conflict("재분석 판단과 분석 후 가격 확인을 먼저 마쳐 주세요.")
        check_complete(draft["sheet"]["rows"])
        draft["sheet"].pop("removed_items", None)
        draft["sheet"].pop("removed_prices", None)
        products = customer_products(db, draft["customer"])
        linked = set()
        for row in draft["sheet"]["rows"]:
            pid = None if row.get("fee") else link_product(row, products)
            if pid is not None:
                linked.add(pid)
                # 이름으로 이은 제품은 번호를 적어 둔다. 나중에 제품의 이름을 바꾸거나 같은 이름의 제품을 더해도 같은 제품이다.
                if "product" not in row and row.get("quote_item"):
                    # 이름으로 처음 연결하는 경우 양식과 품목의 제품·세부 사양을 함께 확정한다.
                    spec = {k: row["spec"].get(k) if row["spec"].get(k) is not None else products[pid][k]
                            for k in MODEL_FIELDS}
                    db.execute("""UPDATE quote_item SET product_id=%s,spec=%s
                                  WHERE quote_id=%s AND id=%s AND product_id IS NULL""",
                               (pid, Jsonb(spec), eid, row["quote_item"]))
                    row["spec"] = spec
                row.setdefault("product", pid)
        # 잠근 뒤에 읽은 사양을 남긴다. 그사이 삭제가 먼저 끝났으면 없는 제품의 번호를 남기지 않는다.
        specs = lock_products(db, draft["customer"], linked)
        if len(specs) != len(linked):
            raise Conflict("그사이 견적서에 이어진 제품이 삭제되었습니다. 새로고침해 확인한 뒤 다시 완료해 주세요.")
        # 견적서에 없는 세부 사양도 나중에 제품을 고치기 전의 값으로 발주를 받도록 함께 남긴다.
        from migrations.order_prices_0040 import index_revision

        revision = (draft["revision"] or 0) + 1
        # 편집 중 원본이 바뀌더라도 이미 발행한 줄의 분석 근거는 그대로 유지한다.
        proofs = {str(i): source for i, source in db.execute("""
            SELECT id,analysis_source FROM quote_item WHERE quote_id=%s AND NOT sales_removed
            AND confirmed_at IS NOT NULL AND analysis_result IN ('완료','승계')""", (eid,))}
        issued = draft["sheet"]
        issued.pop("analysis", None)
        if proofs:
            issued["analysis"] = proofs
        extensions = publication.prepare(db, "estimate", eid, issued, issue=True)
        number, = db.execute("SELECT number FROM quote WHERE id=%s", (eid,)).fetchone()
        if not number:
            number = next_number(db, "estimate_counter", "E-")
            db.execute("UPDATE quote SET number=%s WHERE id=%s", (number, eid))
        # 주소록이 아니라 이 견적에 적힌 거래처를 남긴다.
        written, = db.execute("SELECT party FROM quote WHERE id=%s", (eid,)).fetchone()
        frozen = publication.snapshot(db, "estimate", eid, revision, data["version"], actor, number,
                                      {"sheet": issued, "specs": specs, "customer_id": draft["customer"],
                                       "company": written["customer"], "contact": written["person"], "phone": written["phone"],
                                       "email": written["email"]}, extensions)
        db.execute("INSERT INTO quote_revision(quote_id,revision,sheet,specs,publication) VALUES(%s,%s,%s,%s,%s)",
                   (eid, revision, Jsonb(issued), Jsonb(specs), frozen))
        index_revision(db, eid, revision, issued)
        db.execute("UPDATE quote SET revision_analysis=NULL,drafting=false,stage='발행 완료',version=version+1,sheet=%s WHERE id=%s", (Jsonb(draft["sheet"]), eid))
        if record is not None:
            record(db, "estimate", eid, action)
        return
    estimate = lock_estimate(db, eid, data["version"])
    if action in ("decide", "confirm_prices"):
        return reanalysis.decide(db, eid, estimate, data, record)
    status, revision = estimate["status"], estimate["revision"]
    allowed = {
        "start": status == "견적 대기",
        "cancel": status in EDITABLE and not revision,
        "resume": status == "취소" and estimate["stage"] not in ("접수", "분석 중"),
        "revise": status in ("발행 완료", "발송 완료") and revision,
        "discard": status in (*EDITABLE, "분석 중") and revision,
    }
    if action not in allowed:
        raise ValueError
    if not allowed[action] or estimate["changed"]:
        raise Conflict("현재 단계에서 처리할 수 없습니다. 새로고침해 확인해 주세요.")
    if action in ("cancel", "resume"):
        reason = read_cancel_reason(data.get("reason", "")) if action == "cancel" else ""
        db.execute("UPDATE quote SET canceled=%s,cancel_reason=%s,version=version+1 WHERE id=%s",
                   (action == "cancel", reason, eid))
        if action == "resume" and revision:
            # 전환 전에 취소된 발행 건만 해당한다. 진행 중이던 개정 양식을 발행본으로 간주하지 않는다.
            db.execute("""UPDATE quote q SET sheet=r.sheet,drafting=false,
                          extensions=coalesce(r.publication->'extensions','{}'::jsonb) FROM quote_revision r
                          WHERE q.id=%s AND r.quote_id=q.id AND r.revision=%s""", (eid, revision))
    elif action == "discard":
        reanalysis.restore_links(db, eid)
        db.execute("""UPDATE quote q SET sheet=r.sheet,drafting=false,version=version+1,
                      extensions=coalesce(r.publication->'extensions','{}'::jsonb),
                      stage=CASE WHEN r.sent IS NULL THEN '발행 완료' ELSE '발송 완료' END
                      FROM quote_revision r WHERE q.id=%s AND r.quote_id=q.id AND r.revision=%s""", (eid, revision))
    else:
        db.execute("UPDATE quote SET stage='작성 중',drafting=true,version=version+1 WHERE id=%s", (eid,))
    if action in ("revise", "discard"):
        document, = db.execute("SELECT sheet FROM quote WHERE id=%s", (eid,)).fetchone()
        if document and ("prices" not in document or action == "discard"):
            sync(db, eid, document, legacy="prices" not in document, restore=True)
            db.execute("UPDATE quote SET sheet=%s WHERE id=%s", (Jsonb(document), eid))
        if action == "revise":
            reanalysis.start_revision(db, eid)
        else:
            reanalysis.restore(db, eid)
    if record is not None:
        record(db, "estimate", eid, action)


def copy(db, eid, *, record=None):
    """저장한 내용을 새 번호의 견적서로 복사한다. 작성일은 오늘로 바꾼다."""
    if type(eid) is not int:
        raise ValueError
    source = db.execute("""SELECT sheet,customer_id,party FROM quote WHERE id=%s AND NOT canceled
                           AND stage NOT IN ('접수','분석 중') FOR SHARE""", (eid,)).fetchone()
    if not source or not source[0]:
        raise Conflict("복사할 수 없는 견적입니다.")
    customers.open_customer(db, source[1])

    document = source[0]
    document.pop("removed_items", None)
    document.pop("analysis", None)
    document["head"]["date"] = today(db)
    # 복사한 견적서는 수주 모델과 잇지 않는다.
    kinds = dict(db.execute("SELECT id,type FROM quote_item WHERE quote_id=%s", (eid,)))
    for row in document["rows"]:
        row.pop("order_model", None)
        if row.get("quote_item") in kinds:
            row["_copied_type"] = kinds[row["quote_item"]]
    return insert(db, None, document, source[1], written=party.carry(db, *source[1:]), copied_from=eid, record=record)


def lock_linkable(db, eid):
    """메일을 잇고 뺄 수 있는 견적인지 본다. 연결은 견적서의 내용이 아니므로 취소한 견적만 막는다."""
    if type(eid) is not int:
        raise ValueError
    found = db.execute("SELECT canceled FROM quote WHERE id=%s FOR UPDATE", (eid,)).fetchone()
    if not found:
        raise Conflict("견적을 찾을 수 없습니다.")
    if found[0]:
        raise Conflict("취소한 견적의 메일 연결은 바꿀 수 없습니다. 새로고침해 확인해 주세요.")


def correct_party(db, data, *, record=None):
    """견적에 적힌 담당자 정보만 바로잡는다. 접수부터 발송까지 할 수 있고 이미 발행한 견적서는 바뀌지 않는다."""
    qid, version = data["quote"], data["version"]
    if type(qid) is not int or type(version) is not int:
        raise ValueError
    found = db.execute("SELECT canceled,version FROM quote WHERE id=%s FOR UPDATE", (qid,)).fetchone()
    if not found or found[1] != version:
        raise Conflict("다른 화면에서 이 견적을 먼저 바꿨습니다. 새로고침해 확인해 주세요.")
    if found[0]:
        raise Conflict("취소한 견적의 담당자는 고칠 수 없습니다. 새로고침해 확인해 주세요.")
    party.correct(db, "quote", qid, data, record=record)


def link_mail(db, data, *, record=None):
    """견적에 메일을 잇거나 메모를 고치거나 뺀다."""
    return mail.link_mail(db, "estimate", data["estimate"], data, lock=lock_linkable, record=record)


def product_row(db, eid, pid):
    """같은 고객사의 제품을 견적서의 한 줄로 바꾼다. 수량과 단가는 비워 둔다.

    ARRAY와 KIT 크기는 이 견적서의 견적요청에 든 제품이면 그 값, 아니면 취소하지 않은 가장 최근 견적요청의 값이다.
    구분은 이 견적요청에 든 제품이면 그 값이고 아니면 반복이다."""
    with db.cursor(row_factory=dict_row) as cursor:
        product = cursor.execute("""
            SELECT p.*,i.array_none,i.array_cols,i.array_rows,i.kit_width,i.kit_height,NULL AS combo,
                   i.quote_id IS NULL AS never,CASE WHEN i.quote_id=e.quote_id THEN i.type ELSE '반복' END AS type
            FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id
            JOIN product p ON p.customer_id=coalesce(q.customer_id,e.customer_id)
            LEFT JOIN LATERAL (
                SELECT l.* FROM quote_item l JOIN quote o ON o.id=l.quote_id WHERE l.product_id=p.id AND NOT l.sales_removed AND NOT o.canceled
                ORDER BY (o.id=e.quote_id) DESC NULLS LAST,o.id DESC,l.id DESC LIMIT 1
            ) i ON true WHERE e.id=%s AND p.id=%s
        """, (eid, pid)).fetchone()
    if not product:
        raise LookupError
    if product["never"]:
        # 견적요청에 넣은 적이 없으면 견적요청에서처럼 1×1로 시작한다.
        product.update(array_none=False, array_cols=1, array_rows=1)
    return sheet.product_rows([product])[0]


def order_rows(models, lines=None):
    """실제 발주 사양으로 작성한다. 한 발주에서 함께 고른 공통 가격은 한 조합으로 복원한다."""
    groups = {}
    for model in models:
        key = (model["estimate_id"], model["revision"], model["quote_item_id"], model["price_id"])
        line = (lines or {}).get(key)
        group = model["id"]
        if line and line["combo_id"]:
            spec = model["spec"]
            group = (model["order_id"], key[0], key[1], key[3], spec.get("kit_width"), spec.get("kit_height"))
        groups.setdefault(group, []).append(model)
    # 구성품이 겹치거나 빠진 묶음은 공통 수량을 추정하지 않고 각 발주 줄을 보존한다.
    members = {}
    for (eid, rev, iid, price), line in (lines or {}).items():
        if line["combo_id"]:
            members.setdefault((eid, rev, price), set()).add(iid)
    layouts, participation = {}, {}
    for key, group in groups.items():
        items = {m["quote_item_id"] for m in group}
        specs = frozenset(signature(m["product_id"], m["spec"], [m["spec"].get(k) for k in
                          ("array_none", "array_cols", "array_rows")]) for m in group)
        layout = None
        if (isinstance(key, tuple) and len(items) == len(specs) == len(group)
                and items == members[key[1:4]]):
            layout = (specs, key[4:])
        layouts[key] = layout
        for spec in specs:
            participation.setdefault(spec, set()).add(layout)
    parts = []
    for key, group in groups.items():
        layout = layouts[key]
        compatible = layout and all(len(participation[s]) == 1 for s in layout[0])
        combo = len(parts) + 1 if compatible else None
        for model in group:
            part = {**model["spec"], "id": model["product_id"], "type": model["type"], "combo": combo,
                    "quantity": model["quantity"], "order_model": model["id"], "spec": model["spec"]}
            parts.append(part)
    rows = sheet.product_rows(parts)
    for row, part in zip(rows, parts):
        row["spec"] = {k: part["spec"].get(k) for k in MODEL_FIELDS}
        if row.get("combo") and "kit" in row.get("merged", ()):
            row["merged"].extend(["price", "amount"])
    return rows


def check_analyzed(models):
    """견적서는 그 순간의 사양을 복사하므로 분석 중인 모델은 넣지 않는다."""
    waiting = [model["spec"]["name"] for model in models if model["analysis"] == "분석"]
    if waiting:
        raise Conflict("제품 분석이 끝나지 않은 모델은 견적서에 넣을 수 없습니다: " + ", ".join(waiting))


def order_model_row(db, eid, mid):
    """견적서와 같은 고객사의 수주 모델을 견적서의 한 줄로 바꾼다."""
    with db.cursor(row_factory=dict_row) as cursor:
        model = cursor.execute("""
            SELECT m.* FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id
            JOIN sales_order o ON o.customer_id=coalesce(q.customer_id,e.customer_id)
            JOIN order_model m ON m.order_id=o.id WHERE e.id=%s AND m.id=%s AND m.status<>'취소'
        """, (eid, mid)).fetchone()
    if not model:
        raise LookupError
    check_analyzed([model])
    return order_rows([model])[0]


def ordered_party(db, customer, ids):
    """발주로 만드는 견적에 남길 거래처. 담당자는 이름을 적은 발주 가운데 먼저 올린 것의 담당자다.

    없으면 가장 먼저 이은 받은 메일의 보낸 사람이다. 그 주소를 고객사의 담당자로 저장했으면 저장한 이름과 전화를 쓴다."""
    with db.cursor(row_factory=dict_row) as cursor:
        found = cursor.execute("""SELECT party->>'person' AS person,party->>'email' AS email,party->>'phone' AS phone
                                  FROM sales_order WHERE id=ANY(%s) AND party->>'person'<>'' ORDER BY id LIMIT 1""", (ids,)).fetchone()
        found = found or cursor.execute("""
            SELECT coalesce(nullif(k.name,''),m.sender) AS person,coalesce(btrim(m.sender_address),'') AS email,coalesce(k.phone,'') AS phone
            FROM order_mail l JOIN mail m ON m.id=l.mid
            LEFT JOIN (customer_contact k JOIN customer c ON c.id=k.customer_id AND c.active AND k.active)
                   ON k.customer_id=%s AND k.address=lower(btrim(m.sender_address)) AND k.address<>''
            WHERE l.order_id=ANY(%s) AND coalesce(nullif(k.name,''),m.sender) IS NOT NULL
            AND NOT EXISTS(SELECT 1 FROM mailbox_entry b WHERE b.mid=m.id AND b.mailbox='staff' AND b.sent) ORDER BY l.linked,l.mid LIMIT 1
        """, (customer, ids)).fetchone()
    return party.carry(db, customer, found) if found else customers.party(db, customer)


def from_orders(db, ids, *, record=None):
    """수주 목록에서 고른 모델로 견적서를 만들고 그 발주의 메일을 함께 잇는다."""
    if not isinstance(ids, list) or not ids or any(type(n) is not int for n in ids) or len(set(ids)) != len(ids):
        raise ValueError
    # 만드는 동안 모델을 고치거나 취소하지 못하게 발주를 잠근 뒤 읽는다.
    db.execute("""SELECT 1 FROM sales_order WHERE id IN (SELECT order_id FROM order_model WHERE id=ANY(%s))
                  ORDER BY id FOR SHARE""", (ids,))
    with db.cursor(row_factory=dict_row) as cursor:
        models = cursor.execute("""
            SELECT m.*,o.customer_id,c.name AS company FROM order_model m JOIN sales_order o ON o.id=m.order_id
            JOIN customer c ON c.id=o.customer_id WHERE m.id=ANY(%s) ORDER BY m.id
        """, (ids,)).fetchall()
    if len(models) != len(ids):
        raise Conflict("다른 화면에서 삭제한 모델이 있습니다. 새로고침해 확인해 주세요.")
    companies = list(dict.fromkeys(model["company"] for model in models))
    if len(companies) > 1:
        raise Invalid("고객사가 다른 모델은 견적서 한 장에 넣을 수 없습니다: " + ", ".join(companies))
    canceled = [model["spec"]["name"] for model in models if model["status"] == "취소"]
    eligible = [m for m in models if m["status"] != "취소" and m["analysis"] != "분석"]
    if not eligible:
        if canceled:
            raise Conflict("취소한 모델은 견적서에 넣을 수 없습니다: " + ", ".join(canceled))
        check_analyzed(models)
    models = eligible
    lines = basis.load(db, {m["estimate_id"] for m in models if m["price_id"]})
    orders = list({model["order_id"] for model in models})
    written = ordered_party(db, models[0]["customer_id"], orders)
    eid = insert(db, None, new_document(db, written["customer"], written["person"], written["phone"], order_rows(models, lines)),
                 models[0]["customer_id"], written=written, record=record)
    db.execute("INSERT INTO quote_mail(quote_id,mid) SELECT DISTINCT %s::bigint,mid FROM order_mail WHERE order_id=ANY(%s)",
               (eid, orders))
    return eid


def customer_products(db, customer):
    """고객사의 제품 번호와 사양."""
    with db.cursor(row_factory=dict_row) as cursor:
        return {row.pop("id"): row for row in cursor.execute(
            f"SELECT id,{','.join(MODEL_FIELDS)} FROM product WHERE customer_id=%s", (customer,)).fetchall()}


def lock_products(db, customer, ids):
    """견적서에 이을 제품을 제품 삭제와 겹치지 않게 잠그고 번호와 사양을 읽는다. 이미 삭제했거나 다른 고객사의 제품이면 빠진다."""
    with db.cursor(row_factory=dict_row) as cursor:
        return {row.pop("id"): row for row in cursor.execute(f"""
            SELECT id,{','.join(MODEL_FIELDS)} FROM product WHERE id=ANY(%s) AND customer_id=%s ORDER BY id FOR SHARE
        """, (list(ids), customer)).fetchall()}


def link_product(row, products):
    """견적서의 줄에 이어진 제품. 이어지지 않은 줄은 같은 이름의 제품이 하나일 때만 잇는다."""
    pid = row.get("product")
    if pid in products:
        return pid
    same = [key for key, product in products.items() if product["name"] == sheet.text(row, "model").strip()]
    return same[0] if len(same) == 1 else None


def shown(value):
    value = "없음" if value is None else sheet.plain_number(value) if isinstance(value, (int, float)) else value
    return value if len(value) <= 40 else value[:40] + "…"


def changes_since(spec, quoted, product):
    """견적한 뒤에 바뀐 제품의 항목. spec은 발주에 넣을 값, quoted와 product는 견적할 때와 지금의 제품이다."""
    return [f"{name} {shown(spec[key])} (지금 {shown(product[key])})" for key, name in FIELD_NAMES.items()
            if quoted[key] != product[key] and spec[key] != product[key]]


def models(db, eid, revision=None):
    """완료한 견적서의 모델을 발주 화면에 넣을 값으로 바꾼다. 별도 비용은 빼고, 읽지 못한 칸은 비우고 알린다.

    리비전을 정하지 않으면 마지막으로 보낸 것, 보낸 것이 없으면 마지막으로 완료한 것이다. 새 리비전을 작성하는 중이어도 된다."""
    with db.cursor(row_factory=dict_row) as cursor:
        estimate = cursor.execute(f"""
            SELECT e.sheet IS NULL AS from_kits,coalesce(q.customer_id,e.customer_id) AS customer,{STATUS}
            FROM estimate e LEFT JOIN quote q ON q.id=e.quote_id {LATEST_REVISION} WHERE e.id=%s
        """, (eid,)).fetchone()
        if not estimate:
            raise LookupError
        chosen = cursor.execute("""SELECT revision,sheet,specs FROM estimate_revision WHERE estimate_id=%(id)s AND revision=coalesce(%(revision)s,revision)
                                   ORDER BY sent IS NULL,revision DESC LIMIT 1""", {"id": eid, "revision": revision}).fetchone()
        if estimate["status"] == "취소" or not chosen and (revision or not estimate["from_kits"]):
            raise Conflict("완료하거나 발신한 견적서만 불러올 수 있습니다. 새로고침해 확인해 주세요.")
        kits = [] if chosen else cursor.execute(
            "SELECT name,quantity,composition FROM estimate_item WHERE estimate_id=%s ORDER BY id", (eid,)).fetchall()
    products = customer_products(db, estimate["customer"])
    # 이전 키트 견적서의 구성은 특이사항에 적는다.
    rows = chosen["sheet"]["rows"] if chosen else [
        {"cells": {"model": kit["name"], "pcs": str(kit["quantity"]), "note": kit["composition"][:MAX_TEXT]}} for kit in kits]
    specs = chosen and chosen["specs"]
    prices = basis.load(db, {eid}) if chosen else {}
    models, notices = [], []
    for i, row in enumerate(rows):
        if row.get("fee"):
            continue
        pid = link_product(row, products)
        # 견적할 때의 제품 사양에 견적서의 값을 덮어쓴다. 그때의 사양이 없으면 지금 제품의 값이다.
        # 줄에 적힌 제품으로 먼저 찾는다. 그 제품을 지우고 같은 이름으로 다시 만들었으면 지금 이은 제품과 다르다.
        quoted = row.get("spec") or (specs or {}).get(str(row.get("product"))) or (specs or {}).get(str(pid))
        if quoted:
            quoted = {key: quoted.get(key) for key in MODEL_FIELDS}
        kind, spec, quantity, unread = sheet.order_model(rows, i, quoted or products.get(pid) or dict.fromkeys(MODEL_FIELDS))
        models.append({"product_id": pid, "type": kind if kind in ITEM_TYPES else "반복" if pid else "신규", "spec": spec,
                       "quantity": quantity, "estimate_id": eid, "revision": chosen and chosen["revision"]})
        if chosen:
            key = (eid, chosen["revision"], row.get("quote_item"), row.get("price_id"))
            if key in prices:
                price = prices[key]
                # 품목별 단가를 쓴 조합도 발행 당시의 공통 KIT와 구성원 ARRAY를 사용한다.
                spec.update({key: price["spec"][key] for key in DIMENSIONS})
                models[-1].update(quote_item_id=key[2], price_id=key[3], price_line=basis.display(price))
        line = f"{i + 1}번 줄 {spec['name']}".strip()
        changed = changes_since(spec, quoted, products[pid]) if quoted and pid else []
        if changed:
            notices.append(f"{line}: 견적한 뒤에 제품이 바뀌어 견적할 때의 값을 넣었습니다. " + ", ".join(changed))
        if specs is not None and pid and not quoted:
            notices.append(f"{line}: 견적을 완료할 때 이어진 제품이 없어 견적서에 없는 사양은 지금 제품의 값을 넣었습니다. 확인해 주세요.")
        notices += [f"{i + 1}번 줄의 {name} 읽지 못해 비웠습니다: {value}" for name, value in unread]
    for start, end in sheet.combo_blocks(rows):
        if sheet.text(rows[start], "kit_size") and not rows[start].get("price_id"):
            notices.append(f"{start + 1}~{end}번 줄은 조합이라 낱개 모델로 넣고 KIT 크기를 비웠습니다.")
    if chosen and specs is None and any(model["product_id"] for model in models):
        notices.append("완료할 때의 세부 사양이 저장되지 않은 이전 견적서라 견적서에 없는 사양은 지금 제품의 값을 넣었습니다. 확인해 주세요.")
    return {"models": models, "notices": notices}


def today(db):
    return db.execute("SELECT to_char(CURRENT_TIMESTAMP AT TIME ZONE 'Asia/Seoul','YYYY-MM-DD')").fetchone()[0]


def new_document(db, company, person, phone, rows):
    return {"head": {"date": today(db), "company": company, "person": person, "contact": phone,
                     "valid_days": "3", "valid_off": False, "notice": ""}, "rows": rows}


def create(db, data, *, record=None, authorize=None):
    if "copy" in data:
        return copy(db, data["copy"], record=record)
    if "order_models" in data:
        return from_orders(db, data["order_models"], record=record)
    if "customer" in data:
        # 견적요청 없이 고객사만 정해 빈 견적서를 만든다.
        customer = data["customer"]
        if type(customer) is not int:
            raise ValueError
        company = customers.open_customer(db, customer)
        # 고른 담당자는 견적서에 글자로만 남긴다.
        person = data.get("contact_id")
        named = ("", "") if person is None else customers.choose_contact(db, customer, person)
        return insert(db, None, new_document(db, company["name"], *named, []), customer, written=customers.party(db, customer, person), record=record)
    with db.transaction():
        pending = confirm_items(db, data, record=record, authorize=authorize)
        if pending:
            qid = data["quote"]
            document, = db.execute("SELECT sheet FROM quote WHERE id=%s", (qid,)).fetchone()
            return reanalysis.handback(db, qid, document, pending, record=record)
        eid = draft_from_items(db, data["quote"], record=record)
        if record is not None:
            record(db, "quote", data["quote"], "handoff", related=eid)
        return eid


def draft_from_items(db, qid, *, record=None):
    """확정한 요청의 품목을 영업 양식에 복사한다. 의뢰와 권한 검사는 호출자가 맡는다."""
    lock_open_quote(db, qid)
    # 이후 제품이나 요청을 고쳐도 견적서가 바뀌지 않도록 지금 값을 복사한다. 표에 보이지 않는 세부 사양도 품목별로 남긴다.
    # 업체명과 담당자는 견적에 적힌 거래처로 채워 두고 견적서에서 고친다. 적힌 담당자가 없으면 보낸 사람(담당자로 저장했으면 그 이름과 전화)이다.
    with db.cursor(row_factory=dict_row) as cursor:
        items = cursor.execute(f"""
            SELECT i.product_id AS id,i.id AS quote_item,i.spec,i.type,
                   i.array_none,i.array_cols,i.array_rows,i.combo_id AS combo,
                   CASE WHEN c.id IS NULL THEN i.kit_width ELSE c.kit_width END AS kit_width,
                   CASE WHEN c.id IS NULL THEN i.kit_height ELSE c.kit_height END AS kit_height
            FROM quote_item i LEFT JOIN quote_combo c ON c.id=i.combo_id
            WHERE i.quote_id=%s ORDER BY {ITEM_ORDER}
        """, (qid,)).fetchall()
    for item in items:
        item.update(item["spec"])
    if not items:
        raise Invalid("견적요청에 제품을 추가해 주세요.")
    written, sender, phone = db.execute("""
        SELECT q.party,coalesce(nullif(k.name,''),m.sender,''),coalesce(k.phone,'') FROM quote q JOIN mail m ON m.id=q.mid
        JOIN customer c ON c.id=q.customer_id
        LEFT JOIN customer_contact k ON k.customer_id=c.id AND k.address=lower(btrim(m.sender_address)) AND k.address<>'' AND k.active AND c.active WHERE q.id=%s
    """, (qid,)).fetchone()
    # 담당자를 적었으면 전화가 비어 있어도 보낸 사람의 전화로 채우지 않는다.
    person = (written["person"], written["phone"]) if written["person"] else (sender, written["phone"] or phone)
    return insert(db, qid, new_document(db, written["customer"], *person, sheet.product_rows(items)), record=record)


def display_prices(prices, rows=()):
    """브라우저의 JSON 정수 정밀도를 넘는 수량·단가·공급가액만 십진 문자열로 보낸다."""
    # 0040 이전 자료에서는 원본을 고치지 않고 발행 줄에 남긴 수주 번호로 출처를 복원한다.
    sources = {}
    for row in rows:
        if row.get("order_model") and row.get("price_id"):
            sources.setdefault(row["price_id"], {})[row["order_model"]] = None
    result = []
    for price in prices:
        line = price.copy()
        if line.get("id") in sources:
            line.setdefault("sources", list(sources[line["id"]]))
        for field in ("quantity", "price", "amount"):
            n = line.get(field)
            if isinstance(n, int) and abs(n) >= 2**53:
                line[field] = str(n)
        result.append(line)
    return result


def save_sheet(db, data, *, record=None):
    eid = data["estimate"]
    document = {"head": sheet.read_head(data["head"]), "rows": sheet.read_rows(data["rows"])}
    with db.transaction():
        draft = lock_draft(db, eid, data["version"])
        if not draft["sheet"]:
            raise ValueError
        # 제품 삭제와 겹치지 않도록 줄에 연결한 제품을 잠근다. 발주의 저장과 분석처럼 제품을 발주 모델보다 먼저 잠근다.
        products = {row["product"] for row in document["rows"] if "product" in row}
        if len(lock_products(db, draft["customer"], products)) != len(products):
            raise ValueError
        # 그 사이 삭제한 수주 모델과의 연결은 버린다. 견적서의 내용은 그대로다.
        linked = [row["order_model"] for row in document["rows"] if "order_model" in row]
        kept = {mid: (pid, spec, status, analysis) for mid, pid, spec, status, analysis in db.execute("""
            SELECT m.id,m.product_id,m.spec,m.status,m.analysis FROM order_model m JOIN sales_order o ON o.id=m.order_id
            WHERE m.id=ANY(%s) AND o.customer_id=%s ORDER BY m.id FOR SHARE OF m""", (linked, draft["customer"]))}
        prior = {r.get("order_model") for r in draft["sheet"]["rows"]}
        for row in document["rows"]:
            if row.get("order_model") not in kept:
                row.pop("order_model", None)
            elif row["order_model"] not in prior:
                pid, spec, status, analysis = kept[row["order_model"]]
                if status == "취소" or analysis == "분석":
                    raise Conflict("취소했거나 제품 분석이 끝나지 않은 모델입니다.")
                if row.get("product") == pid and not row.get("quote_item"):
                    row["spec"] = {k: spec.get(k) for k in MODEL_FIELDS}
        before = reanalysis.snapshot(db, eid)
        sync(db, eid, document, previous=draft["sheet"], prepare=reanalysis.cleared_fields)
        publication.prepare(db, "estimate", eid, document, data.get("extensions"))
        pending = reanalysis.collect(db, eid, before, draft["reanalysis"], record=record)
        db.execute("UPDATE quote SET stage='작성 중',version=version+1,sheet=%s WHERE id=%s", (Jsonb(document), eid))
        if (draft["sheet"] != document or draft["status"] == "견적 대기") and record is not None:
            record(db, "estimate", eid, "sheet")
        if data.get("return_rows") is True:
            return {"rows": document["rows"], "prices": display_prices(document.get("prices", [])),
                    "reanalysis": pending}


def save_prices(db, data, *, record=None):
    eid, lines = data["estimate"], data["lines"]
    if not isinstance(lines, list) or not lines:
        raise ValueError
    with db.transaction():
        # 삭제와 같은 견적서 행을 잠근다. 이전 버전의 변경은 거부한다. 키트 견적서는 수주 뒤에도 고칠 수 있다.
        estimate = lock_estimate(db, eid, data["version"])
        if estimate["changed"] or estimate["sheet"] or estimate["status"] == "취소":
            raise Conflict
        db.execute("""UPDATE quote SET stage=CASE WHEN stage='견적 대기' THEN '작성 중' ELSE stage END,
                      version=version+1 WHERE id=%s""", (eid,))
        changed = save_lines(db, eid, estimate["customer"], lines)
        if (changed or estimate["status"] == "견적 대기") and record is not None:
            record(db, "estimate", eid, "prices")


def line_values(line):
    qty, price = line["quantity"], line["price"]
    if type(qty) is not int or not 1 <= qty <= MAX_INTEGER:
        raise ValueError
    if price is not None and (type(price) is not int or not 0 <= price <= MAX_INTEGER):
        raise ValueError
    return qty, price


def save_lines(db, eid, customer_id, lines):
    existing = {kid: (line, qty, price) for kid, line, qty, price in db.execute(
        "SELECT kit_id,id,quantity,price FROM estimate_item WHERE estimate_id=%s", (eid,))}
    changed = False
    used = set()
    for line in lines:
        kid = line["kit_id"]
        qty, price = line_values(line)
        if type(kid) is not int or kid in used:
            raise ValueError
        used.add(kid)
        if kid in existing:
            line_id, old_qty, old_price = existing[kid]
            if (qty, price) != (old_qty, old_price):
                db.execute("UPDATE estimate_item SET quantity=%s,price=%s WHERE id=%s", (qty, price, line_id))
                changed = True
        else:
            if not db.execute("SELECT 1 FROM kit WHERE id=%s AND customer_id=%s FOR SHARE",
                              (kid, customer_id)).fetchone():
                raise ValueError
            if line["parts"] != parts(db,kid):
                raise ValueError
            insert_line(db,eid,kid,qty,price)
            changed = True
    for kid in existing.keys()-used:
        db.execute("DELETE FROM estimate_item WHERE id=%s", (existing[kid][0],))
    return changed or used != existing.keys()


def catalog(db):
    """분석 중인 요청을 제외한 영업 목록과 주소 이관 정보."""
    with db.cursor(row_factory=dict_row) as cursor:
        result = {
            "estimates": cursor.execute(f"""SELECT e.id,e.quote_id,e.created,e.version,e.number,q.extensions,e.sheet,e.canceled,
                                                e.drafting,q.reanalysis,q.review_version,q.customer_id,q.party,e.analyzed,e.stage,q.mid,q.legacy_number,q.copied_from,q.cancel_reason,{STATUS}
                                            FROM estimate e JOIN quote q ON q.id=e.id ORDER BY e.id DESC""").fetchall(),
            "price_reviews": cursor.execute("SELECT quote_id,position,reason FROM quote_price_review ORDER BY quote_id,position").fetchall(),
            "estimate_map": cursor.execute("SELECT estimate_id,quote_id FROM legacy_estimate_map ORDER BY estimate_id").fetchall(),
            "revisions": cursor.execute("""SELECT quote_id AS estimate_id,revision,
                                                   coalesce(publication#>'{document,sheet}',sheet) AS sheet,
                                                   completed,sent,publication FROM quote_revision
                                           ORDER BY quote_id,revision DESC""").fetchall(),
            "sends": cursor.execute("SELECT id,quote_id AS estimate_id,revision,sent,sender FROM quote_send ORDER BY id").fetchall(),
            "unsends": cursor.execute("SELECT id,quote_id AS estimate_id,revision,send_id,sent,undone,reason,actor FROM quote_unsend ORDER BY id").fetchall(),
            "mails": cursor.execute("""SELECT l.quote_id AS estimate_id,l.mid,l.note,l.xmin::text AS version,
                                        l.mid IS NOT DISTINCT FROM q.mid AS original
                                        FROM quote_mail l JOIN quote q ON q.id=l.quote_id ORDER BY l.quote_id,l.mid""").fetchall(),
            "lines": cursor.execute("SELECT * FROM estimate_item ORDER BY id").fetchall(),
        }
    for group in ("estimates", "revisions"):
        for row in result[group]:
            document = row["sheet"]
            if document and "prices" in document:
                document["prices"] = display_prices(document["prices"], document.get("rows", ()))
    return result


def deletion_info(db, rid, *, lock=False):
    from backend.quote_requests.service import deletion_info as inspect
    return inspect(db, rid, lock=lock)


def delete_estimate(db, rid, count, *, record=None):
    info = deletion_info(db, rid)
    return (409, info) if info else (404, {})
