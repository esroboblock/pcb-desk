"""견적과 발주가 함께 쓰는 최초 분석 근거. 이름과 비고는 제작 사양에서 제외한다."""

# 발주 모델에는 ARRAY·KIT가 spec 안에 있고 견적 품목에는 별도 열과 조합에 있다.
ITEM_SPECS = """(i.spec - 'name' - 'note') || jsonb_build_object(
    'array_none',i.array_none,'array_cols',i.array_cols,'array_rows',i.array_rows,
    'kit_width',CASE WHEN c.id IS NULL THEN i.kit_width ELSE c.kit_width END,
    'kit_height',CASE WHEN c.id IS NULL THEN i.kit_height ELSE c.kit_height END)"""

# 0035 이전 자료에는 제품 번호만 있다. 새 견적서는 이 배열에 쓰지 않는다.
EVIDENCE = f"""
    SELECT product_id, 'order_model' AS kind, id, spec - 'name' - 'note' AS specs
    FROM order_model WHERE analysis='완료'
    UNION ALL
    SELECT i.product_id,'quote_item',i.id,{ITEM_SPECS}
    FROM quote_item i LEFT JOIN quote_combo c ON c.id=i.combo_id
    WHERE i.confirmed_at IS NOT NULL AND i.analysis_result='완료'
    UNION ALL
    SELECT unnest(e.analyzed),'estimate',e.id,NULL::jsonb FROM estimate e
    JOIN quote q ON q.id=e.quote_id WHERE NOT q.canceled AND NOT e.canceled
"""
