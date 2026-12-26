# АГ-память V8. Сборка проб

Пути указаны относительно `src/ah/incremental/`. Строки с передачей схемы не создают дополнительного вопроса. Таблица показывает места в коде, а не частоту их исполнения.

## Примитивы

1. `Axis` определяет, что выбирается. Одинаковые поля на разных осях создают разные схемы.
2. `Binding` подставляет один адресованный фрагмент (TARGET) либо две части (PAIR). Вершина (GOVERNOR) допустима только для одного фрагмента. Контекст (PREVIOUS) добавляется при наличии предыдущей реплики.
3. `Contrast` принимает подписи либо строки с одинаковыми полями. Убирает общие поля, сохраняет порядок и типы различий. При совпадении видимых подписей проба не отправляется.
4. `Assembly` соединяет ось, привязки и различия. `Templates` сохраняет схему без слов и ответов. Номер выбирает только исходный вариант. «0» отклоняет набор, «?» оставляет вопрос открытым.

## Места вызова и передачи

| Файл и строка | Функция | Ось или источник | Фокус | Различия |
|---|---|---|---|---|
| `composition.py:160` | `controlled` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(options) |
| `composition.py:188` | `controlled` | CONTROL | TARGET ← verb, verb | tuple((describe(tokens, i) for i in controllers)) |
| `composition.py:225` | `controlled` | ATTACHMENT | TARGET ← i, i | (describe(tokens, head), describe(tokens, verb)) |
| `composition.py:343` | `composition` | SHARED_SUBJECT | TARGET ← root, root | фиксированные подписи (2) |
| `contextual.py:104` | `select` | contextual.decide | передача исходной схемы | без изменений |
| `contextual.py:121` | `decide` | DISCOURSE | TARGET ← text[a:b] + PREVIOUS ← previous['text'] | фиксированные подписи (6) |
| `coordination.py:29` | `shared_objects` | SHARED_OBJECT | TARGET ← obj.dependent, obj.dependent | фиксированные подписи (2) |
| `coordination.py:120` | `series` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(variants) |
| `coordination.py:139` | `series` | MORPHOLOGY | TARGET ← j, j | поля формы ← form_rows(candidates) |
| `coordination.py:146` | `series` | COLLECTIVE | TARGET ← left, right | фиксированные подписи (2) |
| `degrees.py:55` | `compare` | MORPHOLOGY | TARGET ← i, i | поля формы ← tuple((dict(lemma=k[0], part_of_speech=k[1], case=k[2]) for k in groups)) |
| `degrees.py:73` | `compare` | SCALE | TARGET ← i, i + 1 | подписи ← варианты сравнения |
| `degrees.py:160` | `select` | degrees.compare | передача исходной схемы | без изменений |
| `dependent.py:55` | `infinitive` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(viable) |
| `dependent.py:79` | `infinitive` | CONTROL | TARGET ← root, root | tuple((describe(tokens, i) for i in controllers)) |
| `dependent.py:119` | `dependent_regions` | CONTROL | TARGET ← i, i | tuple((describe(tokens, c) for c in controllers)) |
| `ellipsis.py:103` | `recover` | ELLIPSIS | TARGET ← decision.source[1:] | подписи ← кандидаты восстановления |
| `event_links.py:108` | `propose` | CAUSAL_HYPOTHESIS | TARGET ← (0, len(text)) | подписи из alternatives |
| `frontier.py:86` | `choose` | структурные вызовы choose | передача исходной схемы | без изменений |
| `frontier.py:160` | `narrow` | probes.sites | передача исходной схемы | без изменений |
| `frontier.py:338` | `evaluate` | DIALOGUE | TARGET ← source[1:] | подписи ← match_answer |
| `grammar.py:103` | `modality` | MODALITY | TARGET ← min(head, verb), max(head, verb) | подписи ← варианты модальности |
| `groups.py:117` | `detached` | DETACHED | TARGET ← 0, split | фиксированные подписи (2) |
| `groups.py:132` | `detached` | MORPHOLOGY | TARGET ← i, i | поля формы ← labels |
| `groups.py:176` | `discourse` | DETACHED | TARGET ← first, last | фиксированные подписи (2) |
| `groups.py:223` | `insert_span` | GROUP | TARGET ← left + 1, right - 1 | tuple(options) |
| `groups.py:239` | `insert_span` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(choices) |
| `groups.py:291` | `abbreviation` | EQUIVALENCE | TARGET ← members[0], i + 2 | фиксированные подписи (2) |
| `nesting.py:305` | `resolve` | CLAUSE, SCOPE, TEMPORAL | PAIR ← (quote(first), quote(second)) | подписи ← варианты связи частей |
| `nesting.py:338` | `resolve` | SOURCE | TARGET ← i, i | фиксированные подписи (2) |
| `pragmatics.py:80` | `interpret` | SPEECH_ACT | TARGET ← (start, end) + PREVIOUS ← context | подписи ← FUNCTIONS |
| `probes.py:119` | `sites` | MORPHOLOGY, SPELLING | TARGET ← address | поля формы ← формы из supports[morph] |
| `probes.py:135` | `sites` | ATTACHMENT | TARGET ← address | головы из supports[head] |
| `probes.py:146` | `sites` | RELATION | TARGET ← address + GOVERNOR ← describe(tokens, heads[0]) | метки дуг из supports[head] |
| `probes.py:168` | `sites` | STRUCTURE | TARGET ← address | связь и маркер из supports[head] |
| `reference.py:272` | `resolve` | REFERENCE | TARGET ← f'{token.surface} [{token.start},{token.end})' | подписи ← живые референты после согласования |
| `scopes.py:94` | `nominal_clause` | PREDICATION | TARGET ← 0, root | фиксированные подписи (2) |
| `semantic_choices.py:190` | `resolve` | S01–S22 | передача исходной схемы | без изменений |
| `slots.py:54` | `choose` | slots.validate_slots | передача исходной схемы | без изменений |
| `slots.py:87` | `validate_slots` | SPELLING | TARGET ← i | предложенное исправление ← form.correction |
| `slots.py:130` | `validate_slots` | SUBJECT | TARGET ← root | tuple(options) |
| `slots.py:257` | `validate_slots` | ROLE | TARGET ← text[left:right] (границы группы) + GOVERNOR ← f'{head.surface} [{head.start},{head.end})' | роли ← Solution.supports()[slot] |
| `speech.py:164` | `separate` | BOUNDARY | TARGET ← f'{tokens[i].surface} [{tokens[i].start},{tokens[i].end})' | фиксированные подписи (2) |
| `syntax_selection.py:43` | `choose_dependencies` | MORPHOLOGY | TARGET ← describe(forest.tokens, i) | поля формы ← tuple((f.lemma for f in variants)) |
| `syntax_selection.py:74` | `choose_dependencies` | STRUCTURE | TARGET ← describe(forest.tokens, i) | поля dependency, governing_word ← forest.options |
| `templates.py:77` | `resolve_senses` | PHRASE, SENSE | TARGET ← (step.tokens[members[0]].start, step.tokens[members[-1]].end) | поля meaning, mode либо подписи ← choices |

