# Изменения скриптового API из дневников

Срез: установленная Stellaris 4.6.0 (3d1a); script_documentation от 2026-11-28, происхождение и список включённых модов документации не установлены. Ниже не полный перечень дневников. Документация подтверждает наличие имени, но не обязательно корректность применения, scope и семантику. Перед использованием проверять соответствующую запись логов, игровые файлы и версию. Отсутствие в логах не доказывает отсутствие параметров объектов и scripted values.

## Переменные и значения

- `check_variable_arithmetic` — проверка результата арифметики над переменными; `export_modifier_to_variable`, `export_resource_stockpile_to_variable`, `export_resource_income_to_variable` экспортируют соответствующие значения; `export_trigger_value_to_variable` экспортирует значение числового триггера. Все имена присутствуют в локальной документации 4.6.0.
- Для простых числовых триггеров дневник #222 описывает `trigger:<имя>` и переходы по scope через точку; для параметризованных — `export_trigger_value_to_variable` с `parameters`. Проверять допустимость конкретного триггера в его документации.
- `clear_variables` — эффект присутствует в локальной документации; в 4.6 упомянуты также имена вида `variable@this`. Точную сигнатуру см. в `effects.log`.
- История: старая форма копирования `{ scope = x variable = y }` для значения была удалена в 3.1; дневник #222 указывает обращение через точку. Не переносить старые примеры без проверки.

## Этика населения и фракции

- `pop_ethic_amount`, `pop_ethic_percentage` — триггеры; `pop_force_add_ethic`, `pop_force_remove_ethic`, `pop_force_transfer_ethic` — эффекты. Имена присутствуют в документации 4.6.0. Доли этик и фракций учитываются внутри групп населения: не предполагать одну этику на группу.
- `pop_has_ethic`, `pop_group_has_ethic` объявлены удалёнными в цикле 4.5 и не найдены в текущих логах триггеров. Для миграции рассмотреть `pop_ethic_amount` или `pop_ethic_percentage`, но выбрать проверку и порог по исходному смыслу: это не механическая замена.
- `pop_ethic_attraction_add`, `pop_ethic_attraction_mult` — модификаторы привлекательности всех этик; присутствуют в `modifiers.log`. Модификаторы отдельных этик генерируются для этик с `use_for_pops = yes` по примечаниям 4.6.
- `has_faction_with_ethic` — проверка фракции по основной этике с учётом фанатичного варианта; присутствует в `triggers.log`.
- Для типов фракций 4.5 объявлены `pop_ethics_filter`, `use_guiding_ethic_as_growth_factor`, `skip_creation_cooldown`; `attraction_custom_title`, `attraction_custom_desc` и define `POP_CURRENT_FACTION_WEIGHT` объявлены удалёнными. Эти поля не подтверждены отдельной документацией движка: сверять исходники и текущую версию.

## Идеологии и другие возможности

- `ideologies_enabled` — триггер настройки идеологий; присутствует в `triggers.log`. `is_target_ideology = yes` объявлен как поле типа резолюции Галактического сообщества.
- `remove_system` — эффект; `situation_progress_percent` — триггер; `colony_empire_size_mult`, `leader_lifespan_min` — модификаторы. Все имена присутствуют в соответствующих локальных логах.
- Для ситуаций объявлены `total_progress`, `section_weight`, генерируемые модификаторы `_max_progress_add/_mult` и `custom_tooltip_with_modifiers`; их фактические ключи и scope сверять с объектом и логами. Прежний `active_tooltip` подходов, согласно объявлениям 4.4.5, заменён новыми полями подсказок.
- Для станционных модулей объявлены `scripted_effect_cooldown`, `scripted_effect_cooldown_flag`, `scripted_effect_cooldown_flag_desc`. Для автоматизации scripted actions — блок `automation`, вложенный `options`, поле `parent` и триггер `has_automation_flag`. Проверить применимость в текущих файлах.
- 4.6 объявляет `keep_automodding` у `transfer_pop_amount` (значения `none`, `habitability_only`, `all`), `triggered_building_sets` у зданий и `triggered_buildings` у специализаций районов. Поля специализации `include`/`exclude` переименованы в `included_buildings`/`excluded_buildings`; сверять текущие данные.
- В примечаниях 4.6 также названы `guarantee_rare_or_dangerous_tech_add` и scripted value `count_owned_job_workforce`; по строковому поиску в локальных script_documentation они не найдены. Это не доказательство отсутствия: проверить игровые определения и актуальность до применения.

## Будущие версии

- Дневник #442 представляет `has_free_slot_for_building` и другие изменения как предварительные для 4.6.1/4.6.2. В текущей документации 4.6.0 этот триггер не найден. Не считать его доступным в 4.6.0 и перепроверить после обновления.

## Источники

- Дневник #204, переменные и экспорт: https://store.steampowered.com/news/posts/?appids=281990&enddate=1619092780&feed=steam_community_announcements
- Дневник #222, переменные и замена синтаксиса: https://store.steampowered.com/news/posts/?appids=281990&enddate=1631186128&feed=steam_community_announcements
- Цикл 4.4.5/4.5, ситуации и автоматизация: https://store.steampowered.com/news/posts/?appids=281990&enddate=1782990060
- 4.5, фракции и этики: https://store.steampowered.com/news/posts/?appids=281990&enddate=1787828430
- Дневник #441, предварительные примечания 4.6.0: https://store.steampowered.com/news/app/281990/view/687522870377578810
- Дневник #442, предварительные изменения 4.6.1/4.6.2: https://steamdb.info/patchnotes/26940520/
