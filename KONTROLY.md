# KONTROLY.md - kontroly kódu (Bandit-like, Ruff, Flake8) - pro Clauda

**Účel:** přečíst PŘED každým během kontrol. Říká, co spustit, s jakým nastavením, co je známé/akceptované a co je výchozí stav,
aby se nepřeplácelo na starých nálezech a nové chyby byly vidět hned.

## 1. Co je k dispozici v prostředí (ověřit `which ruff flake8 bandit`; síť pro pip bývá vypnutá)

| nástroj | stav v poslední relaci | poznámka |
|---|---|---|
| Ruff | `/root/.local/bin/ruff` (je) | pokrývá i Bandit pravidla (`S`) a Pyflakes (`F`) |
| Flake8 | `/root/.local/bin/flake8` (je) | pycodestyle + Pyflakes |
| Bandit | **není** (a `pip install` nejde) | náhrada: Ruff `S` + `dev_tools/lint_lite.py` (B101/B102/B110/B112/B307...) |
| Pyflakes | není samostatně | je ve Flake8 a Ruff `F`; navíc `dev_tools/check_names.py` |

Když se nástroj nenajde: použít `lint_lite.py`, výslovně to napsat uživateli (nesmí se tvrdit, že proběhl Bandit).

## 2. Příkazy (spouštět ve složce, která obsahuje `borehole_sections/`; zip nejdřív rozbalit mimo repozitář)

```
ruff check --config dev_tools/ruff.toml borehole_sections --output-format concise
flake8 --config dev_tools/.flake8 borehole_sections
python3 dev_tools/lint_lite.py borehole_sections 120
python3 dev_tools/check_names.py borehole_sections
BOREHOLE_PKG_PARENT=<složka> python3 -m unittest discover -s tests -p "test_*.py"
python3 dev_tools/run_checks.py <složka>        # syntaxe + jména + lint_lite + testy najednou
```
Nastavení: limit řádku **120**, Ruff `E,F,W,B,S`, ignorováno `B905`; Flake8 ignoruje `W503,W504`. Cílový Python 3.10.
POZOR: bez `BOREHOLE_PKG_PARENT` testy vezmou zip vedle `tests/` (starou verzi), ne rozpracovaný kód.

## 3. Výchozí stav (po práci na 0.28.0) - nové nálezy nad tento seznam jsou chyby

* **Ruff: 21 nálezů, všechny stará známá `B008`/`B023` (nic z `S`)**: `core.py` (`fence_polygons`: lambda/default `YY`,`YO`,`Y_`, vazba proměnných smyčky v `correlation_polygons`) a `model3d.py` (`_clip_convex`, lambda se `ax,ay,bx,by`). Jsou záměrné (lambda se volá hned ve stejné iteraci); neopravovat bez testů.
* **Flake8: 8 nálezů** - `E114/E116` komentáře v `patterns.py` (2x) a `model3d.py` (1x), `E127` `core.py` (`utm_authid...` okolí), `E128` `gui.py` (okolí `build(`), `E306` `core.py` (vnořená def v `fence_polygons`). Kosmetika, nic nového nepřibývat.
* **lint_lite:** `BLE001 (info)` = široké `except Exception` bez re-raise (~31): záměrné ("volitelná dekorace nesmí shodit řez", fallback NumPy v `accel.py`). `Cancelled` je `BaseException`, takže ji tyto bloky NEpolykají - nové `except Exception` je tedy bezpečné, `except BaseException`/holý `except:` NIKDY.
* **Bandit-like:** žádný nález. Pravidla, na která si dát pozor: B110 (try/except/pass -> `contextlib.suppress` nebo log), B112 (continue v except -> log), B101 (assert), `# nosec` jen s důvodem.
* **check_names:** všechny soubory `ok`.

## 4. Pravidla, která se v tomto projektu osvědčila

* Po každé úpravě `python3 -m compileall -q borehole_sections` + testy; před vydáním celý `run_checks.py`.
* Nová NumPy cesta = vždy referenční Python smyčka + test shody (viz `tests/test_speedups.py`, `test_accel.py`).
* Řádek max 120 znaků (lint_lite hlásí E501 > 120); nepoužívat `l` jako jméno proměnné (E741).
* `viewer3d.html` žádné nástroje nekontrolují: po změně otevřít v Chromiu přes Playwright (viz MAPA_KODU.md kap. 5), sledovat `pageerror` a konzoli, udělat screenshot.
* Co nástroje nepokryjí a stojí za ruční pohled: `tests/MANUAL_CHECKLIST.md`.