## Семантические пробы

Общий вход `semantic_choices.resolve` получает фрагмент и варианты с идентификаторами. Для структурированных вариантов остаются только различающиеся поля. Регистрация оси не означает, что каждый источник данных уже подключён к обычному разбору.

| План | Семейство | Ось | Места применения | Статус результата |
|---|---|---|---|---|
| S01 | sense | SENSE | sense, morphology | CANDIDATE |
| S02 | phrase | PHRASE | phrase | CANDIDATE |
| S03 | compatibility | COMPATIBILITY | role, relation | HYPOTHESIS |
| S04 | attachment | ATTACHMENT | attachment, structure, group | CANDIDATE |
| S05 | role | ROLE | role | CANDIDATE |
| S06 | valency | VALENCY | modality, control | CANDIDATE |
| S07 | implicit | IMPLICIT | subject, control, ellipsis | CANDIDATE |
| S08 | reference | REFERENCE | reference | CANDIDATE |
| S09 | equivalence | EQUIVALENCE | designation, reference | CANDIDATE |
| S10 | causal_hypothesis | CAUSAL_HYPOTHESIS | causal_hypothesis | HYPOTHESIS |
| S11 | temporal | TEMPORAL | temporal, clause | HYPOTHESIS |
| S12 | collective | COLLECTIVE | group, shared | CANDIDATE |
| S13 | scale | SCALE | comparison | CANDIDATE |
| S14 | factivity | FACTIVITY | source | HYPOTHESIS |
| S15 | metaphor | METAPHOR | speech_act, phrase | HYPOTHESIS |
| S16 | irony | IRONY | speech_act | HYPOTHESIS |
| S17 | sarcasm | SARCASM | speech_act | HYPOTHESIS |
| S18 | request | REQUEST | speech_act | HYPOTHESIS |
| S19 | intention | INTENTION | speech_act, modality | HYPOTHESIS |
| S20 | discourse | DISCOURSE | discourse, dialogue, boundary | HYPOTHESIS |
| S21 | scope | SCOPE | scope, shared, detached, predication | CANDIDATE |
| S22 | explanation | EXPLANATION | causal_hypothesis, discourse | HYPOTHESIS |

## Границы проверки

Проверка схем подставляет тестовые значения в примитивы каждого места и проверяет сборку без модели. Это не измерение достижимости ветвей на естественных текстах. В структурном разборе варианты получены из совместимых решений, путей леса или локально построенных альтернатив. Ответ выбирает подмножество. Смена вершины не назначает семантическую роль.

`with_valency()` добавляет рамки к ограничениям разбора. Совместимость с падежом и предлогом проверяет `role_choices()`. Решатель исключает связь с вершиной, если все применимые рамки исключают все её роли. При неполных сведениях о применимости рамок исходные варианты сохраняются.

