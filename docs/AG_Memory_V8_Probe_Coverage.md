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
| `composition.py:193` | `controlled` | CONTROL | TARGET ← verb, verb | tuple((describe(tokens, i) for i in controllers)) |
| `composition.py:230` | `controlled` | ATTACHMENT | TARGET ← i, i | (describe(tokens, head), describe(tokens, verb)) |
| `composition.py:348` | `composition` | SHARED_SUBJECT | TARGET ← root, root | фиксированные подписи (2) |
| `contextual.py:104` | `select` | contextual.decide | передача исходной схемы | без изменений |
| `contextual.py:121` | `decide` | DISCOURSE | TARGET ← text[a:b] + PREVIOUS ← previous['text'] | фиксированные подписи (6) |
| `coordination.py:32` | `shared_objects` | SHARED_OBJECT | TARGET ← obj.dependent, obj.dependent | фиксированные подписи (2) |
| `coordination.py:75` | `distribute` | SCOPE | TARGET ← dep, roots[-1] | фиксированные подписи (3) |
| `coordination.py:114` | `distribute` | SCOPE | TARGET ← min(*members, target), max(*members, target) | (f'Also modifies {label}', f'Does not modify {label}') |
| `coordination.py:230` | `series` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(variants) |
| `coordination.py:258` | `series` | MORPHOLOGY | TARGET ← j, j | поля формы ← form_rows(candidates) |
| `degrees.py:55` | `compare` | MORPHOLOGY | TARGET ← i, i | поля формы ← tuple((dict(lemma=k[0], part_of_speech=k[1], case=k[2]) for k in groups)) |
| `degrees.py:73` | `compare` | SCALE | TARGET ← i, i + 1 | подписи ← варианты сравнения |
| `degrees.py:160` | `select` | degrees.compare | передача исходной схемы | без изменений |
| `degrees.py:405` | `parallel_comparison` | SCALE | TARGET ← degree, len(tokens) - 1 | подписи ← варианты сравнения |
| `degrees.py:419` | `parallel_comparison` | MORPHOLOGY | TARGET ← j, j | поля формы ← form_rows(choices) |
| `degrees.py:425` | `parallel_comparison` | ELLIPSIS | TARGET ← candidates[0][3], len(tokens) - 1 | tuple((f'{ROLES[a.label]}: {describe(tokens, a.dependent)}' for a in positions)) |
| `dependent.py:57` | `infinitive` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(viable) |
| `dependent.py:81` | `infinitive` | CONTROL | TARGET ← root, root | tuple((describe(tokens, i) for i in controllers)) |
| `dependent.py:121` | `dependent_regions` | CONTROL | TARGET ← i, i | tuple((describe(tokens, c) for c in controllers)) |
| `dependent.py:346` | `relative_clause` | ATTACHMENT | TARGET ← pos, pos | tuple((describe(tokens, i) for i in heads)) |
| `dependent.py:381` | `relative_clause` | REFERENCE | TARGET ← pos, pos | (describe(tokens, host),) |
| `ellipsis.py:69` | `transfer_choice` | RESTORATION | TARGET ← left, right | подписи ← кандидаты восстановления |
| `ellipsis.py:228` | `_from_history` | ELLIPSIS | TARGET ← decision.source[1:] | подписи ← кандидаты восстановления |
| `ellipsis.py:278` | `ask_restored` | composition.controlled | передача исходной схемы | без изменений |
| `event_links.py:108` | `propose` | CAUSAL_HYPOTHESIS | TARGET ← (0, len(text)) | подписи из alternatives |
| `frontier.py:91` | `choose` | структурные вызовы choose | передача исходной схемы | без изменений |
| `frontier.py:165` | `narrow` | probes.sites | передача исходной схемы | без изменений |
| `frontier.py:482` | `evaluate` | DIALOGUE | TARGET ← source[1:] | подписи ← match_answer |
| `gap_alignment.py:256` | `select_alignment` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(tuple(groups)) |
| `gap_alignment.py:282` | `select_alignment` | ATTACHMENT | TARGET ← i, i | tuple((describe(prefix.tokens, j) for j in groups)) |
| `gap_alignment.py:308` | `select_alignment` | STRUCTURE | TARGET ← i, i | tuple(({'dependency': label} for label in groups)) |
| `gap_alignment.py:690` | `remap` | nesting.nested | передача исходной схемы | без изменений |
| `grammar.py:107` | `modality` | MODALITY | TARGET ← min(head, verb), max(head, verb) | подписи ← варианты модальности |
| `groups.py:178` | `detached` | DETACHED | TARGET ← 0, split | фиксированные подписи (2) |
| `groups.py:193` | `detached` | MORPHOLOGY | TARGET ← i, i | поля формы ← labels |
| `groups.py:237` | `discourse` | DETACHED | TARGET ← first, last | фиксированные подписи (2) |
| `groups.py:283` | `insert_span` | GROUP | TARGET ← left + 1, right - 1 | options |
| `groups.py:306` | `insert_span` | MORPHOLOGY | TARGET ← i, i | поля формы ← form_rows(choices) |
| `groups.py:358` | `abbreviation` | EQUIVALENCE | TARGET ← members[0], i + 2 | фиксированные подписи (2) |
| `nesting.py:351` | `nested` | SHARED_SUBJECT | TARGET ← root, root | фиксированные подписи (2) |
| `nesting.py:468` | `consequence_scope` | SCOPE | TARGET ← node.anchors[0], parts[-1].anchors[-1] | options |
| `nesting.py:539` | `resolve` | CLAUSE, SCOPE, TEMPORAL | PAIR ← (quote(first), quote(second)) | подписи ← варианты связи частей |
| `nesting.py:572` | `resolve` | SOURCE | TARGET ← i, i | фиксированные подписи (2) |
| `nominal_projection.py:454` | `project_groups` | GROUP | TARGET ← min((m[0] for m, _ in alternatives)), max((m[-1] for m, _ in alternatives)) | labels |
| `nominal_projection.py:490` | `project_groups` | COLLECTIVE | TARGET ← members[0], members[-1] | фиксированные подписи (2) |
| `nominal_projection.py:587` | `resolve_forms` | MORPHOLOGY | TARGET ← j, j | поля формы ← form_rows(variants) |
| `pragmatics.py:80` | `interpret` | SPEECH_ACT | TARGET ← (start, end) + PREVIOUS ← context | подписи ← FUNCTIONS |
| `probes.py:119` | `sites` | MORPHOLOGY, SPELLING | TARGET ← address | поля формы ← формы из supports[morph] |
| `probes.py:135` | `sites` | ATTACHMENT | TARGET ← address | головы из supports[head] |
| `probes.py:146` | `sites` | RELATION | TARGET ← address + GOVERNOR ← describe(tokens, heads[0]) | метки дуг из supports[head] |
| `probes.py:168` | `sites` | STRUCTURE | TARGET ← address | связь и маркер из supports[head] |
| `reference.py:272` | `resolve` | REFERENCE | TARGET ← f'{token.surface} [{token.start},{token.end})' | подписи ← живые референты после согласования |
| `scopes.py:59` | `nominal_assertion` | PREDICATION | TARGET ← left, root | фиксированные подписи (2) |
| `scopes.py:123` | `next_clause` | MORPHOLOGY | TARGET ← i, i | поля формы ← tuple(lemmas) |
| `scopes.py:139` | `next_clause` | SHARED_SUBJECT | TARGET ← subject, indices[-1] | tuple((describe(prefix.tokens, j) for j, *_ in choices)) |
| `semantic_choices.py:190` | `resolve` | S01–S22 | передача исходной схемы | без изменений |
| `slots.py:62` | `choose` | slots.validate_slots | передача исходной схемы | без изменений |
| `slots.py:95` | `validate_slots` | SPELLING | TARGET ← i | предложенное исправление ← form.correction |
| `slots.py:166` | `validate_slots` | SUBJECT | TARGET ← root | tuple(options) |
| `slots.py:309` | `validate_slots` | ROLE | TARGET ← target + GOVERNOR ← f'{head.surface} [{address}' | роли ← Solution.supports()[slot] |
| `speech.py:164` | `separate` | BOUNDARY | TARGET ← f'{tokens[i].surface} [{tokens[i].start},{tokens[i].end})' | фиксированные подписи (2) |
| `syntax_selection.py:48` | `choose_dependencies` | MORPHOLOGY | TARGET ← describe(forest.tokens, i) | поля формы ← tuple((f.lemma for f in variants)) |
| `syntax_selection.py:79` | `choose_dependencies` | STRUCTURE | TARGET ← describe(forest.tokens, i) | поля dependency, governing_word ← forest.options |
| `templates.py:77` | `resolve_senses` | PHRASE, SENSE | TARGET ← (step.tokens[members[0]].start, step.tokens[members[-1]].end) | поля meaning, mode либо подписи ← choices |
| `voice.py:55` | `resolve_voice` | VOICE | TARGET ← min(subject, root), max(subject, root) | фиксированные подписи (2) |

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

