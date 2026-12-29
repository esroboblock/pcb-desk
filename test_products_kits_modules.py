"""제품/KIT 공개 서비스와 호출자 트랜잭션 계약."""
import pytest
import psycopg

import app
from conftest import seen

pytestmark = [pytest.mark.module, pytest.mark.integration]


def snapshot(db):
    return [db.execute(f'SELECT * FROM {table} ORDER BY 1').fetchall()
            for table in ('product', 'kit', 'kit_product', 'quote_item', 'quote_combo', 'business_history')]


def test_services_roundtrip_and_compatibility(db, quote):
    from backend.products import service as products
    from backend.kits import service as kits

    pid = kits.create_product(db, {'name': '공개 제품', 'width': 20, 'height': 30, 'cols': 2, 'rows': 3}, 1)
    products.update_specs(db, {'product': pid, 'width': 25, 'height': 35, 'layers': 2, 'cu_inner': '1oz', 'note': '줄\r\n둘', 'seen': seen(db, product=pid)})
    saved = next(p for p in products.list_products(db) if p['id'] == pid)
    assert (saved['width'], saved['height'], saved['cu_inner'], saved['note']) == (25, 35, None, '줄\n둘')
    kit = kits.list_kits(db)[0]
    assert (kit['width'], kit['height'], kit['items']) == (40, 90, [{'product': pid, 'quantity': 6}])
    assert app.product_specs is products.product_specs
    assert app.kit_snapshot is kits.kit_snapshot
    assert products.deletion_info(db, pid)['links'] == [{'kind': 'kits', 'id': kit['id']}]
    assert products.delete_product(db, pid, 0)[0] == 409
    assert kits.delete_kit(db, kit['id'], 0)[0] == 409
    assert kits.delete_kit(db, kit['id'], 1)[0] == 200
    assert products.delete_product(db, pid, 0)[0] == 200


def test_empty_public_lists(db):
    from backend.products import service as products
    from backend.kits import service as kits
    assert products.list_products(db) == kits.list_kits(db) == kits.list_combos(db) == []


@pytest.mark.parametrize('failure', ['reference', 'history', 'grid'])
def test_kit_replacement_failure_keeps_all_data(db, quote, failure):
    from backend.kits import service as kits
    payload = dict(name='혼합', cols=2, rows=1, width=40, height=30,
                   items=[{'product': 1, 'quantity': 1}, {'product': 3, 'quantity': 1}])
    with db.transaction():
        kid = kits.save_kit(db, payload)
    before = snapshot(db)
    changed = {**payload, 'id': kid, 'width': 50, 'seen': seen(db, kit=kid)}
    if failure == 'reference':
        changed['items'] = [{'product': 1, 'quantity': 1}, {'product': 2, 'quantity': 1}]
    if failure == 'grid':
        changed['cols'] = 3
    def broken(*args, **kwargs):
        raise RuntimeError('synthetic history failure')
    with pytest.raises((psycopg.IntegrityError, RuntimeError, ValueError)), db.transaction():
        kits.save_kit(db, changed, record=broken if failure == 'history' else None)
    assert snapshot(db) == before


def test_product_and_default_kit_share_transaction(db, quote):
    from backend.kits import service as kits
    before = snapshot(db)
    db.execute("CREATE TABLE reject_kit (id int)")
    db.execute("CREATE FUNCTION reject_kit() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'synthetic'; END $$")
    db.execute('CREATE TRIGGER reject_kit BEFORE INSERT ON kit FOR EACH ROW EXECUTE FUNCTION reject_kit()')
    with pytest.raises(psycopg.Error), db.transaction():
        kits.create_product(db, {'name': '되돌릴 제품'}, 1)
    assert snapshot(db) == before


@pytest.mark.parametrize('path', ['/', '/next/'])
@pytest.mark.parametrize('resource', ['products', 'product-specs', 'product-size', 'kits', 'quote-combos'])
def test_blueprints_identity_history_failure_and_rollback(db, quote, path, resource):
    import identity
    kid = app.save_kit(db, dict(cols=1, rows=1, width=10, height=10, items=[{'product': 1, 'quantity': 1}]))
    payloads = {
        'products': {'customer_id': 1, 'name': '생성 후 롤백'},
        'product-specs': {'product': 1, 'width': 40, 'height': 50, 'seen': seen(db, product=1)},
        'product-size': {'product': 1, 'width': 40, 'height': 50},
        'kits': {'id': kid, 'cols': 1, 'rows': 1, 'width': 40, 'height': 50, 'items': [{'product': 3, 'quantity': 1}],
                 'seen': seen(db, kit=kid)},
        'quote-combos': {'quote': quote, 'action': 'create', 'items': [1, 2]},
    }
    url = path.rstrip('/') + '/' + resource
    actor = identity.Actor('module-user', '검사자', set())
    client = app.create_app(path, user_provider=lambda: actor).test_client()
    before = snapshot(db)
    assert client.post(url, json=payloads[resource]).status_code == 403
    assert snapshot(db) == before
    actor = identity.Actor('module-user', '검사자', {'products', 'quotes'})
    db.execute("CREATE FUNCTION reject_history() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN RAISE EXCEPTION 'synthetic'; END $$")
    db.execute('CREATE TRIGGER reject_history BEFORE INSERT ON business_history FOR EACH ROW EXECUTE FUNCTION reject_history()')
    response = client.post(url, json=payloads[resource])
    assert response.status_code == 500
    assert response.json == {'message': '업무 이력을 저장하지 못했습니다.'}
    assert snapshot(db) == before
    db.execute('DROP TRIGGER reject_history ON business_history')
    response = client.post(url, json=payloads[resource])
    assert response.status_code == (201 if resource in ('products', 'kits') else 204)
    assert db.execute('SELECT actor_id FROM business_history').fetchall() == [('module-user',)]
    if response.status_code == 201:
        assert response.headers['Location'].startswith(path.rstrip('/') + '/#' + resource + '/')


def test_combo_concurrent_conflict_preserves_single_history(db, quote, web):
    from test_transactions import simultaneous
    payload = {'quote': quote, 'action': 'create', 'items': [1, 2]}
    assert simultaneous(web + '/quote-combos', payload, payload) == [204, 409]
    assert db.execute('SELECT count(*) FROM quote_combo').fetchone() == (1,)
    assert db.execute('SELECT count(DISTINCT combo_id) FROM quote_item').fetchone() == (1,)
    assert db.execute("SELECT count(*) FROM business_history WHERE action='combo_create'").fetchone() == (1,)


def test_services_have_no_reverse_or_flask_dependencies():
    import ast
    from pathlib import Path
    for area in ('products', 'kits'):
        tree = ast.parse(Path(f'backend/{area}/service.py').read_text())
        imports = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        imports += [a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names]
        assert not any(name == 'app' or name.startswith('flask') for name in imports)
        if area == 'products':
            assert not any(name.startswith('backend.kits') for name in imports)
