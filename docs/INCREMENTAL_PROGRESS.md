# Журнал ADR-1

14.12.2026 · База `temp/e8a8f2c`, прототип `experiment/constraint-composition-v1/4ef5055`. Полные SHA в [плане](INCREMENTAL_IMPLEMENTATION_PLAN.md).

| Этап | Результат | Коммиты |
|---|---|---|
| P01 | Принята приложенная редакция 3 вместо утраченного экспорта. Исправлен тест явных ролей. | `91a9ccd`, `55920e2`, `f823352` |
| P02 | CSP, точный счёт, корреляции. 9 цепочек до 1024, 7 сеток до 6×6, независимость, звезда, конфликт Холла. | `1312539`, `f1e5188` |
| P03 | Морфология, PrefixPairs, компилятор. Несколько вынужденных корней → RULE_GAP. Сложные области вне профиля. | `228bdb1`, `fb85be8` |
| P04 | Адресное обновление, повторное использование сообщений и порядка. GO по P04.6. | `719cd85`, `75b8ec8`, `d81e7ad`, `758466b` |
| P05 | Простой профиль. Два CSP, ожидания, отрицание, адресные пробы, вопросы и однословные ответы. | `5b1e9b7` |
| P06 | V7 TP → T5/T6. Один корень NOT/FORALL/IMPLIES/AND. Время членства, откат, replay. | `f1875a1`, `9d4e181`, `fb88038` |
| P07 | D05. Маска конфликтов, независимые опоры, дополнение роли через SUPERSEDED. | `e631a56` |
| P08 | D01. 129-й источник, два X, ревизии и отзыв, эллипсис, датированная клауза. | `bcace2f`, `66f6a7b`, `232bc67` |
| P09 | [Замеры](evidence/incremental/P09.md). 25/25, GSD 2/50 однозначных. Не held-out. | `7c7d087` |
| P10 | Чат, граф, диагностика. Выбор опоры, конфликт, переход к упоминанию. | `26a497e`, `a60c85a` |
| 15.12 | [Формы, роли, отдельная семантика, схема и HTTP-пробы](INCREMENTAL_GUI.md). 25/25. | `2befcf7`, `9f21e0e` |
| 15.12 | P05/P08/P10 · Пробы внутри клауз, адрес вопроса, смена говорящего. 668 + 4 подтеста, 25/25. HTTP-стенд. | `a885bef`, `5ca6490` |
| 15.12 | Именные и количественные группы, JSON-пробы, схема отказа. 672 + 4 подтеста, 25/25. | `b2ff0d3` |
| P11 | P09 25/25 · [GSD и границы](evidence/incremental/GRAMMAR.md). | `294d6e4` |
| P12 | S03/S18 · выбор на опорах CSP, эффект пробы, проверка перестановок. | `56dc436` |
| P13 | Группы и обращения · разрыв без склейки, DEFER. 10 проверок. | `03b6e1c` |
| P14 | Исправлены время и необязательные роли. Пассив, признак, неявный субъект. 12 проверок. | `593c316` |
| P15 | POSSIBLE/NECESSARY изолированы. Обороты и сравнения — диагностика, DEFER. | `bfb65ed` |
| P16 | Ряды, OR, общая роль. Отзыв эллипсиса проверен. P09 25/25. | `d4af44a` |
| P17 | Условия, вложение, область, время. 45 проверок, P09 25/25. | `02be671` |
| P18 | Речь и вопросы · 47 проверок. P09 25/25. | `9523e50` |
| P19 | [25/25, перенос, GSD без прироста](evidence/incremental/GRAMMAR.md). Живой сервер недоступен. | `f9bd3db`, `75c2440` |
| P22–P23, P27 · частично | [Неизвестные аргументы и регистр](INCREMENTAL_GSD_PLAN.md). P09 25/25, GSD без изменений. | `944f1c4`, `1890885` |
| P20 | 183/380 связей, 5 расхождений сегментации. [База](evidence/incremental/gsd/base.json). | `cdf8516` |
| P21 | Driver · 4 дерева, 1 верное после проекции отрицания. [Контроль](evidence/incremental/gsd/before.json). | `9ef905a` |
| P22 | Выравнивание 45 → 50, V7 сохраняет исходные адреса. [Замер](evidence/incremental/gsd/seg.json). | `015d693` |
| P23 | Группы · 233/380, совместимы 10 деревьев. [Замер](evidence/incremental/gsd/groups.json). | `4b0e4ae` |
| P24 | Ряды и знаки · 306/380, 16 деревьев. [Замер](evidence/incremental/gsd/coordination.json). | `4a3006d` |
| P25 | 348/380, 29 деревьев, 2 точных выбора. [Замер](evidence/incremental/gsd/predicates.json). | `3005c25` |
| P26 | 496 префиксов совпали. [Проверки пар](evidence/incremental/gsd/prefix.json) 162846 → 39720. | `2daf651` |
| P27 | Пассив, ряды, отрицание, отзыв. [Пробы](evidence/incremental/gsd/probes.json), сервер недоступен. | `479e2e5`, `be4766f`, `63da7a4`, `8e0c1d7` |
| P28 | Деревья 4 → 32, выбор 1 → 2. [Сравнение](evidence/incremental/gsd/changes.json). | `2be6504` |
| P29 | Копия temp совпала. 692 теста, P09 25/25. [Отчёт и DEFER](evidence/incremental/GSD.md). | `081d175` |
| P30 | [База](evidence/incremental/COMPOSITION.md), расширение E. | `ecba9a9` |
| P31 | Общий MemorySession, GUI и чтение по событиям. | `e9b4c99` |
| P32 | Раннее чтение, индекс привязок, омографы. 57 проверок. | `b57cd1a` |
| P33 | Повторные роли и диапазоны в N, проверена запись. | `4d70f6c` |
| P34–P36 | Группы, контроль, отрицание, бы и контраст. | `10840cb` |
| P37 | Общее чтение, проверка группы, поиск по активным опорам. | `2a40efd` |
| P38 | WAL и квитанции. P09 25/25, GSD 32/2, default. | `39d0556` |
| P39–P40 | Перенос, журнал реплик, восстановление вопросов, отзыв. | `fce5cc4` |
| P41–P48 | Варианты ввода, эллипсис, адресная замена T6b. | `6d5e855` |
| P49–P57 | Вопросы, количество, сравнения, речевые действия, обратная связь, GUI. | `46e6852` |
| P58 | 133 хода, 20/20 записей с пробами, 113/113 ответов. | `12a3a0c` |
| P59a | Контроль дополнением, раздельные актанты. | `db7ebe2` |
| P59b | Адресный пересчёт после подтверждения. Отзыв зависимостей. | `f1b7568` |
| P59 | Копия temp совпала. 731 тест, 22 подпроверки. [Результаты](evidence/incremental/SPEECH.md). | `4ffb38d` |
| P60 | Диалог, автоконтекст, сравнения, отчёт. [Проверки и ограничения](evidence/incremental/GUI_DIALOG.md). | локально |
| P61 | Разделены парсер и агент. Состояние, сравнение, именная связка, вывод. [Протокол](evidence/incremental/AGENT.md). | локально |