В P30.1 добавлена ось VOICE. Для «Дом строится рабочими» сначала выбирается пассивное или непассивное чтение. В пассивном чтении «дом» уже занимает OBJECT. Роль «рабочими» уточняется отдельно. Выбор SUBJECT закрывает позицию исполнителя для второго независимого дополнения. Составное будущее P30.4 не требует новой оси. Замеры Russian-GSD ниже относятся к версии до этих изменений.

Проверены 40 мест формирования и 6 мест передачи схемы. Для каждой из 22 семантических категорий проверены выбор обоих оставшихся вариантов, отказ, неопределённость и ответ вне набора. Проверка с подставными ответами устанавливает корректность привязки. Она не измеряет точность языковой модели.

В примере «Я увидел туриста с биноклем» выбор глагола оставляет вопрос о роли. В тестовом комплекте из четырёх рамок две отпадают по падежу или предлогу. Из оставшихся двух выбирают отдельной пробой. При единственной доказанной роли второго вызова нет. В отсутствие применимых рамок сохраняются 14 вариантов. Набор из опыта с JEV вручную не воспроизводится.

### Перенос схем

На 48 контрольных фразах создано 4 схемы, повторно использовано 16 раз. Для отдельной проверки взяты первые 100 предложений из тестовой части UD Russian-GSD r2.19 длиной 4–10 слов по пробелам. Каждые 20 предложений журнал открывался заново. Локальный исполнитель отвечал «?». На окно действовали отдельные лимиты по 30 000 для решателя, структуры и признаков.

