"""Durable module records; a write transaction holds its snapshot through validation."""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3

from app.seed import SEED_ROWS

# 闭水核销域使用的内部命名空间：与 18 个业务模块同库存储，但不作为业务模块出现在概览里。
INTERNAL_MODULES = frozenset({"water_closure", "closure_writeoff"})


class Store:
    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        """单模块写事务，保持原有调用方式。"""
        with self.edit_many(module) as buckets:
            yield buckets[module]

    @contextmanager
    def edit_many(self, *modules: str):
        """一个 SQLite 写事务内同时读写多个模块的 JSON 记录桶。

        跨模块联动（闭水核销 -> 工序验收 -> 止水待办 -> 核销台账）必须在同一事务里完成，
        否则嵌套 ``store.edit`` 会在同一连接锁上互相等待。
        """
        names = list(dict.fromkeys(modules))
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            buckets: dict[str, list] = {}
            for module in names:
                # 新命名空间可能还没有 modules 行，先补齐，避免结尾 UPDATE 命中 0 行丢数据。
                db.execute(
                    "INSERT OR IGNORE INTO modules(name, records) VALUES (?, '[]')",
                    (module,),
                )
                buckets[module] = self.read(db, module)
            token = self.active.set((db, buckets))
            try:
                yield buckets
                for module, records in buckets.items():
                    db.execute(
                        "UPDATE modules SET records=? WHERE name=?",
                        (json.dumps(records, ensure_ascii=False), module),
                    )
            finally:
                self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(name for name in SEED_ROWS if name not in INTERNAL_MODULES)

    def rows(self, module):
        active = self.active.get()
        if active is not None:
            db, buckets = active
            if module in buckets:
                return buckets[module]
            return self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                if key in INTERNAL_MODULES:
                    continue
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
