# Дневники разработчиков: скриптовый API до 4.0

Выборка дневников #31, #204, #222, #240, #253, #294, #332, #343, #352, #359–360 и #372; она не является полным перечислением всех 370 дневников или всех патчноутов. Это исторический указатель для поиска возможностей и миграции, а не нормативная документация. Дневники часто предварительные; номер версии означает объявленный цикл, не обязательно первую стабильную поставку. За 2.x, 3.2, 3.7 и 3.10–3.11 выборка неполна.

Проверка: установленная 4.6.0 (3d1a), `script_documentation` создана 2026-11-28; состав активных при создании модов неизвестен. Метка **лог** означает точное имя в тексте соответствующего лога, не гарантию scope или сигнатуры. **Файлы** означает найденное определение/документацию в loose vanilla. **Не подтверждено** не означает удаления: scripted-объекты, поля и defines могут отсутствовать в логах движка. Учитывать DLC, моды и изменения версии; перед реализацией прочитать конкретный блок в игре и соответствующий лог. Логи движка и индекс loose-файлов не покрывают всё содержимое DLC.

## 2016 и основы

- Дневник #31: `scripted_triggers`, `scripted_effects` и цепочки event targets для переходов по scope. Исторические примеры относят к ранней игре; не копировать устаревшие defines и структуры из примеров без сверки. [1]

## 3.0–3.1: переменные, значения и списки

- `fire_on_action` запускает on_action; эффект подтверждён логом. [2]
- `check_variable_arithmetic`, `export_modifier_to_variable`, `export_resource_stockpile_to_variable`, `export_resource_income_to_variable`, `export_trigger_value_to_variable` присутствуют в логах. Арифметическая проверка не изменяет саму переменную; экспорт триггера для сложной формы использует `parameters`. [2, 3]
- `trigger:<триггер>` и `scope.variable` позволяют ссылаться на числовые триггеры и переменные в подходящих местах; это не означает, что любой триггер или любое поле допускает такое значение. Исторический числовой пример `trigger:num_pops` требует проверки после переработки населения 4.0, см. ниже. [3]
- `ordered_owned_fleet` с `limit`, `position`, `order_by`, `inverse` описан как упорядоченный обход; сверять разрешённый scope и доступные iterator-формы в логе. `round_variable_to_nearest` упомянут в #222, но точное имя в текущих логах не найдено; не использовать без проверки замены. [3]
- Старое присваивание переменной через `value = { scope = ... variable = ... }` объявлено удалённым в 3.1; использовать поддерживаемое выражение с точкой после проверки нужного контекста. Нулевое значение переменной, согласно #204, больше не очищается автоматически; для удаления описан `clear_variable`. [2, 3]
- `add_modifier` получил `time_multiplier`, а числовые значения и множители стали шире поддерживать переменные; совместимость зависит от конкретного поля. [3]

## 3.3–3.6: script values, модификаторы и события

- 3.3: `value:<имя>` обращается к определению из `common/script_values`; `modifier:<имя>` возвращает применённое значение модификатора в соответствующем scope. Параметры script value могут передаваться `|PARAMETER|значение|`. В 4.6 сверять `common/script_values` и используемую сигнатуру. [4]
- `complex_trigger_modifier` с `trigger`, `parameters`, `mode` позволяет вычислять подходящие параметризованные числовые триггеры; не приравнивать к произвольному условию. Примеры #240 используют подсчёт и расстояние. [4]
- 3.4: пользовательские ad hoc модификаторы можно объявлять в скрипте и затем использовать, в частности через `modifier:`; сами по себе они ничего не делают. `mult` в некоторых triggered-модификаторах масштабирует эффект. Поля и правила отображения перепроверять на текущей версии: в 4.6 дополнительно меняли отображение triggered modifiers. [5, 12]
- Наследование событий: `base = <event_id>` и очистка унаследованных элементов через `desc_clear`, `option_clear`, `picture_clear`, `show_sound_clear`. Для применения проверить конкретный тип события и актуальную документацию. [5]
- `common/tradable_actions` позволяет задавать условия и эффекты торгуемых действий, включая `potential`, `active`, `on_traded_effect`, `fire_and_forget`; сверить текущий README и DLC/контекст. [5]
- 3.5: `can_be_upgraded` присутствует в логе триггеров; опубликованная копия #267 относит его к флотам, кораблям и мегасооружениям. `inline_script` подставляет блок из `common/inline_scripts`; актуальную схему и параметры читать в `common/inline_scripts/00_README.txt`. В #267 также названы списки `random/every/any_archaeological_site`, `owned_nonprimary_starbase`, `max_starbase_capacity`, `used_starbase_capacity_integer`, `used_starbase_capacity_percent` и `on_activate` у политик: эти имена не проверялись по отдельности. [6]
- 3.6: объявлено удаление модификатора `pop_assembly_speed`; точное имя не найдено в текущем `modifiers.log`. Не подбирать замену автоматически: нужно понять, какая сборка и какой scope нужны. [7]