| Предложения | Новые схемы | Повторные применения | Всего проб |
|---|---:|---:|---:|
| 1–20 | 4 | 0 | 4 |
| 21–40 | 3 | 5 | 8 |
| 41–60 | 2 | 7 | 9 |
| 61–80 | 1 | 6 | 7 |
| 81–100 | 1 | 10 | 11 |
| Итого | 11 | 28 | 39 |

Из 61 предложения без пробы одно получило допустимый разбор, 60 остались без разбора. Вычислительных остановок не было.

Воспроизведение из корня проекта с `PYTHONPATH=src` — `python -m tools.v8_probe_transfer /path/to/ru_gsd-ud-test.conllu`.

### Дополнительные выборки Russian-GSD

В каждой выборке свой пустой журнал. Ответ всегда «неясно». Учитываются предложения длиной 4–10 слов. В test пропущены первые 100 подходящих предложений из предыдущего замера.

| Выборка | Предложений | Новые схемы | Повторные применения | Без разбора | Лимит вычислений |
|---|---:|---:|---:|---:|---:|
| test, 101–190 | 90 | 12 | 30 | 48 | 0 |
| dev, 1–170 | 170 | 15 | 56 | 99 | 0 |

Сохранённая схема использована в 86 случаях из 113 (76,1 %). Ответ «?» оставляет вопрос открытым. Точность выбора модели не измерялась.

Все 107 предложений с пробой из `c5f9d38` снова дошли до выбора. Добавились шесть предложений. Среди 147 отказов в 40 есть слово без локальной связи, в 32 не собрано единое дерево, в 75 дерево есть, но проверка фрагмента не дала допустимого чтения.

| Пример | Проверяемый результат |
|---|---|
| test-s489 · Роман был принят и напечатан в рекордно короткие сроки. | Уточняется функция «был». При выборе пассива оба действия относятся к роману. |
| dev-s495 · В 1994 году были проведены раскопки и обнаружен фундамент храма. | Первый выбор касается связи «1994» с «году». У кратких причастий разные подлежащие. При записи «году» проверяется по точному признаку второго предложного падежа (`loc2`). |
| test-s512, dev-s439 · Округ коммуны -- Аяччо. Округ коммуны -- Тюль. | Утверждение или фрагмент. «Округ коммуны» сохраняется как группа. Для «Аяччо» запись блокирует неподтверждённая морфология сказуемого. |
| test-s569 · Население -- 6240 человек. | Та же проба. Группа «6240 человек» сохраняется целиком. Это не проверка числового вывода. |
| dev-s6 · Безгачиха -- деревня в Бабушкинском районе Вологодской области. | После подтверждения утверждения остаются варианты связей внутри правой группы. |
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
