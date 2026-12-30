"""앱마다 독립적으로 등록하는 문서 확장. 트랜잭션은 HTTP 요청의 연결이 소유한다."""
from copy import deepcopy
from dataclasses import dataclass, field

from flask import current_app, has_app_context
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


@dataclass
class Registry:
    modules: dict = field(default_factory=dict)
    required: dict = field(default_factory=dict)
    forms: dict = field(default_factory=dict)
    default: str = "basic"
    tasks: dict = field(default_factory=dict)

    def decode(self, name, values):
        module = self.modules[name]
        if name not in values:
            return {}
        entry = deepcopy(values[name])
        if module.read:
            return module.read(entry["version"], entry["value"])
        if entry["version"] != module.version:
            raise ValueError
        return entry["value"]

    def available(self, values, action):
        decoded = {}
        for name in self.modules.keys() | set(self.required.get(action, ())):
            try:
                decoded[name] = self.decode(name, values)
            except Exception:
                if name in self.required.get(action, ()):
                    raise Conflict(f"{name} 확장이 없거나 저장 형식을 읽을 수 없습니다.")
        return decoded


def registry(kind):
    return current_app.config["DOCUMENTS"][kind] if has_app_context() else Registry()


def prepare(db, kind, key, document, changes=None, *, issue=False):
    config = registry(kind)
    table = {"estimate": "quote", "spec": "spec_sheet"}[kind]
    values, = db.execute(f"SELECT extensions FROM {table} WHERE id=%s FOR UPDATE", (key,)).fetchone()
    decoded = config.available(values, "issue" if issue else "save")
    if changes is not None:
        if not isinstance(changes, dict) or changes.keys() - decoded.keys():
            raise Invalid("허용되지 않은 확장입니다.")
        for name, value in changes.items():
            module = config.modules[name]
            if not module.validate:
                raise Invalid("확장 입력 검증이 필요합니다.")
            decoded[name] = value
            values[name] = dict(version=module.version, value=value)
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
