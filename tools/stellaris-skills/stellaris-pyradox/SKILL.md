---
name: stellaris-pyradox
description: Разбирать таблицы и скрипты Stellaris в Python через pyradox для анализа баланса и сравнения модов. Не заменяет семантическую проверку CWTools или проверку в игре.
---

# pyradox для Stellaris

Из корня игры используй `.tools/pyradox/venv/Scripts/python.exe -X utf8`
и адаптер `tools.stellaris_pyradox`. Он возвращает `pyradox.Tree` и
проверен на распакованных TXT Stellaris 4.6.0 в `common`, `events` и
`prescripted_countries`. Версию установленной игры сверяй с
`launcher-settings.json`.

```python
from tools.stellaris_pyradox import parse_file

tree = parse_file('BalanceTuning/common/defines/99_balance_tuning.txt')
print(tree['NGameplay']['BRANCH_OFFICE_INCOME_SCALE'])
```

Для текста в памяти используй `parse(text)`, для обхода каталога —
`Path.rglob('*.txt')`. Повторяющиеся ключи и элементы обычных списков
читай через `tree.find_all(key)`. В смешанном блоке анонимные элементы
имеют ключ `None`; порядок доступен через `tree.items()`. Условный
макроблок хранится под исходным ключом вида `[[!PARAM]`, выражение
`@[ ... ]` — строкой. Расширенный цвет вида `rgb { 1 2 3 255 }`
хранится как дерево с ключом `rgb` и анонимными элементами каналов.

Адаптер предназначен для чтения и анализа Paradox Script. Для YAML
локализаций используй отдельные инструменты. Разбор не исполняет макросы,
не проверяет игровые scopes, modifiers и triggers. Не записывай дерево
обратно в скрипт через сериализацию pyradox.

Повторная установка зависимостей в корне игры. Pillow нужен для импорта
pyradox, хотя upstream не объявляет эту зависимость.

```powershell
$env:UV_CACHE_DIR = "$PWD/.tools/cache"
uv pip install --python .tools/pyradox/venv/Scripts/python.exe pyradox-txt-parser==5.0.1 Pillow==13.0.0
```

Источник и API: https://github.com/ajul/pyradox (src/pyradox/filetype/txt.py).