SHA-256 принятых файлов в `f823352`

- [ADR-1](ADR-1.md) — `e6fa057191caec8d2a75759d11670221426336505feed18ac50f246650a6a91a`
- [Контракты](INCREMENTAL_CONTRACTS.md) — `216ddc2cebf6e124033f8eb2ab67a1adcca10efbb17b7346b9e137abc8227333`

## Приёмка прототипа · 15.12.2026

`python -m ah.gui.app` — новый профиль. `--legacy` — пакетный. Qt offscreen, TEST_ONLY, ручные пробы. Внешняя модель и OpenGL legacy не проверены. D01/D05 согласованы только для эксперимента.

Перенос проверен на базе temp. Повтор совпал на всех 140 шагах 25 сценариев. Сбор 5824. Проверки ниже — 661 passed, 4 subtests. Восстановлены фикстуры V7, T5, T6b. Ожидание очереди и отказ при конфликте проверены раздельно.

```sh
export PYTHONPATH=src:. PYTHONHASHSEED=0 QT_QPA_PLATFORM=offscreen
python -m pytest -q --tb=line tests/incremental tests/test_architecture_alignment_1235.py tests/test_russian_grammar*.py tests/test*gui*.py tests/test_formalizer_v7_pipeline.py tests/test_formalizer_t6*.py tests/test_formalizer_store_p0.py tests/test_integration.py tests/test_core_journal.py tests/test_formalizer_goal_executor.py
```