## 3.8–3.11: изменения лидеров и интерфейса

- 3.8: `copy_flags_and_variables_from` — эффект копирования флагов и переменных между scopes, присутствует в `effects.log`; `initializer = random` упомянут для `spawn_system`. Поддержка event-поля `major` и event-trigger `potential` объявлена удалённой в бета-примечаниях: сверять фактический тип события. [8]
- 3.9: для `graphical_culture` объявлена поддержка scope мегасооружения; триггер присутствует в логе, scope нужно прочитать в его текущей записи. [9]
- 3.11: `last_resolution_category_changed` — триггер, подтверждён логом; `is_urban_planet` — scripted trigger, определение найдено в `common/scripted_triggers/00_scripted_triggers.txt`. [10]
- 3.11: поля лидера `negative`, `subclass_trait`, `destiny_trait`, `veteran_class_locked_trait` объявлены заменёнными на `leader_trait_type`. Defines `LEADER_RULER_MONARCH_EXPERIENCE`, `LEADER_RULER_HEIR_EXPERIENCE`, `LEADER_GOVERNOR_MONTHLY_EXPERIENCE` объявлены переименованными в `LEADER_RULER_EXPERIENCE`, `LEADER_HEIR_EXPERIENCE`, `LEADER_ASSIGNED_MONTHLY_EXPERIENCE` соответственно. Это история миграции: перед применением искать текущие ключи и семантику в defines. [10]
- 3.11: `not_potential_override_text_key` и `show_if_not_potential` объявлены для некоторых triggered modifiers; `on_army_disbanded` — on_action. Проверить поддержку для конкретного типа объекта. [10]

## 3.12–3.14: кризисы, виды и космические бури

- 3.12: `activate_crisis_progression = <path_name>` заменил исторический пример `activate_crisis_progression = yes`, поскольку появились именованные пути кризиса. Эффект присутствует в логе. Для игровой механики путей нужны Nemesis или The Machine Age; сверить действующие ограничения DLC. [11]
- 3.12: `advanced_authority_refresh` — эффект обновления проверок смены власти, есть в логе; `founder_species` объявлен event target для страны. `can_be_stolen` для реликвий, `outliner_trigger` и `use_planet_resource` для мегасооружений — поля, а не универсальные эффекты; проверять текущую схему. [11]
- 3.12: `ship_shield_penetration_add` и `ship_armor_penetration_add` обнаружены в `modifiers.log`. `triggered_species_modifier` добавлен для признаков вида; `bound_to_planet_classes` — для признаков обитаемости. [11]
- 3.12: `count_traits` в том же списке объявлений переименован в `count_species_trait`; оба точных имени не найдены в локальных логах. Проверить источники и актуальный аналог, а не считать раннее объявление действующим. `reset_decline` также не найден в логах 4.6.0. [11]
- 3.12: `is_fallen_machine_empire` заменяли на `is_fallen_empire_machine`, `is_berserk_fallen_machine_empire` переименовывали в `is_fallen_empire_berserk_machine`. Определения новых имён найдены среди scripted triggers; это не гарантия тождественности условий в каждом моде. [11]
- 3.12: `has_cybernetic_ascension`, `has_genetic_ascension`, `has_psionic_ascension`, `has_synthetic_ascension`, `has_ascension_path` объявлены scripted triggers. Проверять определения в текущих файлах, прежде чем считать их встроенными triggers. [11]
- 3.13: `is_infertile`, `num_asteroid_belts` присутствуют в логе triggers; `planet_crime_floor_add` — в логе modifiers. `on_storm_encountered`, `on_storm_entered_system`, `on_storm_left_system` объявлены on_actions, их scopes проверить в определениях. [12]
- 3.13: у `spawn_planet` объявлен `generate_random_name`, у `create_species` — `mod_name_affix`, для месторождений — `keep_deposit_on_terraform`; это параметры конкретных эффектов/объектов, а не самостоятельные команды. [12]
- 3.14: `is_last_acquired_specimen` и `is_last_acquired_specimen_rarity` обнаружены в логе триггеров; проверить поддерживаемый scope и доступность механики. [13]

