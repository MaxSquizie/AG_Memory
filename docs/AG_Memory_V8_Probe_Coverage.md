# АГ-память V8. Сборка проб

Пути указаны относительно `src/ah/incremental/`. Строки с передачей схемы не создают дополнительного вопроса. Таблица показывает места в коде, а не частоту их исполнения.

## Места вызова и передачи

| Файл и строка | Функция | Ось или источник | Фокус | Различия |
|---|---|---|---|---|
| `composition.py:160` | `controlled` | MORPHOLOGY | фрагмент | различающиеся признаки формы или исправления |
| `composition.py:188` | `controlled` | CONTROL | фрагмент | подписи вариантов |
| `composition.py:225` | `controlled` | ATTACHMENT | фрагмент | подписи вариантов |
| `composition.py:343` | `composition` | SHARED_SUBJECT | фрагмент | подписи вариантов |
| `contextual.py:104` | `select` | contextual.decide | передача исходной схемы | без изменений |
| `contextual.py:121` | `decide` | DISCOURSE | фрагмент + предыдущая реплика | подписи вариантов |
| `coordination.py:29` | `shared_objects` | SHARED_OBJECT | фрагмент | подписи вариантов |
| `coordination.py:120` | `series` | MORPHOLOGY | фрагмент | различающиеся признаки формы или исправления |
| `coordination.py:139` | `series` | MORPHOLOGY | фрагмент | различающиеся признаки формы или исправления |
| `coordination.py:146` | `series` | COLLECTIVE | фрагмент | подписи вариантов |
| `degrees.py:55` | `compare` | MORPHOLOGY | фрагмент | различающиеся признаки формы или исправления |
| `degrees.py:73` | `compare` | SCALE | фрагмент | подписи вариантов |
| `degrees.py:160` | `select` | degrees.compare | передача исходной схемы | без изменений |
| `dependent.py:55` | `infinitive` | MORPHOLOGY | фрагмент | различающиеся признаки формы или исправления |
| `dependent.py:79` | `infinitive` | CONTROL | фрагмент | подписи вариантов |
| `dependent.py:119` | `dependent_regions` | CONTROL | фрагмент | подписи вариантов |
| `ellipsis.py:103` | `recover` | ELLIPSIS | фрагмент | подписи вариантов |
| `event_links.py:108` | `propose` | CAUSAL_HYPOTHESIS | фрагмент | подписи вариантов |
| `frontier.py:128` | `narrow` | probes.sites | передача исходной схемы | без изменений |
| `frontier.py:164` | `choose` | структурные вызовы choose | передача исходной схемы | без изменений |
| `frontier.py:317` | `evaluate` | DIALOGUE | фрагмент | подписи вариантов |
| `grammar.py:97` | `modality` | MODALITY | фрагмент | подписи вариантов |
| `groups.py:117` | `detached` | DETACHED | фрагмент | подписи вариантов |
| `groups.py:132` | `detached` | MORPHOLOGY | фрагмент | различающиеся признаки формы или исправления |
| `groups.py:176` | `insert_span` | GROUP | фрагмент | подписи вариантов |
| `groups.py:192` | `insert_span` | MORPHOLOGY | фрагмент | различающиеся признаки формы или исправления |
| `groups.py:244` | `abbreviation` | EQUIVALENCE | фрагмент | подписи вариантов |
| `nesting.py:305` | `resolve` | CLAUSE, SCOPE, TEMPORAL | части A и B | подписи вариантов |
| `nesting.py:338` | `resolve` | SOURCE | фрагмент | подписи вариантов |
| `pragmatics.py:80` | `interpret` | SPEECH_ACT | фрагмент + предыдущая реплика | подписи вариантов |
| `probes.py:119` | `sites` | MORPHOLOGY, SPELLING | фрагмент | различающиеся признаки формы или исправления |
| `probes.py:135` | `sites` | ATTACHMENT | фрагмент | слова с адресами |
| `probes.py:146` | `sites` | RELATION | фрагмент + вершина | подписи вариантов |
| `probes.py:168` | `sites` | STRUCTURE | фрагмент | подписи вариантов |
| `reference.py:236` | `resolve` | REFERENCE | фрагмент | подписи вариантов |
| `scopes.py:94` | `nominal_clause` | PREDICATION | фрагмент | подписи вариантов |
| `semantic_choices.py:183` | `resolve` | S01–S22 | передача исходной схемы | без изменений |
| `slots.py:56` | `choose` | slots.validate_slots | передача исходной схемы | без изменений |
| `slots.py:89` | `validate_slots` | SPELLING | фрагмент | подписи вариантов |
| `slots.py:129` | `validate_slots` | SUBJECT | фрагмент | подписи вариантов |
| `slots.py:222` | `validate_slots` | ROLE | фрагмент + вершина | роли после проверки рамок |
| `speech.py:164` | `separate` | BOUNDARY | фрагмент | подписи вариантов |
| `syntax_selection.py:29` | `choose_dependencies` | STRUCTURE | фрагмент | отношение и/или вершина |
| `templates.py:77` | `resolve_senses` | PHRASE, SENSE | фрагмент | значение и режим либо чтение выражения |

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

