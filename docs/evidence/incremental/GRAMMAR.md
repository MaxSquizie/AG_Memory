# Расширение ADR-1 · P11–P19

База b7b0055. Python 3.12.16, pymorphy3 2.0.6, словарь 2.4.417150.4580142. PYTHONHASHSEED=0. Выборка диагностическая, независимой разметки нет.

```sh
export PYTHONPATH=src:. PYTHONHASHSEED=0 QT_QPA_PLATFORM=offscreen
python scripts/measure_incremental_scenarios.py scenarios.json
python scripts/measure_incremental_gsd.py docs/evidence/incremental/comparison50.json "$GSD" raw.json
python scripts/trace_incremental_coverage.py docs/evidence/incremental/comparison50.json "$GSD" raw.json trace.json
```

[Первая потеря эталона](base11.json) · P09 25/25. Плоский закрытый CSP, 496 префиксов, 2 однозначных, 3 неоднозначных, 44 отказа, 1 ALIGNMENT. Независимая сверка до отказа даёт 5 несовпадений сегментации и 42 пропуска пары UD, включая несовпадение меток. Эталон присутствует в 3 случаях. Это не оценка семантики или составных областей.

| Этап | Имеется → пробел | Контур и граница | Проверка |
|---|---|---|---|
| P12 S03 S18 | Выбор головы → отношение и структура | probes, frontier, глобальные опоры | Перестановка, отказ |
| P13 G08 G09 G12 G17 G18 G20 S02 S04 | Смежные группы → границы | morphology, compiler, служебные маркеры | Точные диапазоны |
| P14 G04 G07 G13 G16 S01 S05 S06 S14 | Простая клауза → роли и модальность | templates, slots, память, без таблиц лемм | Нет ложного факта |
| P15 G05 G06 G11 S07 | Одна вершина → контроль | scopes, согласование | Совместимость контролёра |
| P16 G01 G03 G10 S08 S13 | AND и эллипсис → область общего аргумента | ellipsis, scopes | Отзыв, отсутствие дубликатов |
| P17 G02 G15 S09 S10 S16 | Плоские операторы → вложение | scopes, IR | Изоляция вложенного содержания |
| P18 G14 G19 S11 S12 S15 S17 | Ответ и сущность → контекст | dialogue, reference | Проверка адреса и версий |

Не подключать обработчики старого парсера целиком. Правила из homogeneous, infinitives, comparatives, clause_series и converb_control проверять на уровне признаков. Сохранять § C для всех непредставимых конструкций. Запись проходит обычные ограничения V7. Источники и обоснование — [план](../../INCREMENTAL_GRAMMAR_PLAN.md).
