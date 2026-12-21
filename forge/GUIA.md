# KAGENOCH · Guía del perfil

Todo lo que necesitas para instalar, mantener y entender tu README de perfil.
Este archivo vive en `forge/`, así que **no aparece en tu perfil**: solo lo ves tú dentro del repo.

---

## 0. Qué hay en el paquete

```text
Kagenoch/                      ← el repo especial de perfil (mismo nombre que tu usuario)
├── README.md                  ← lo que GitHub muestra en tu perfil
├── assets/                    ← todas las imágenes (SVG animados, generados)
│   ├── hero.svg               ← encabezado: wordmark, sigilo, roles que se escriben solos
│   ├── section-1…6.svg        ← encabezados de sección (I–VI)
│   ├── stack.svg              ← tech stack en "vista explotada" por capas
│   ├── project-1…4.svg        ← OPERA: tarjetas fijas + tus repos públicos (automáticas)
│   ├── codex.svg              ← tus 7 principios de ingeniería
│   ├── acta.svg               ← rosa de contribuciones (se actualiza sola cada día)
│   ├── btn-*.svg              ← botones de contacto
│   └── footer.svg             ← cierre con el lema
├── extras/
│   ├── avatar.png             ← foto de perfil con tu sigilo (1024×1024)
│   └── avatar.svg
├── forge/                     ← la "forja": el generador
│   ├── identity.json          ← TODO el texto (roles, stack, proyectos, códice…)
│   ├── build.py               ← convierte identity.json en los SVG
│   ├── requirements.txt
│   ├── data/github.json       ← lo crea el workflow: tus datos de GitHub del último sync
│   ├── fonts/                 ← Cinzel, JetBrains Mono, Noto Serif JP (licencia OFL)
│   └── GUIA.md                ← este archivo
└── .github/workflows/forge.yml  ← GitHub Actions: regenera los SVG con tus datos reales
```

Nada depende de servicios externos: las imágenes viven en tu repo y el texto está convertido a trazos
vectoriales, así que se ven igual en cualquier navegador y no se rompen si un servicio de terceros cae.

---

## 1. Antes de subir: decide tu cuenta principal

Hoy tienes dos cuentas:

| Cuenta | Estado |
|---|---|
| `Kagenoch` | Nueva: 1 repo (el del README), sin historial |
| `GTO-Shw` | 3 repos (clasificadores), logro *Pull Shark*, tu historial de commits |

Un perfil muy diseñado sobre una cuenta vacía se ve "todo fachada". Tienes dos caminos:

**Opción A — recomendada: una sola cuenta llamada Kagenoch, conservando el historial.**
1. En la cuenta nueva `Kagenoch`: *Settings → Account → Change username* y ponle otro nombre
   (p. ej. `kagenoch-old`). Así se libera el nombre sin borrar nada (borrar una cuenta no tiene vuelta atrás).
2. En `GTO-Shw`: *Settings → Account → Change username* → `Kagenoch`.
3. Crea en esa cuenta el repo público `Kagenoch` (vacío) y sube este paquete (paso 2).

Conservas repos, estrellas, contribuciones y logros. GitHub redirige los enlaces a tus repos antiguos,
pero **no** el enlace al perfil `github.com/GTO-Shw`: actualízalo en tu CV y LinkedIn.

**Opción B — empezar limpio en la cuenta nueva.**
Transfiere los repos útiles desde `GTO-Shw` (*Settings del repo → Transfer ownership*).
Los repos se mueven, pero la gráfica de contribuciones antigua no.

---

## 2. Instalación paso a paso

> Usa Git desde terminal: la carpeta `.github` empieza con punto y muchos exploradores de archivos la ocultan
> al arrastrar y soltar en la web.

```bash
git clone https://github.com/Kagenoch/Kagenoch.git
cd Kagenoch
# copia aquí TODO el contenido del zip (README.md, assets/, extras/, forge/, .github/)
git add .
git commit -m "KAGENOCH: identity profile"
git push
```

Después:

1. Pestaña **Actions** del repo → si GitHub lo pide, pulsa *Enable workflows*.
2. El push dispara el workflow **forge**: en ~1 minuto hace un commit `forge: refresh assets`
   y la rosa cambia de *AWAITING FIRST SYNC* a tus datos reales.
3. Si falla con un error 403 al hacer push: *Settings → Actions → General → Workflow permissions →
   Read and write permissions → Save*, y vuelve a correrlo (*Actions → forge → Run workflow*).
4. Edita en `README.md` los dos enlaces de contacto (`TU-USUARIO` de LinkedIn y tu correo).
5. Abre `github.com/Kagenoch` y revisa.

---

## 3. Personalizar

### Dónde se cambia cada cosa