«Турист рассматривал горы биноклем» без рамки. Из 15 исходных ролей исключена `OBJECT` по связи «рассматривал → горы» (`OCCUPIED:obj:1:2`). Остались те же 14 вариантов, что и до доработки. Выбор глагола не доказывает `TOOL`. В тесте с искусственной рамкой, допускающей только занятую позицию объекта, снимается и соответствующий вариант вершины.

Перечень строится командой `python -m tools.v8_probe_inventory` с `PYTHONPATH=src`. Проверки используют локальные ответы без модели.

## Измерения без модели

Проверены 40 мест формирования и 6 мест передачи схемы. Для каждой из 22 семантических категорий проверены выбор обоих оставшихся вариантов, отказ, неопределённость и ответ вне набора. Проверка с подставными ответами устанавливает корректность привязки. Она не измеряет точность языковой модели.

В примере «Я увидел туриста с биноклем» выбор глагола оставляет вопрос о роли. В тестовом комплекте из четырёх рамок две отпадают по падежу или предлогу. Из оставшихся двух выбирают отдельной пробой. При единственной доказанной роли второго вызова нет. В отсутствие применимых рамок сохраняются 14 вариантов. Набор из опыта с JEV вручную не воспроизводится.

### Перенос схем

На 48 контрольных фразах создано 4 схемы, повторно использовано 16 раз. Для отдельной проверки взяты первые 100 предложений из тестовой части UD Russian-GSD r2.19 длиной 4–10 слов по пробелам. Каждые 20 предложений журнал открывался заново. Локальный исполнитель отвечал «?». На окно действовали отдельные лимиты по 30 000 для решателя, структуры и признаков.

| Предложения | Новые схемы | Повторные применения | Всего проб |
|---|---:|---:|---:|
| 1–20 | 4 | 0 | 4 |
| 21–40 | 3 | 5 | 8 |
| 41–60 | 2 | 7 | 9 |
| 61–80 | 0 | 6 | 6 |
| 81–100 | 1 | 10 | 11 |
| Итого | 10 | 28 | 38 |

Из 62 предложений без пробы одно получило допустимый разбор, 61 осталось без разбора. Вычислительных остановок не было.

Воспроизведение из корня проекта с `PYTHONPATH=src` — `python -m tools.v8_probe_transfer /path/to/ru_gsd-ud-test.conllu`.

### Дополнительные выборки Russian-GSD

В каждой выборке свой пустой журнал. Ответ всегда «неясно». Учитываются предложения длиной 4–10 слов. В test пропущены первые 100 подходящих предложений из предыдущего замера.

| Выборка | Предложений | Новые схемы | Повторные применения | Без разбора | Лимит вычислений |
|---|---:|---:|---:|---:|---:|
| test, 101–190 | 90 | 11 | 28 | 51 | 0 |
| dev, 1–170 | 170 | 15 | 53 | 102 | 0 |

Сохранённая схема использована в 81 случае из 107 (75,7 %). Ответ «?» оставляет вопрос открытым. Точность выбора модели не измерялась.

Вызов сохранился во всех 101 случаях с пробой из `2c1d016`. Ещё 6 дошли до выбора связи, из них 4 с инфинитивом и 2 с датой. Среди 153 оставшихся отказов в 40 есть слово без локального кандидата, в 32 не собрано единое дерево, в 81 дерево есть, но проверка фрагмента не дала допустимого чтения.

| Пример | Проверяемый результат |
|---|---|
| test-s366 · «начинают беспокоиться о состоянии здоровья» | Уточняется связь внутри группы или её привязка к действию. |
| dev-s412 · «Карл XIV Юхан умер 8 марта 1844 года» | День, месяц и год входят в единую группу. Остаётся неоднозначность внутри имени. |
| test-s308 · Экспедиция была очень сложной. | Подлежащее и связка согласованы. Остался выбор роли «очень» при «сложной». |
| test-s322 · Термин впервые появился в игре Doom. | «игре Doom» образует одну группу. Первой уточняется роль «впервые». |
| test-s471 · Первый выпуск Uncut вышел в мае 1997 года. | При одинаковых связях для «мае» остаются «май» и географическое название «Мая». |
| dev-s566 · Живёт и работает в Таганроге. | Две привязки места. После выбора остаётся вопрос о пропущенном подлежащем. |
| test-s427 · Число n называется модулем сравнения. | У n осталось одно чтение вместо 367. Полного разбора нет. |
| test-s312 · Фрагмент «фусиги ю: ги» | Варианты исправления «ю» и «ги» больше не перемножаются. Полного разбора нет. |
| test-s325 · В литературе близким по значению является бестселлер. | Вопрос о слове «близким». Варианты — существительное «близкие» или прилагательное «близкий». |
| dev-s31 · Фамилия «Гуцаева» | Вместо исправления фамилии выбирается связь с «жене» или «Владимира». |
| dev-s54 · «обратной КПИ» | Без предварительной замены КПИ пропал вариант приложения, остаются вводная группа и уточнение. |

```bash
PYTHONPATH=src python -m tools.v8_probe_transfer ru_gsd-ud-test.conllu --skip 100 --count 200
PYTHONPATH=src python -m tools.v8_probe_transfer ru_gsd-ud-dev.conllu --count 200
```
