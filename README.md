# Stellaris Workflow

Локальный toolkit для разработки модов Stellaris: индексирование игровых данных,
поиск объектов и локализаций, ссылки на использования, диагностика конфликтов
модов, анализ журналов и ограниченная работа с сохранениями.

## Быстрый старт

Требуется Python 3.11+ и PowerShell:

```powershell
.\tools\Stellaris-Query.ps1 index
.\tools\Stellaris-Query.ps1 search tech_lasers_1 --limit 5
.\tools\Stellaris-Query.ps1 show tech_lasers_1 --limit 1
.\tools\Stellaris-Query.ps1 refs tech_lasers_1 --limit 5
```

Для прямого запуска:

```powershell
python -X utf8 -m tools.stellaris_toolkit search tech_lasers_1 --limit 5
```

Подробное описание команд находится в `tools/stellaris_toolkit/README.md`, а
инструкции для workflow и структурного разбора — в `tools/stellaris-skills/`.

## Структура

- `tools/stellaris_toolkit/` — исходники toolkit и тесты;
- `tools/Stellaris-Query.ps1` — PowerShell wrapper;
- `tools/stellaris-skills/` — workflow, Pyradox и CWTools-инструкции;
- `tools/stellaris_pyradox.py` — вспомогательная интеграция Pyradox;
- `tools/STELLARIS_MODDING_TOOLS.md` — обзор инструментов;
- `tools/Parse-Stellaris.ps1` — вспомогательный скрипт разбора.

Индексы, кеши, логи, сейвы, виртуальные окружения и файлы установленной игры в
репозиторий не входят.
