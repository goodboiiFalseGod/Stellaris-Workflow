---
name: stellaris-cwtools
description: Проверять синтаксис скриптов Stellaris и модов через локальный CWTools. Использовать для диагностики Paradox Script; учитывать ограничения синтаксиса Stellaris 4.6.
---

# CWTools для Stellaris

Локальная установка: `E:/SteamLibrary/steamapps/common/Stellaris/.tools/cwtools`.
Официальный CWTools VSCode 0.10.31 распакован в `vscode/extension`; Windows-сервер содержит собственный .NET 9 runtime. Глобальное расширение VSCode не установлено. Парсер доступен агенту через PowerShell; системные Python и .NET не изменены.

## Проверка синтаксиса

В PowerShell 7 на .NET 9+ (в этой среде .NET 10):

```powershell
& 'E:/SteamLibrary/steamapps/common/Stellaris/.tools/cwtools/Parse-Stellaris.ps1' 'E:/SteamLibrary/steamapps/common/Stellaris/BalanceTuning/common'
```

Параметр принимает файл или каталог; каталог обходит `.txt` рекурсивно. Возвращает объекты `file`, `parsed`, `error`; код 1 означает хотя бы одну ошибку. В отдельном процессе использовать `pwsh -NoProfile -File ...` для надёжной проверки exit code. Скрипт ничего не переписывает. Для `.yml` применять отдельную проверку локализаций.

Это синтаксическая проверка, а не подтверждение семантики, совместимости или загрузки игрой. CWTools 0.10.31 не понимает встречающийся в ванильной 4.6 синтаксис `overlord? = {` и `owner? = {`. Такие сообщения сначала сравнивать с ванилью; не удалять `?` для удовлетворения валидатора. При BalanceTuning два файла проходят, policies и nomad situations останавливаются на таком синтаксисе. Воспроизводимый отчёт: `balance-modern-parse-report.json` в установке.

## Отдельная проверка кодировки

Успешный разбор CWTools **не проверяет требования загрузчика Stellaris к BOM**. Перед приёмкой изменённых файлов выполнить отдельную проверку: скрипты `.txt` — UTF-8 без BOM, локализации `.yml` — UTF-8 с BOM. Проверять также активную копию после синхронизации.

Пример проверки каталога мода через существующий локальный Python; чтение без изменения файлов:

```python
from pathlib import Path

for path in Path("BalanceTuning").rglob("*"):
    if path.suffix.lower() not in {".txt", ".yml"}:
        continue
    data = path.read_bytes()
    data.decode("utf-8-sig", errors="strict")
    has_bom = data.startswith(b"\xef\xbb\xbf")
    assert has_bom == (path.suffix.lower() == ".yml"), str(path)
```

Неверный BOM скрипта может заставить движок читать вложенные блоки как отдельные объекты: в политиках появляются `policy_allow`, `policy_option`, `policy_}`. Журнал может указывать `Expected format is "key={" ... verify encoding is UTF8 (no BOM)`. Исправлять только BOM, проверяя сохранность остального содержимого; не менять допустимый синтаксис ради парсера. После исправления требуется полный перезапуск игры, чтобы заново загрузить скрипты; до него не считать игровую проверку выполненной.

## Правила и ограничения CLI

Актуальные правила склонированы в `rules`, исходный HEAD при установке `99147efe8072b331005b50536762dcc0b8573224`. Современный сервер находится в `vscode/extension/bin/server/win-x64/CWTools Server.exe` и использует LSP по stdin/stdout; не запускать как обычную консольную проверку. Для полной семантики требуются LSP-клиент, контекст ванили и проверка соответствия правил версии игры.

Старый официальный NuGet CLI 0.0.15 находится в `bin`; его `parse` не реализован и падает, а семантика несовместима с новыми правилами. Не использовать его как основной валидатор. NuGet 0.6.0-alpha не установился из-за отсутствующего `DotnetToolSettings.xml`. Проверенный путь — современная DLL через предоставленный helper.

Источники: https://github.com/cwtools/cwtools-vscode/releases/tag/0.10.31 и https://github.com/cwtools/cwtools-stellaris-config. При обновлении сохранять источник и версию, повторять положительную и отрицательную проверку парсера; файлы игры не менять.
