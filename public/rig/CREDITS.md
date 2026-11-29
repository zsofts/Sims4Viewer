# Источники манекенов

## mesh/ и skin/

Базовые меши (`.simgeom` → JSON) и текстуры кожи взяты из проекта
**TS4CASTools** (CmarNYC-Tools), лицензия **GPL-3.0**.

- Репозиторий: https://github.com/CmarNYC-Tools/TS4CASTools
- Исходные файлы: `src/CASTools/Resources/*.simgeom`, `*Skin.png`, `*Underwear.png`
- Загрузка и конвертация: `tools/fetch_rigs.py`

Меши: взрослые (`yf`, `ym`), ребёнок (`cu`), тоддлер (`pu`), младенец (`iu`),
кот (`ac`, `cc`), собака (`ad`, `cd`), малая собака (`al`), лиса (`ax`),
лошадь (`ah`, `ch`). Части — Body, Head, Shoes, EarsUp, Tail на LOD0.

## Man.glb / Woman.glb / mannequin_skin.png

Взрослые манекены с полным скелетом (165 костей `b__*`) и UV-развёрткой,
использовались в проекте до добавления остальных возрастов и видов.

## Спецификации форматов

Парсеры в `ts4/` написаны по описаниям форматов из:

- **s4pi / Sims4Tools** (s4ptacle) — GPL-3.0: DBPF, RCOL, GEOM, RLE2/RLES,
  сжатие RefPack/QFS.
- **TS4SimRipper** (CmarNYC-Tools) — GPL-3.0: CASP версий 27–52, LRLE,
  RegionMap, перечисления BodyType / AgeGender / Species / Occult.