| Quieres cambiar… | Edita… |
|---|---|
| Roles que se escriben en el hero | `identity.json → roles` |
| Lema, sello, nombre, clase, base, estado | `identity.json` (campos de arriba) |
| Tech stack (capas y chips) | `identity.json → stack` · `true` = principal (rombo dorado) |
| Tarjetas fijas de OPERA | `identity.json → opera.fixed` |
| Cuántas tarjetas y su orden | `opera.slots` (4) · `opera.order` (`fixed-first` o `auto-first`) |
| Tarjetas de respaldo (mientras no tengas repos públicos) | `opera.fallback` |
| Cómo se ve la tarjeta de un repo concreto | `opera.overrides` (ver abajo) |
| Ocultar un repo | `opera.exclude` · `archive.exclude` |
| Filas fijas del archivo (proyectos privados) | `archive.fixed` · máximo de filas: `archive.max` |
| Principios del códice | `identity.json → codex` |
| Presentación (`I'm Kage.`), ficha (`callsign…status`), enlaces | `README.md` directamente |

### Regenerar

- **Sin instalar nada:** haz commit del cambio en `forge/`; el workflow regenera todo solo.
- **En tu máquina:**
  ```bash
  pip install -r forge/requirements.txt
  python forge/build.py            # regenera (la rosa usa forge/data/acta.json si existe)
  python forge/build.py --sample   # rosa con datos de MUESTRA, solo para previsualizar
  ```
  No subas la versión `--sample`: dice SAMPLE DATA en rojo a propósito.

### OPERA y Archivo automáticos

Cada vez que corre la forja (diario, a mano, o cuando cambias algo en `forge/`):

1. **OPERA muestra 4 tarjetas** (`opera.slots`):
   - Primero tus **fijas** (`opera.fixed`). Hoy: *Emergency Analytics* y *Delivery Commerce*.
   - Los espacios restantes se llenan con tus **repos públicos**: primero los que fijes en tu perfil
     (*Customize your pins*), después los actualizados más recientemente. Llevan la marca `· LIVE`.
   - Si todavía no hay repos suficientes, entran las de **respaldo** (`opera.fallback`):
     *Fake-News Detector* y *Plant Disease Classifier*. Así OPERA nunca se ve vacía.
2. **Archive** lista los demás repos públicos (máximo `archive.max`), del más reciente al más antiguo,
   y al final tus filas fijas privadas (`archive.fixed`). Si no hay nada que listar, la sección no aparece.
3. Nunca entran: forks, repos archivados, el repo `Kagenoch` del perfil y lo que pongas en `exclude`.

Todo lo que muestra la tarjeta de un repo sale de GitHub; no tienes que tocar código:

| En tu repo (*About*, engrane ⚙) | Aparece en la tarjeta como |
|---|---|
| *Description* | El texto (máx. 3 líneas; si es más largo se corta con "…") |
| *Topics* (`nlp`, `fastapi`, `computer-vision`…) | Los chips y el ícono |
| Lenguaje principal | La etiqueta de arriba a la derecha |
| Estrellas y fecha del último push | La barra de abajo |

Para pulir la tarjeta de un repo concreto, usa `opera.overrides` (cualquier campo es opcional):

```json
"overrides": {
  "plant-disease-knn": {"title": "PLANT DISEASE CLASSIFIER", "icon": "leaf"}
}
```

Campos: `title`, `subtitle`, `domain`, `desc`, `tech`, `icon`. Íconos disponibles: `neural`, `news`, `chat`,
`eye`, `leaf`, `chart`, `pin`, `cart`, `server`, `window`, `cube`, `lock`, `doc`.

Una tarjeta **fija** también puede apuntar a un repo público con `"repo": "nombre"`: así lleva enlace y estrellas.
Cuando publiques tus proyectos académicos, bórralos de `opera.fallback`: ya aparecerán solos como repos.

> Lo que está entre `<!-- forge:opera:start -->` y `<!-- forge:opera:end -->` (y lo mismo con `archive`)
> lo reescribe la forja en cada corrida: no edites ahí. Todo lo demás del README es tuyo.

### Sello rojo (影)

`"seal": ""` lo quita. La fuente del sello solo contiene 影; para otro carácter hay que volver a recortar
Noto Serif JP (pídemelo y te paso el comando exacto).

---

## 4. Ajustes del perfil (fuera del README)

- **Nombre visible:** tu nombre real (`Octavio Ortega`). El *callsign* ya vive en el README; a un reclutador
  le conviene ver tu nombre junto a la foto.
- **Bio (160 caracteres):** `AI Engineer · ML, LLM apps & full-stack (FastAPI · React) · Tlaxcala, MX`
- **Foto:** `extras/avatar.png` (sigilo) refuerza la identidad. En LinkedIn usa foto real.
- **Estado:** cambia "Focusing 💸" por algo sobrio o déjalo vacío.
- **Repos fijados (Pinned):** los que fijes tienen prioridad en OPERA. Dales descripción, *topics* y un
  README a cada uno: lo que más pesa para un reclutador es ver problema → enfoque → resultado.