DEFER · Неясные унаследованные роли, сложные различия X, предложные обороты без обоснованной семантической роли. Допуск синтаксиса сам по себе не разрешает запись.

## Регрессия

Python 3.12.16, pytest 9.2.0, pymorphy3 2.0.6, словарь 2.4.417150.4580142, numpy 2.5.5, cryptography 51.0.1, jsonschema 4.26.0. `PYTHONPATH=src PYTHONHASHSEED=0 QT_QPA_PLATFORM=offscreen`.

`python -m pytest --collect-only -q` — 5782 и ошибка импорта → 5797 без ошибок. `python -m pytest -q tests/test_architecture_alignment_1235.py tests/incremental` — 15 passed. Мутация TIME в FormalizerAdapter выявлена. `python scripts/check_separator_series.py` — OK.

`python -m pytest -q --tb=line` по группам, одинаковые результаты на базе и ветке

| Файлы в tests | Прошли | Упали |
|---|---:|---:|
| test_russian_grammar*.py | 419 | 0 |
| test_ah_core.py, test_core_journal.py, test_integration.py | 42 | 0 |
| test_formalizer_t6*.py, test_formalizer_store_p0.py | 23 | 4 |
| test_gui_foundation.py, test_formalizer_gui_resource_startup.py, test_formalizer_v7_gui_diagnostics.py | 31 | 3 |

Общий прогон с исключением сломанного файла на базе совпал на первых 616 общих тестах, включая 111 падений и 4 skip. Оба остановились на test_scope_budget_blocks_instead_of_selecting_local_default. Базовый процесс завершён с кодом 137. Полная регрессия не подтверждена.

Прототип `4ef5055`, `AG_LEGACY_ROOT=<temp> python -m pytest -q experiments/constraint_composition_v1` — 158 passed, 1 xfailed.

Защищённые модули без изменений. legacy_compare и perception_timeline используются тестами. Прямых вызовов event_normalizer и date_context не найдено, публичные модули сохранены. Независимого ревью нет.

[UD](https://universaldependencies.org/u/dep/case.html) · [Bucket Elimination](https://www.sciencedirect.com/science/article/pii/S0004370299000594) · [Self-Adjusting Computation](https://arxiv.org/abs/1106.0478)

## P04.6 · GO

[Замеры](evidence/incremental/p04.txt) · `python scripts/measure_incremental_csp.py` · время — медиана 5, пик tracemalloc — медиана 3. Параллельно шёл pytest.

- Перебор 150 CSP / 450 шагов. EXISTS, COUNT, SUPPORT и таблицы совместных выборов совпали с batch на каждом шаге. Независимые компоненты сохранены.
- Все 9 локальных серий N=128/256/512 прошли порог 2× по строкам и проверкам. Цепочка 512, правка в начале — 32736 → 2106 строк, пик 1334 → 1591 КиБ. Удержано после 16/64/128 правок — 781/810/810 КиБ.
- 12 потоков, 73 шага, повтор счётчиков совпал. Пары 280 → 130, чтения 1356 → 654, строки 3318 → 2350, проверки поддержки 5109 → 3661. Сумма медиан 128 → 99 мс, максимальный пик 325 → 342 КиБ. На отдельных коротких фразах медленнее. Сетка 2×2 без выигрыша по строкам. Рост ширины ограничивает масштаб.
- Декомпозиция и таблицы переиспользуются по зависимостям. Построение списка факторов по префиксу полное. Полный перебор назначений только в диагностике.

[Повтор](evidence/incremental/p04-repeat.txt) — все счётчики совпали, время потоков 65 → 60 мс.

## Перенос

Архив содержит Git bundle от базового `e8a8f2c28b7366cf0af011ded5ba749f89bcc548`. Коммиты кода и этот журнал хранятся отдельно.

```sh
git bundle verify AG_Memory-incremental-adr1-recovery.bundle
git fetch AG_Memory-incremental-adr1-recovery.bundle refs/heads/experiment/incremental-adr1-recovery:refs/heads/experiment/incremental-adr1-recovery
```
