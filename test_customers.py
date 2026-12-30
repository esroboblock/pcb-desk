"""고객사 업무 서비스: 요청 문맥 없이 실제 격리 DB에서 검사한다."""
import pytest
from psycopg.rows import dict_row

import app
import identity

pytestmark = pytest.mark.module


def service():
    from backend.customers import service
    return service


def test_empty_and_missing(db):
    customers = service()
    assert customers.list_customers(db) == []
    assert customers.get_customer(db, 99) is None
    assert customers.find_customer(db, '없는 회사') is None
    assert customers.deletion_info(db, 99) is None
    assert customers.delete_customer(db, 99, 0) == (404, {})


def test_lookup_sort_and_sample_creation(db):
    customers = service()
    name = '한글 <전자> & "회사"'
    cid = customers.create_customer(db, name)
    assert customers.list_customers(db) == [{'id': cid, 'name': name, 'version': 1, 'active': True}]
    assert customers.get_customer(db, cid) == {'id': cid, 'name': name, 'version': 1, 'active': True}
    assert customers.find_customer(db, name) == cid
    assert customers.find_customer(db, name + ' ') is None
    assert customers.find_or_create_customer(db, name) == cid
    other = customers.find_or_create_customer(db, '가 회사')
    assert other != cid
    customers.create_customer(db, 'Zed')
    customers.create_customer(db, 'Able')
    # 기존 DB 정렬 계약과 비교한다. 비ASCII 정렬은 DB 로케일에 따라 다르다.
    expected = [{'id': cid, 'name': name, 'version': 1, 'active': True} for cid, name in db.execute('SELECT id,name FROM customer ORDER BY name')]
    assert len(expected) == 4
    assert customers.list_customers(db) == expected
    # 서비스 결과는 호출자의 row_factory에 의존하지 않는다.
    db.row_factory = dict_row
    assert customers.get_customer(db, cid, lock=True) == {'id': cid, 'name': name, 'version': 1, 'active': True}
    assert customers.find_customer(db, name) == cid


def test_creation_uses_callers_transaction(db):
    customers = service()
    with pytest.raises(RuntimeError), db.transaction():
        customers.create_customer(db, '롤백')
        raise RuntimeError('합성 실패')
    assert customers.list_customers(db) == []


def test_deletion_links_and_count(db, quote):
    customers = service()
    # 원래 순서와 직접 참조 계약을 보존한다. 견적요청을 통한 간접 참조는 추가하지 않는다.
    eid = app.create_estimate(db, {'customer': 1})
    db.execute("INSERT INTO sales_order(customer_id) VALUES (1)")
    assert customers.deletion_info(db, 1) == {'links': [
        {'kind': 'mail', 'id': 1}, {'kind': 'quotes', 'id': 1},
        {'kind': 'estimates', 'id': eid}, {'kind': 'orders', 'id': 1},
        {'kind': 'products', 'id': 1}, {'kind': 'products', 'id': 3}], 'count': 0}
    assert customers.delete_customer(db, 1, 0)[0] == 409
    assert {'kind': 'kits', 'id': 1} in customers.deletion_info(db, 2)['links']
    cid = customers.create_customer(db, '연결 없음')
    assert customers.deletion_info(db, cid) == {'links': [], 'count': 0}
    assert customers.delete_customer(db, cid, 1) == (409, {'links': [], 'count': 0})
    assert customers.delete_customer(db, cid, 0) == (200, {})
    assert customers.get_customer(db, cid) is None


@pytest.mark.integration
@pytest.mark.parametrize('path', ['/', '/next/'])
def test_catalog_and_deletion_contract(db, monkeypatch, path):
    monkeypatch.setenv('MAIL_MODE', 'off')
    db.execute("INSERT INTO customer(name) VALUES ('한글 & <고객사>')")
    reader = identity.Actor('reader', '독자', set())
    editor = identity.Actor('editor', '작성자', {'customers'})
    client = app.create_app(path, user_provider=lambda: reader).test_client()
    response = client.get(path + 'products')
    assert response.status_code == 200
    assert response.json['customers'] == [{'id': 1, 'name': '한글 & <고객사>', 'version': 1, 'active': True}]
    assert response.cache_control.no_store
    assert client.delete(path + 'records/customers/1', headers={'X-Item-Count': '0'}).status_code == 403
    assert db.execute('SELECT count(*) FROM customer').fetchone() == (1,)
    client = app.create_app(path, user_provider=lambda: editor).test_client()
    response = client.get(path + 'records/customers/1')
    assert response.json == {'links': [], 'count': 0}
    assert response.cache_control.no_store
    db.execute("ALTER TABLE business_history ADD CONSTRAINT reject_delete CHECK (action <> 'delete') NOT VALID")
    failed = client.delete(path + 'records/customers/1', headers={'X-Item-Count': '0'})
    assert failed.status_code == 500
    assert failed.json == {'message': '업무 이력을 저장하지 못했습니다.'}
    assert db.execute('SELECT count(*) FROM customer').fetchone() == (1,)
    db.execute('ALTER TABLE business_history DROP CONSTRAINT reject_delete')
    deleted = client.delete(path + 'records/customers/1', headers={'X-Item-Count': '0'})
    assert deleted.status_code == 200 and deleted.json == {}
    assert deleted.cache_control.no_store
    assert db.execute('SELECT count(*) FROM customer').fetchone() == (0,)
    assert db.execute('SELECT area,target_kind,action,actor_id FROM business_history').fetchall() == [
        ('customers', 'customer', 'delete', 'editor')]
    assert client.get(path + 'records/customers/1').status_code == 404
