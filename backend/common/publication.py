"""앱마다 독립적으로 등록하는 문서 확장. 트랜잭션은 HTTP 요청의 연결이 소유한다."""
from copy import deepcopy
from dataclasses import dataclass, field

from flask import current_app, g, has_app_context, has_request_context
from psycopg.types.json import Jsonb

from .documents import Conflict, Invalid


@dataclass
class Extension:
    version: int = 1
    read: object = None
    calculate: object = None
    validate: object = None
    editor: object = None
    fields: tuple = ()
    region: str = ""
    buttons: tuple = ()
    validate_output: object = None


@dataclass
class Registry:
    modules: dict = field(default_factory=dict)
    required: dict = field(default_factory=dict)
    forms: dict = field(default_factory=dict)
    default: str = "basic"
    tasks: dict = field(default_factory=dict)

    def decode(self, name, values):
        module = self.modules[name]
        entry = deepcopy(values[name])
        if module.read:
            decoded = module.read(entry["version"], entry["value"])
            if decoded is None:
                raise ValueError("지원하지 않는 확장 형식입니다.")
            return decoded
        if entry["version"] != module.version:
            raise Conflict(f"{name} 확장의 저장 버전은 지원하지 않습니다.")
        return entry["value"]

    def available(self, values, action, additional=()):
        required = set(self.required.get(action, ())) | set(additional)
        decoded = {}
        for name in sorted(self.modules.keys() | required):
            if name not in self.modules:
                raise Conflict(f"{name} 확장이 등록되지 않았습니다.")
            if name not in values:
                if name in required:
                    raise Conflict(f"{name} 확장 데이터가 저장되어 있지 않습니다.")
                continue
            try:
                value = self.decode(name, values)
            except Exception as error:
                if name in required:
                    if isinstance(error, Conflict):
                        raise
                    raise Conflict(f"{name} 확장의 저장 형식을 읽을 수 없습니다.") from error
                continue
            if name in required and action in ("preview", "print", "pdf", "excel"):
                validate = self.modules[name].validate_output
                if validate:
                    validate(deepcopy(value), action)
            decoded[name] = value
        return decoded


def registry(kind):
    return current_app.config["DOCUMENTS"][kind] if has_app_context() else Registry()


def prepare(db, kind, key, document, changes=None, *, issue=False):
    config = registry(kind)
    table = {"estimate": "quote", "spec": "spec_sheet"}[kind]
    values, = db.execute(f"SELECT extensions FROM {table} WHERE id=%s FOR UPDATE", (key,)).fetchone()
    if changes is not None:
        if not isinstance(changes, dict) or changes.keys() - config.modules.keys():
            raise Invalid("허용되지 않은 확장입니다.")
        for name, value in changes.items():
            module = config.modules[name]
            if not module.validate:
                raise Invalid("확장 입력 검증이 필요합니다.")
            if name in values:
                try:
                    config.decode(name, values)
                except Exception as error:
                    raise Conflict(f"{name} 확장의 기존 데이터를 읽을 수 없습니다.") from error
            values[name] = dict(version=module.version, value=value)
    decoded = config.available(values, "issue" if issue else "save", changes or ())
    # 기존 발행 검증은 값이 없는 모듈도 검사한다. 출력 데이터에는 이 기본값을 쓰지 않는다.
    if issue:
        for name in config.modules.keys() - values.keys():
            decoded[name] = {}
    for name, value in decoded.items():
        module = config.modules[name]
        if issue and name in config.required.get("issue", ()) and not module.validate:
            raise Conflict(f"{name} 발행 검증이 필요합니다.")
        if module.validate:
            module.validate(deepcopy(document), deepcopy(value), issue)
    if changes:
        db.execute(f"UPDATE {table} SET extensions=%s WHERE id=%s", (Jsonb(values), key))
    return values


def snapshot(db, kind, key, revision, version, actor, number, document, extensions):
    for task in registry(kind).tasks:
        if has_request_context():
            g.setdefault("publication_jobs", []).append((kind, key, revision, task))
        db.execute("INSERT INTO publication_task(kind,document_id,revision,task) VALUES (%s,%s,%s,%s)",
                   (kind, key, revision, task))
    stamp, = db.execute("SELECT clock_timestamp()").fetchone()
    return Jsonb(dict(id=key, revision=revision, version=version, actor=actor, number=number,
                      issued=stamp.isoformat(), document=document, extensions=extensions))


def replay(db, kind, key, version):
    if type(key) is not int or type(version) is not int:
        raise ValueError
    if kind == "estimate":
        db.execute("SELECT id FROM quote WHERE id=%s FOR UPDATE", (key,))
        row = db.execute("""SELECT publication FROM quote_revision WHERE quote_id=%s
                            AND publication->>'version'=%s""", (key, str(version))).fetchone()
    else:
        row = db.execute("SELECT publication FROM spec_sheet WHERE id=%s FOR UPDATE", (key,)).fetchone()
    return row and row[0] and row[0]["version"] == version


def issued(db, kind, key, revision):
    """기존 발행본은 당시 남아 있는 원본만 읽는다."""
    if kind == "estimate":
        row = db.execute("""SELECT coalesce(r.publication,jsonb_build_object('id',q.id,'number',q.number,
                             'revision',r.revision,'issued',r.completed,'extensions','{}'::jsonb,
                             'document',jsonb_build_object('sheet',r.sheet,'specs',r.specs)))
                          FROM quote_revision r JOIN quote q ON q.id=r.quote_id
                          WHERE q.id=%s AND r.revision=%s""", (key, revision)).fetchone()
    elif kind == "spec" and revision == 1:
        row = db.execute("""SELECT coalesce(publication,jsonb_build_object('id',id,'number',number,'revision',1,
                             'extensions','{}'::jsonb,'document',jsonb_build_object('head',head,'rows',rows)))
                          FROM spec_sheet WHERE id=%s AND number IS NOT NULL""", (key,)).fetchone()
    else:
        raise ValueError
    if not row:
        raise Conflict("발행한 문서만 출력할 수 있습니다.")
    return row[0]


def retry(db, kind, key, revision, name):
    """작업은 같은 연결에서 기록하거나 외부에 고유 키를 전달한다."""
    with db.transaction():
        pending = db.execute("""SELECT done FROM publication_task WHERE kind=%s AND document_id=%s
                                AND revision=%s AND task=%s FOR UPDATE""", (kind, key, revision, name)).fetchone()
        if not pending or pending[0]:
            return False
        registry(kind).tasks[name](db, (kind, key, revision, name), issued(db, kind, key, revision))
        db.execute("""UPDATE publication_task SET done=true WHERE kind=%s AND document_id=%s
                      AND revision=%s AND task=%s""", (kind, key, revision, name))
        return True
