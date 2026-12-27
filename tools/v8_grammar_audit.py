"""Diagnostic contrasts only. No corpus, learned answers or calls to remote models."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from ah.incremental.costs import Costs
from ah.incremental.driver import Driver, Turn
from ah.incremental.ir_compiler import commit_frontier
from tools.formalizer_v7_test_support import NativeSelector, native_fixture

GROUPS = """
01|Мастер закрыл люк.|Люк закрыл мастер.|Закрыл мастер люк.
02|Лодка отплыла.|Лодка отплыл.|Лодки отплыли.
03|Она увидела брата.|Она увидела брат.|Она увидела мост.
04|Дети пришли из школы.|Дети пришли к школе.|Дети пришли к школу.
05|Мать любит дочь.|Мать любит сына.|Сына любит мать.
06|Она открыла окно.|Она открыла новое окно.|Она открыла новая окно.
07|Мы встретили директора школы.|Мы встретили директора новой школы.|Мы встретили нового директора школы.
08|Поезд прибыл.|МГУ объявил набор.|Зорпа прибыла.
09|Зорпа — станция.|Станция — Зорпа.|Станция — платформа.
10|Курьер доставил письмо.|Письмо доставлено курьером.|Письмо было доставлено.
11|Сестра устала.|Сестре холодно.|Смеркалось.
12|Река глубока.|Река очень глубока.|Река глубока и широка.
13|Лена начала петь.|Лена обещала брату прийти.|Лена попросила брата прийти.
14|Ребёнок спит.|Сплю.|Спят.
15|Брат читает и пишет.|Брат читает и перечитывает письмо.|Брат читает, а сестра пишет.
16|Мы купили сыр и хлеб.|Мы купили сыр, хлеб и масло.|Мы купили хлеб и свежее масло.
17|Оля купила сок, а Лена купила чай.|Оля купила сок, а Лена — чай.|Оля купила сок, а Лена чай.
18|Три ученика пришли.|Три ученика пришло.|Три ученики пришли.
19|Каждый студент читает книгу.|Не каждый студент читает книгу.|Ни один студент не читает книгу.
20|Шёл дождь, и я промок.|Я промок, потому что шёл дождь.|Так как шёл дождь, я промок.
21|Если потеплеет, снег растает.|Снег растает, если потеплеет.|Когда потеплеет, снег растает.
22|Мы увидели дом.|Мы увидели дом, который построил дед.|Дом, который построил дед, опустел.
23|Письмо лежит на столе.|Написанное письмо лежит на столе.|Письмо, написанное отцом, лежит на столе.
24|Закрыв окно, брат ушёл.|Брат ушёл, закрыв окно.|Закрыв окно, стало тихо.
25|Брат сказал, что поезд ушёл.|Брат сказал: «Поезд ушёл».|«Поезд ушёл», — сказал брат.
26|Брат уехал вчера.|Вчера брат уехал.|Брат уехал 12 мая.
27|Я увидел туриста с биноклем.|Турист рассматривал горы в бинокль.|Турист рассматривал горы биноклем.
28|Кто закрыл дверь?|Мастер закрыл дверь?|Закрой дверь!
29|Мальчик уехал.|Мальчик не уехал.|Мальчик мог уехать.
30|Он понимает задачу.|Он пинимает задачу.|Ги ги.
31|Антон открыл дверь.|Антон открыл дверь. Он вошёл.|Антон открыл дверь. Она скрипнула.
32|Девочка читала книгу.|Девочка читала книгу в саду.|В саду девочка читала книгу, которую подарил брат.
33|Брат встретил директора школы.|Брат встретил директора новой школы.|Брат встретил нового директора школы.
34|Шёл дождь, и брат промок.|Брат промок, потому что шёл дождь.|Так как шёл дождь, брат промок.
35|Брат увидел дом.|Брат увидел дом, который построил дед.|Брат увидел построенный дедом дом.
36|Кошка спит.|Кошка спит на диване.|На диване спит кошка.
37|Солнце взошло.|Если солнце взошло, стало светло.|Солнце взошло и стало светло.
38|Отец велел сыну уйти.|Отец решил уйти.|Отец решил попробовать уйти.
39|Брат закрыл окно.|Окно закрыто братом.|Окно закрыта братом.
40|Сестра купила яблоки.|Сестра купила красные яблоки.|Сестра купила красные яблоки и спелые груши.
41|Башня выше дома.|Башня выше, чем дом.|Чем выше башня, тем дальше видно.
42|Доклад готов.|Доклад, вероятно, готов.|Пётр, доклад готов?
43|Книга лежит здесь.|Книга лежит около шкафа.|Книга лежит между шкафом и столом.
44|Дети играли.|Дети будут играть.|Дети играли бы во дворе.
45|Мальчик моется.|Мальчик моет руки.|Дом строится рабочими.
46|Двадцать один ученик пришёл.|Двадцать два ученика пришли.|В классе нет учеников.
47|Брат уехал. Когда он вернётся?|Скажи, кто уехал.|Закрой окно и выключи свет.
48|Учитель вошёл.|Вошёл учитель.|Вошёл, улыбаясь, учитель.
49|Садовник будет работать.|Студентка будет читать.|Будет дождь.
""".strip().splitlines()


class Unknown:
    def __init__(self):
        self.calls = []

    def select_probe(self, text, probe):
        self.calls.append([probe.slot, probe.options])
        return "?"


def run(text):
    selector = Unknown()
    costs = Costs(dict.fromkeys(["solver", "structure", "features"], 30000))
    steps = Driver(selector, costs=costs).process(text, Turn("audit"))
    single = sum(bool(t.boundary) for t in steps) == 1
    for s in steps:
        if not s.boundary:
            continue
        d = s.decision
        row = {
            "calls": selector.calls if single else None,
            "text": text,
            "source": d.source,
            "trees": s.syntax.count if s.syntax else None,
            "issues": [(i.code, i.subcode) for i in d.issues],
            "probes": [p.slot for p in d.probes],
            "admitted": d.admissible,
            "query": bool(d.query),
            "stops": bool(costs.stops),
        }
        if d.reading:
            row.update(
                arcs=[(a.head, a.label, a.dependent) for a in d.reading.arcs],
                roles=d.roles,
                scope=d.scope.operator if d.scope else None,
                binder=d.scope.binder if d.scope else None,
                negation=d.scope.negation if d.scope else None,
                operator_tree=str(d.scope.tree) if d.scope and d.scope.tree else None,
            )
        if d.recovery and d.recovery.scope:
            row.update(
                restored=[t.surface for t in d.recovery.tokens],
                origins=d.recovery.fragments,
                inherited=d.recovery.inherited,
                scope=d.recovery.scope.operator,
                arcs=[(a.head,a.label,a.dependent) for a in d.recovery.reading.arcs],
            )
        if d.admissible and (d.reading or (d.recovery and d.recovery.scope)) and single:
            with TemporaryDirectory() as tmp:
                store, binding, release = native_fixture(Path(tmp) / "store")
                state, report = commit_frontier(
                    s, text, store, binding, release, NativeSelector()
                )
                row.update(
                    write=report.applied,
                    diagnostics=[(i.code, i.detail) for i in state.diagnostics],
                    actants=[
                        list(store.ledger.data["nodes"][uid].get("actants", {}))
                        for uid in report.node_refs
                    ],
                )
        yield row


if __name__ == "__main__":
    for group in GROUPS:
        key, *texts = group.split("|")
        for letter, text in zip("abc", texts, strict=True):
            for row in run(text):
                print(
                    json.dumps(dict(id=key + letter, **row), ensure_ascii=False),
                    flush=True,
                )