## Что сломалось после 4.0

- 4.0 заменяет старые операции по отдельным поселениям на операции по группам. В #372 перечислены `random_owned_pop` / `any_owned_pop` → `random_owned_pop_group` / `any_owned_pop_group`; новые формы подтверждены логами. `create_pop`, `kill_pop`, `move_pop` описаны как требующие перехода к операциям над группами: для каждой задачи отдельно выяснять эффект и количество, а не переименовывать вслепую. [14]
- В тестовой 3.99.1 `num_pops` как встроенный trigger заменяли на `pop_amount`, но #372 одновременно обещал возможную scripted-обёртку `num_pops`. В локальных логах наличие этих слов в чужом описании не доказывает определения; поиск индекса не нашёл определения `num_pops` как отдельного объекта. Проверять доступный scope, встроенный или scripted тип и единицы в актуальной установке. [14, 15]
- 4.0: население и рабочая сила пересчитаны, а видовые производственные бонусы во многих случаях заменены дополнительной рабочей силой. Старые модификаторы выработки с черт и их баланс не переносить буквально; учитываются также расходы рабочих мест. В 4.5 этики и фракции перестали определять отдельные pop groups, см. соседний справочник. [14]
- 4.0.18: `defense_armies_add` объявлен устаревшим и удалённым в пользу `planet_defense_armies_add`; сверять текущий scope и содержимое файла. [16]

## Источники

1. Дневник #31: https://store.steampowered.com/news/posts/?appids=281990&enddate=1462271052
2. #204: https://store.steampowered.com/news/posts/?appids=281990&enddate=1619092780&feed=steam_community_announcements
3. #222: https://store.steampowered.com/news/posts/?appids=281990&enddate=1631186128&feed=steam_community_announcements
4. #240: https://store.steampowered.com/news/posts/?appids=281990&enddate=1644494727&feed=steam_community_announcements
5. #253: https://store.steampowered.com/news/posts/?appgroupname=Stellaris&appids=281990&enddate=1651768638&feed=steam_community_announcements
6. Копия дневника #267 и примечаний 3.5: https://stellarisupdateblog.wordpress.com/2022/09/16/dd267-patch-note-3-5-fornax-ia-performance-et-modding/ (вторичный источник).
7. Бета 3.6: https://store.steampowered.com/news/posts/?appids=281990&enddate=1669194643&feed=steam_community_announcements
8. #294: https://store.steampowered.com/news/posts/?enddate=1681383959&feed=steam_community_announcements
9. Цикл 3.9: https://store.steampowered.com/news/posts/?appids=281990&enddate=1693998019&feed=steam_community_announcements
10. #332: https://store.steampowered.com/news/posts/?appids=281990&enddate=1709025254&feed=steam_community_announcements
11. #343: https://store.steampowered.com/news/posts/?appgroupname=Stellaris&appids=281990&enddate=1714740824&feed=steam_community_announcements
12. #352: https://store.steampowered.com/news/posts/?appids=281990&enddate=1725984428&feed=steam_community_announcements
13. #359–360: https://store.steampowered.com/news/posts/?appgroupname=Stellaris&appids=281990&enddate=1735319682&feed=steam_community_announcements
14. #372: https://store.steampowered.com/oldnews/?appgroupname=Stellaris&appids=281990&enddate=1740816000&feed=steam_community_announcements
15. Бета 3.99.1: https://store.steampowered.com/news/posts/?appids=281990&enddate=1742288410&feed=steam_community_announcements
16. 4.0.18: https://store.steampowered.com/news/posts/?appids=281990&enddate=1747306849&feed=steam_community_announcements
