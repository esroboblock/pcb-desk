"""견적과 발주가 함께 쓰는 최초 분석 근거. 이름과 비고는 제작 사양에서 제외한다."""

# 발주 모델에는 ARRAY·KIT가 spec 안에 있고 견적 품목에는 별도 열과 조합에 있다.
ITEM_SPECS = """(i.spec - 'name' - 'note') || jsonb_build_object(
    'array_none',i.array_none,'array_cols',i.array_cols,'array_rows',i.array_rows,
    'kit_width',CASE WHEN c.id IS NULL THEN i.kit_width ELSE c.kit_width END,
    'kit_height',CASE WHEN c.id IS NULL THEN i.kit_height ELSE c.kit_height END)"""

# 0035 이전 estimate.analyzed에는 분석 완료 여부가 없다. 새 승계는 명시적으로 완료한 원본만 사용한다.
EVIDENCE = f"""
    SELECT product_id, 'order_model' AS kind, id, spec - 'name' - 'note' AS specs
    FROM order_model WHERE analysis='완료'
    UNION ALL
    SELECT i.product_id,'quote_item',i.id,{ITEM_SPECS}
    FROM quote_item i LEFT JOIN quote_combo c ON c.id=i.combo_id
    WHERE NOT i.sales_removed AND i.confirmed_at IS NOT NULL AND i.analysis_result='완료'
"""


def lock_sources(db, sources):
    """검토 저장과 인계 확정이 끝날 때까지 선택한 분석 원본의 변경을 막는다."""
    models = [s["id"] for s in sources if s["kind"] == "order_model"]
    lines = [s["id"] for s in sources if s["kind"] == "quote_item"]
    if models:
        db.execute("SELECT id FROM order_model WHERE id=ANY(%s) ORDER BY id FOR SHARE", (models,))
    if lines:
        combos = db.execute("SELECT combo_id FROM quote_item WHERE id=ANY(%s) ORDER BY id FOR SHARE", (lines,))
        db.execute("SELECT id FROM quote_combo WHERE id=ANY(%s) ORDER BY id FOR SHARE", ([c for c, in combos if c],))