В структурном разборе варианты получены из совместимых решений, путей леса или локально построенных альтернатив. Ответ выбирает подмножество. Смена вершины не назначает семантическую роль.

`with_valency()` добавляет рамки к ограничениям разбора. Совместимость с падежом и предлогом проверяет `role_choices()`. Решатель исключает связь с вершиной, если все применимые рамки исключают все её роли. При неполных сведениях о применимости рамок исходные варианты сохраняются.

Перечень строится командой `python -m tools.v8_probe_inventory` с `PYTHONPATH=src`. Проверки используют локальные ответы без модели.

## Измерения без модели

Проверены 38 мест формирования и 6 мест передачи схемы. Для каждой из 22 семантических категорий проверены выбор обоих оставшихся вариантов, отказ, неопределённость и ответ вне набора. Проверка с подставными ответами устанавливает корректность привязки. Она не измеряет точность языковой модели.

В примере «Я увидел туриста с биноклем» выбор глагола оставляет вопрос о роли. В тестовом комплекте из четырёх рамок две отпадают по падежу или предлогу. Из оставшихся двух выбирают отдельной пробой. При единственной доказанной роли второго вызова нет. В отсутствие применимых рамок сохраняются 14 вариантов. Набор из опыта с JEV вручную не воспроизводится.

### Перенос схем

На 48 контрольных фразах создано 4 схемы, повторно использовано 16 раз. Для отдельной проверки взяты первые 100 предложений из тестовой части UD Russian-GSD r2.19 длиной 4–10 слов по пробелам. Каждые 20 предложений журнал открывался заново. Локальный исполнитель отвечал «?». На окно действовали отдельные лимиты по 30 000 для решателя, структуры и признаков.

| Предложения | Новые схемы | Повторные применения | Всего проб |
|---|---:|---:|---:|
| 1–20 | 2 | 0 | 2 |
| 21–40 | 0 | 4 | 4 |
| 41–60 | 3 | 2 | 5 |
| 61–80 | 3 | 3 | 6 |
| 81–100 | 1 | 5 | 6 |
| Итого | 9 | 14 | 23 |

Повторное применение составило 14 из 23 (60,9 %). Устойчивое замедление роста числа схем на этой выборке не установлено. Из 77 предложений без пробы одно получило допустимый разбор, 11 достигли вычислительного лимита, 65 остались без допустимого разбора. Эти 76 случаев нельзя засчитывать как устранение неоднозначности грамматикой.

Воспроизведение из корня проекта с `PYTHONPATH=src` — `python -m tools.v8_probe_transfer /path/to/ru_gsd-ud-test.conllu`.