- **Contribuciones privadas:** *Settings → Public profile → Contributions & activity → Include private
  contributions*. Así tu trabajo en repos privados cuenta en la gráfica y en la rosa.

---

## 5. La identidad (manual breve)

**Concepto.** Lectura propuesta de *Kagenoch*: 影 (kage, sombra) + Enoch, el patriarca que "caminó con Dios"
y la tradición recuerda como escriba (si tu nombre tiene otro origen, el lema y el sello se ajustan en `identity.json`). El sigilo es una **espada que también es plumín** (soldado y escriba), con brazos de
**pistas de circuito** que forman la K y un **núcleo** de latón. Lema: **EX UMBRA IN LUCEM** — de la sombra a la luz.

**Cómo están tus referencias (sin usar sus nombres ni logotipos).**
Usar personajes, logos o frases de DC, Marvel, Games Workshop o Microsoft en un perfil profesional se ve
"fan-made" y puede generar reclamos de propiedad intelectual. Por eso cada referencia está traducida a su
arquetipo:

| Referencia | Arquetipo | Dónde aparece |
|---|---|---|
| Batman | El detective en la sombra | Paleta oscura, expediente tipo *dossier*, tarjetas CLASSIFIED, principio I · UMBRA |
| Dr. Doom | La voluntad soberana, el hierro | Principio III · IMPERIUM, tono imperial en latín |
| Joker | El caos | Principio IV · CHAOS (*chaos engineering*), *glitch* del lema en el footer |
| Iron Man | El ingeniero que forja su armadura | Principio II · ARMATURA, stack como vista explotada por capas |
| Religión | Lo sagrado, la escritura | Latín, numerales romanos, halo, rosa de catedral (ACTA), plumín de Enoc, VI · LITURGIA |
| Warhammer | Lo tecno-gótico, la máquina sagrada | CODEX, ARMAMENTARIUM, paleta *grimdark* |
| Ultron | La IA que se rebela | La advertencia de V · MINISTERIUM: IA que sirve, nunca que gobierna |
| Jarvis | La IA leal que asiste | Terminal que escribe sola, telemetría, barrido de radar |
| Jefe Maestro | El soldado de la misión | VII · MISSIO, vocabulario *operator / callsign* |

**Paleta (neutra, tecnológica).**

| Rol | Hex |
|---|---|
| Fondo grafito | `#0A0D11` |
| Paneles | `#0E1217` / `#141A21` |
| Líneas | `#2A323C` |
| Texto hueso | `#E9E3D6` |
| Texto ceniza | `#A0A8B2` |
| Etiquetas | `#7A8490` |
| Acento latón | `#C9A86A` (oro `#E4C78F`) |
| Único rojo (sello) | `#A33A2E` |

**Tipografía.** *Cinzel* (capitales de inscripción romana) para nombres y títulos; *JetBrains Mono* para datos.
Lo sagrado y la máquina, en dos fuentes.

**Voz.** Secciones en latín con subtítulo en inglés; frases cortas y sobrias; nada de exageraciones.

---

## 6. Plantillas y alternativas

- **GitSkins** (lo que me mandaste): bonito y rápido, pero depende de su servidor y su paleta es azul.
  Si aun así quieres su *space shooter* debajo de ACTA, su formato de inserción es:
  ```html
  <img src="https://www.gitskins.com/api/section/skin-activity?username=Kagenoch&skin=blueprint-cad&mode=dark" width="100%" alt="Contribution space shooter">
  ```
  (Para otro *skin*, usa su builder → *Use this template* → pestaña *Code*.)
- **Otras herramientas conocidas:** `github-readme-stats` (tarjetas de stats; mejor si la despliegas tú),
  `Platane/snk` (la serpiente de contribuciones), `lowlighter/metrics` (métricas muy completas),
  `readme-typing-svg` (texto que se escribe). Tu README ya cubre esas funciones con piezas propias.

---

## 7. Solución de problemas

| Síntoma | Qué hacer |
|---|---|
| La rosa sigue en *AWAITING FIRST SYNC* | Revisa *Actions → forge*; ábrelo y lee el error |
| Un repo nuevo no aparece | Espera la corrida diaria o lánzala a mano; revisa que sea público, no sea fork ni esté archivado ni en `exclude` |
| Edité el README y se borró un cambio | Lo pusiste entre marcadores `forge:…`; esa zona la escribe la forja |
| Error 403 al hacer push en el workflow | Paso 3 de la sección 2 (permisos de lectura y escritura) |
| Cambié algo y no se ve | GitHub guarda en caché las imágenes unos minutos; recarga con Ctrl+F5 |
| El workflow dejó de correr | En repos públicos, GitHub pausa los programados tras 60 días sin actividad: *Actions → forge → Enable workflow* |
| `warning: font … has no glyph for …` | Usaste un carácter que la fuente no tiene (p. ej. un emoji): quítalo |
| En el celular el texto de las imágenes se ve pequeño | Normal en README gráficos; por eso la bio y la ficha van en texto real |
