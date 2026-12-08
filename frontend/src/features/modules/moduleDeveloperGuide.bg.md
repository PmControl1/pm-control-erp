# Изградете собствен модул {#build-your-own-module}

PM Project Management е изграден изцяло от модули. Всяка функция, която виждате (КСС, BIM Hub, График, Обща среда за данни, регионалните пакети, AI инструментите), е самостоятелен модул, който платформата сама открива, зарежда и включва. Това ръководство ви превежда за около десет минути през добавянето на ваш собствен.

Платформата се разширява по два начина. **Партньорският пакет** е набор от настройки без код (брандиране, език, валута, кои модули да се виждат), който всеки може да създаде и сподели. **Модулът** е истински код: нови екрани, крайни точки на API, таблици, правила за валидиране. Започнете от частта, която ви трябва.

---

## Партньорски пакети {#partner-packs}

Партньорският пакет е малък набор от настройки без код за държава, регион или фирма. Той носи само настройки: брандиране (лого и цветове), език и валута по подразбиране, кои модули да се показват или скриват, сценарий за въвеждане по желание и препратки към региони на ценовите бази и пакети с правила за валидиране, които вече съществуват в ядрото. Всеки може да създаде такъв пакет, да го сподели и администраторът да го активира с едно щракване от раздела „Пакети“.

> Пакетът включва онова, което вече съществува. Може да зададе валута по подразбиране, основен и допълнителни езици, кои модули се виждат, съвместно брандиране, сценарий за въвеждане и кои вградени CWICR региони и пакети с правила за валидиране да се включат.

> Пакетът не съдържа код и данни. Той е само декларативен и никога не се изпълнява. Не може да добавя нови класове правила за валидиране или собствени каталожни данни; само препраща към пакети с правила и ценови региони, които ядрото вече предлага. Ако ви трябват нови екрани, крайни точки, таблици или правила, създайте модул.

### 1. Създайте заготовка на пакета {#1-scaffold-the-pack}

Командата създава готова за редактиране папка с валиден манифест, примерно лого, сценарий за въвеждане и README. Попълнете примерните стойности и сте готови, без да пишете код.

```bash
python -m app.cli pack new acme-co
# -> creates acme-co/ with:
#      manifest.json    the pack definition (only required file)
#      logo.svg         your logo, shown in-app
#      onboarding.yaml  optional first-login onboarding script
#      README.md
```

Предпочитате да го напишете на ръка? Създайте папка с `manifest.json`. Минималната му форма е по-долу.

### 2. Редактирайте manifest.json {#2-edit-manifest-json}

`manifest.json` е сериализиран PartnerPackManifest. `slug`, `partner_name` и `pack_version` определят пакета; останалите полета са настройките, които той прилага. Празен `default_modules` означава, че всички модули остават видими.

```json
{
  "slug": "acme-co",
  "partner_name": "ACME Construction",
  "partner_url": "https://acme.example",
  "pack_version": "0.1.0",
  "description": "Preset for ACME teams in the UK.",
  "default_locale": "en",
  "additional_locales": {},
  "cwicr_regions": [],
  "default_currency": "GBP",
  "default_tax_template": null,
  "validation_rule_packs": [],
  "default_modules": [],
  "hidden_modules": [],
  "branding": {
    "primary_color": "#0F2C5F",
    "accent_color": null,
    "logo_path": "logo.svg",
    "favicon_path": null,
    "powered_by_text": null
  },
  "onboarding_script_path": "onboarding.yaml",
  "metadata": {
    "country": "GB",
    "country_name_en": "United Kingdom",
    "support_email": "hello@acme.example"
  }
}
```

### 3. Инсталирайте го (два начина) {#3-install-it-two-ways}

Поставете папката (или неин `.zip`) в папката с данни на инсталацията, в `packs/`, по подразбиране `~/.openestimate/packs/` до базата данни. След това отворете раздела „Пакети“ и натиснете „Сканиране на пакетите“. Не е нужен рестарт.

```bash
# Drop-in: place the pack beside the database, then Rescan in the app
~/.openestimate/packs/acme-co/manifest.json
```

Или архивирайте папката и качете `.zip` директно в раздела „Пакети“ с вградения инсталатор (само за администратори). Той се разархивира в същата папка `packs/` и се появява веднага.

### 4. Активирайте го {#4-activate-it}

Отворете „Модули“, после „Пакети“, намерете пакета си и натиснете „Активирайте пакет“. Той прилага валутата, езика, стандартите за валидиране, видимостта на модулите и брандирането и може да инсталира демонстрационен проект. Активирането е обратимо: „Деактивирайте“ връща предишното състояние по всяко време.

> Пакетите, поставени в папката с данни, и пакетите в папката `packs/` на хранилището се откриват при сканиране без рестарт. Само съвсем нов пакет, разпространен като pip пакет (регистриран чрез entry point), може все още да изисква рестарт на бекенда, преди да се появи.

### По избор: разпространение като pip пакет {#optional-ship-as-a-pip-package}

За да разпространите пакет като Python пакет, копирайте групата entry points от `packs/bulgaria-bg/pyproject.toml`. Задайте името на записа да е slug на пакета, а стойността му да сочи манифеста, например `acme_co:MANIFEST`. Пакет, инсталиран с pip, може да изисква рестарт на бекенда.

### Споделяне на пакета {#sharing-your-pack}

Споделете папката, архива или Python пакета с администратора, който ще го инсталира. Манифестът може да съдържа вашия уебсайт и адрес за поддръжка. Пакетът носи само настройки, без код. Ако ви трябват нови екрани, крайни точки или таблици, създайте модул (по-долу) и го посочете от пакета чрез `default_modules`.

---

## Предварителни изисквания {#prerequisites}

Подгответе тези неща, преди да започнете. Ако можете да стартирате приложението локално, вече имате всичко необходимо.

- **Python 3.12+**: среда за бекенда
- **Node.js 22+**: компилиране на фронтенда (CI компилира с 24)
- **Git**: клониране и къмити
- **PostgreSQL 16 или SQLite**: в режим на разработка SQLite се създава автоматично
- **Редактор**: VS Code, Cursor или друг с поддръжка на Python и TypeScript
- **Клонинг на хранилището**, в който да разработвате модула

```bash
# Start at the root of your project checkout.
# Backend
cd backend && pip install -e ".[dev]"
uvicorn app.main:create_app --factory --reload --port 8000
# Frontend (new terminal)
cd frontend && npm install && npm run dev
```

Отворете http://localhost:5173 и влезте. Уверете се, че страницата „Модули“ се зарежда, преди да започнете.

---

## Hello World: първият ви модул за 3 минути {#hello-world-your-first-module-in-3-minutes}

Минимален бекенд модул от край до край, който връща поздрав. Копирайте блоковете по-долу, рестартирайте бекенда и извикайте маршрута с curl. Това е целият цикъл.

```bash
# 1. Create the folder
mkdir -p backend/app/modules/hello_world

# 2. Mark it as a package (empty file)
touch backend/app/modules/hello_world/__init__.py
```

```python
# 3. backend/app/modules/hello_world/manifest.py
from app.core.module_loader import ModuleManifest

manifest = ModuleManifest(
    name="oe_hello_world",
    version="0.1.0",
    display_name="Hello World",
    description="My first module",
    author="Me",
    category="community",
    depends=[],
    auto_install=True,
    enabled=True,
)
```

```python
# 4. backend/app/modules/hello_world/router.py
from fastapi import APIRouter

router = APIRouter(prefix="/hello_world", tags=["hello_world"])

@router.get("/")
async def greet(name: str = "World"):
    return {"message": f"Hello, {name}!"}
```

```bash
# 5. Restart backend (Ctrl+C, re-run uvicorn) and test
curl "http://localhost:8000/api/v1/hello_world/?name=Artem"
# -> {"message":"Hello, Artem!"}
```

> Това е всичко: без промени в `main.py`, без импорт в регистър, без миграция. Зареждащият механизъм открива папката, прочита манифеста и включва маршрутите. Модулът се появява и в „Модули и пазар“ автоматично.

---

## Какво е модул? {#what-is-a-module}

Всяка функция е самостоятелен модул. Модулът може да добавя REST маршрути, таблици в базата данни, страници в интерфейса, правила за валидиране, преводи или комбинация от тях. Можете да включите, изключите, инсталирате или замените всеки модул, без да променяте ядрото.

- **Само бекенд**: например нов API конектор или приемник на webhook.
- **Само фронтенд**: например регионален интерфейс за обмен на КСС или специализиран отчет.
- **Пълен стек**: повечето реални функции, с маршрути, интерфейс и миграция на базата данни.

---

## Бекенд модул за 5 минути {#backend-module-in-5-minutes}

Всичко започва от шаблона в хранилището. Зареждащият механизъм открива автоматично всичко, поставено в `backend/app/modules/`, без ръчно свързване на маршрути или миграции.

1. **Създайте заготовка от шаблона.** Целта в Makefile е тази от примерите в CI; обикновено копиране работи и на машини без `make`.

```bash
# Option A - Makefile target (uses the scaffolder script)
make module-new NAME=oe_my_module

# Option B - plain copy of the template
cp -r modules/oe-module-template backend/app/modules/my_module
```

2. **Редактирайте манифеста.** Отворете `backend/app/modules/my_module/manifest.py` и задайте `name`, `version`, `display_name` и зависимостите от други модули.

```python
from app.core.module_loader import ModuleManifest

manifest = ModuleManifest(
    name="oe_my_module",            # unique, snake_case, oe_ prefix
    version="0.1.0",
    display_name="My Module",
    description="One-line description",
    author="Your Name",
    category="community",            # core | integration | regional | community
    depends=["oe_projects"],         # hard deps - load fails without them
    optional_depends=["oe_boq"],     # soft deps - present-if-installed
    display_name_i18n={              # localized display names (optional)
        "de": "Mein Modul",
        "ru": "Мой модуль",
    },
    auto_install=False,              # True = enabled on first boot
    enabled=True,
)
```

3. **Добавете маршрути.** Маршрутите са в `router.py`. Зареждащият механизъм ги включва автоматично под `/api/v1/my_module/*`; не пипате `main.py`.

```python
from fastapi import APIRouter

router = APIRouter(prefix="/my_module", tags=["my_module"])

@router.get("/")
async def list_items():
    return {"items": []}
```

4. **Добавете модели и схеми (по желание).** Поставете SQLAlchemy моделите в `models.py`, а Pydantic схемите за заявки и отговори в `schemas.py`. Ако добавяте таблици, генерирайте Alembic миграция (вижте по-долу).

5. **Декларирайте правила за валидиране.** Модулите, които приемат данни, трябва да носят правила за валидиране. Наследете `ValidationRule` в `backend/app/core/validation/rules/` и механизмът ще го регистрира.

6. **Рестартирайте и включете.** Рестартирайте бекенда. Зареждащият механизъм открива папката и модулът се появява в „Модули и пазар“, „Системни модули“. Включете го.

> Примерни реализации: `backend/app/modules/boq/` и `backend/app/modules/projects/`.

---

## Файлова структура: кое къде стои {#file-structure-what-goes-where}

Бекенд и фронтенд модулите следват строга конвенция. Спазвате ли я, зареждащият механизъм и регистърът свързват всичко; отклоните ли се, нещата се чупят на неочаквани места. Всички файлове освен манифеста са по желание; започнете с най-малкия набор и добавяйте файлове, когато модулът расте.

```text
backend/app/modules/my_module/
├── __init__.py          # empty, marks as package
├── manifest.py          # required: metadata + deps
├── models.py            # SQLAlchemy models (auto-registered)
├── schemas.py           # Pydantic request/response
├── router.py            # FastAPI routes (auto-mounted)
├── service.py           # business logic (stateless)
├── repository.py        # data access layer
├── permissions.py       # permission declarations
├── events.py            # event handlers (optional)
├── hooks.py             # hook handlers (optional)
├── validators.py        # validation rules (optional)
├── migrations/          # Alembic migrations (module-scoped)
│   └── versions/
└── tests/               # pytest
```

```text
frontend/src/modules/my-feature/
├── manifest.ts          # required: id, routes, navItems
├── MyFeatureModule.tsx  # main React component
├── components/          # sub-components (optional)
├── api.ts               # API client fns (uses shared/lib/api)
├── hooks/               # custom hooks (optional)
├── types.ts             # TS types (optional)
└── __tests__/           # vitest
```

---

## Миграции на базата данни {#database-migrations}

Ако модулът добавя или променя таблици, трябва да носи миграция. Проектът използва Alembic; автоматичното генериране помага, но винаги преглеждайте резултата.

1. **Дефинирайте модела.**

```python
# backend/app/modules/my_module/models.py
from sqlalchemy import Column, String, Integer, DateTime
from sqlalchemy.sql import func
from app.database import Base

class MyItem(Base):
    __tablename__ = "oe_my_module_item"   # prefix with the module name

    id = Column(Integer, primary_key=True)
    name = Column(String(200), nullable=False)
    created_at = Column(DateTime, server_default=func.now())
```

2. **Регистрирайте модела при стартиране.** Отворете `backend/app/main.py`, намерете блока `_import_models_for_migrations` и добавете един ред:

```python
from app.modules.my_module import models as _my_module_models  # noqa: F401
```

3. **Генерирайте миграцията.**

```bash
cd backend
alembic revision --autogenerate -m "my_module: initial schema"
# Review alembic/versions/<hash>_my_module_initial_schema.py
alembic upgrade head
```

4. **Публикувайте я.** Къмитнете файла на миграцията в `backend/alembic/versions/`. При обновяване съществуващите инсталации изпълняват `alembic upgrade head` и получават новите таблици автоматично.

> Винаги започвайте имената на таблиците със slug на модула (`oe_my_module_*`), за да избегнете конфликти. Никога не премахвайте колони в една миграция: добавете новата колона, попълнете я, а старата премахнете в по-късна версия.

---

## Фронтенд модул за 5 минути {#frontend-module-in-5-minutes}

Фронтенд модулите са в `frontend/src/modules/`. Всеки експортира манифест, който декларира маршрути, елементи в навигацията и преводи. Регистърът ги включва в страничната лента и маршрутизатора автоматично.

1. **Създайте папката:** `mkdir frontend/src/modules/my-feature`.

2. **Създайте manifest.ts.**

```ts
import { lazy } from 'react';
import { Sparkles } from 'lucide-react';
import type { ModuleManifest } from '../_types';

const MyFeatureModule = lazy(() => import('./MyFeatureModule'));

export const manifest: ModuleManifest = {
  id: 'my-feature',
  name: 'My Feature',
  description: 'What this module does in one line',
  version: '1.0.0',
  icon: Sparkles,
  category: 'tools',
  defaultEnabled: false,
  depends: ['boq'],
  routes: [
    { path: '/my-feature', title: 'My Feature', component: MyFeatureModule },
  ],
  navItems: [
    { labelKey: 'nav.my_feature', to: '/my-feature', icon: Sparkles, group: 'tools', advancedOnly: true },
  ],
};
```

3. **Изградете React страницата.** Създайте `MyFeatureModule.tsx`, обикновен React компонент. Използвайте `useTranslation()` за всеки видим за потребителя текст.

4. **Регистрирайте го.** Отворете `frontend/src/modules/_registry.ts` и добавете импорта си в масива `MODULE_REGISTRY`.

```ts
import { manifest as myFeature } from './my-feature/manifest';
export const MODULE_REGISTRY = [/* ... */ myFeature];
```

5. **Добавете преводи.** Добавете английския текст за всеки нов i18n ключ във `frontend/src/app/locales/en` и задайте вграден `defaultValue`. Никога не оставяйте суров английски текст в TSX.

---

## Събития и куки: как модулите си комуникират {#events-and-hooks-how-modules-talk-to-each-other}

Никога не импортирайте директно от друг модул. Публикувайте събития и се абонирайте за тях. Така модулите остават независими и инсталирането или изключването им е безопасно.

```python
# Publish an event
from app.core.events import event_bus

await event_bus.publish(
    "my_module.item.created",
    {"item_id": item.id, "name": item.name},
)
```

```python
# Subscribe in events.py
from app.core.events import event_bus

async def on_boq_change(event):
    # event.payload is the dict from publish()
    ...

event_bus.subscribe("boq.position.updated", on_boq_change)
```

Чести събития, за които можете да се абонирате:

- `projects.project.created`: след създаване на проект
- `boq.position.created` / `.updated` / `.deleted`
- `users.user.created` / `.role_changed`
- `documents.document.uploaded`
- `bim.model.ingested`: след успешно преобразуване на CAD/BIM

---

## Права и RBAC {#permissions-and-rbac}

Декларирайте правата, които модулът използва. Защитавайте всяка крайна точка, която променя данни, с `RequirePermission`; никога не разчитайте само на това, че потребителят е влязъл.

```python
# backend/app/modules/my_module/permissions.py
from app.core.permissions import Role, permission_registry

def register_my_module_permissions() -> None:
    permission_registry.register_module_permissions(
        "my_module",
        {
            "my_module.read":   Role.VIEWER,   # anyone signed in
            "my_module.create": Role.EDITOR,
            "my_module.update": Role.EDITOR,
            "my_module.delete": Role.MANAGER,
        },
    )

register_my_module_permissions()
```

```python
from fastapi import Depends
from app.dependencies import RequirePermission

@router.post("/items", dependencies=[Depends(RequirePermission("my_module.create"))])
async def create_item(data: CreateItemSchema):
    return await service.create(data)
```

> Ролите са подредени admin > manager > editor > viewer. Дадете ли право на `Role.EDITOR`, всеки редактор, мениджър и администратор го получава автоматично; администраторът винаги минава, затова никога не го изброявате изрично. Нерегистрираните права по подразбиране са само за администратори, което е безопасно, но обикновено не е желаното.

---

## Тестване на модула {#testing-your-module}

Тестовете пазят всеки PR. Проектът използва pytest за бекенда, vitest за фронтенда и Playwright за тестове от край до край. Локално се пускат със същите команди като в CI.

```bash
# Backend - pytest
pytest backend/app/modules/my_module
pytest backend/tests/integration

# Frontend - vitest
cd frontend
npm run test
npm run typecheck

# End-to-end - Playwright
cd frontend
npx playwright test
```

Бекенд тестовете използват httpx + ASGITransport, без истински HTTP. Фронтенд тестовете вървят в jsdom. Общите интеграционни помощни средства са в `backend/tests/integration/_auth_helpers.py`.

---

## Инсталиране на модул от трета страна {#installing-a-third-party-module}

```bash
# Zip install (recommended)
python -m app.cli module install path/to/my-module-1.0.0.zip

# Manual copy (development)
cp -r downloaded-module backend/app/modules/
# restart backend
```

След това го включете в „Модули и пазар“, „Системни модули“.

---

## Основни правила (проверяват се при преглед на PR) {#core-rules-enforced-in-pr-review}

1. **i18n навсякъде.** Всеки видим за потребителя текст минава през `t()`. Английските текстове са във `frontend/src/app/locales/en`.
2. **Без IfcOpenShell и без собствено четене на IFC.** CAD/BIM винаги се преобразува през настроения cad2data конвертор в каноничния JSON формат.
3. **Валидирането е задължително.** Всеки модул, който приема данни, трябва да декларира правила за валидиране.
4. **AI предлага, човек потвърждава.** AI предложенията трябва да показват степен на увереност и да изискват потвърждение от потребителя, преди да променят данни.

---

## Бърза справка {#quick-reference}

| Трябва ми...                         | Вижте...                                                       |
| ------------------------------------ | ------------------------------------------------------------- |
| Заготовка на бекенд модул            | `modules/oe-module-template/`                                  |
| Реален пример за бекенд              | `backend/app/modules/boq/`                                     |
| Реален пример за фронтенд            | `frontend/src/modules/pdf-takeoff/`                            |
| Добавяне на правила за валидиране    | `backend/app/core/validation/rules/`                          |
| Абониране за събития                 | `backend/app/core/events.py`                                  |
| Добавяне на преводи                  | `frontend/src/app/locales/en`                                 |
| Деклариране на право                 | `backend/app/modules/my_module/permissions.py`               |
| Защита на крайна точка               | `Depends(RequirePermission("my_module.create"))`             |
| Регистриране на модел за миграции    | `backend/app/main.py` -> `_import_models_for_migrations`      |
| Генериране на миграция               | `alembic revision --autogenerate -m "msg"`                   |
| Публикуване на събитие               | `event_bus.publish("my_module.item.created", payload)`        |
| Абониране за събитие                 | `event_bus.subscribe("boq.position.updated", handler)`        |
| Пускане на бекенд тестовете          | `pytest backend/app/modules/my_module`                        |
| Проверка на типовете във фронтенда   | `cd frontend && npm run typecheck`                            |
| Пакетиране на модул за споделяне     | `zip -r my-module-0.1.0.zip my_module/`                       |

---

## За AI агенти {#for-ai-agents}

Ако сте AI агент, който създава модул от името на потребител, спазвайте същите правила като хората, плюс:

- Копирайте шаблона; не измисляйте схемата на манифеста. Тя се променя по-бързо от всеки документ.
- Преди да обявите модула за готов, пуснете `npm run typecheck`, `ruff check` и `pytest`. Зелената компилация е договорът.
- Никога не редактирайте договорните файлове (`_types.ts` или формата на `_registry.ts`); само добавяйте към масива на регистъра.
- Всеки нов видим за потребителя текст получава ключ за превод, английски текст във `frontend/src/app/locales/en` и вграден резервен `defaultValue`.

---

## Отстраняване на проблеми {#troubleshooting}

**Модулът не се появява в „Модули и пазар“.** Бекендът трябва да е рестартиран, след като сте поставили папката. Потърсете в журнала при стартиране `[modules] loaded oe_your_module`. Липсва ли? Проверете, че `__init__.py` съществува и че `manifest.py` дефинира обект `manifest` на ниво модул.

**404 за вашите маршрути.** Зареждащият механизъм добавя префикс `/api/v1/<module_name>/`. Така път като `@router.get("/")` в `router.py` става `/api/v1/my_module/`. Запазете наклонената черта в края в API клиента на фронтенда; `redirect_slashes` е изключено в бекенда.

**Автоматично генерираната Alembic миграция е празна.** Alembic вижда само моделите, импортирани при стартиране. Добавете `from app.modules.my_module import models as _m  # noqa: F401` в `_import_models_for_migrations` в `backend/app/main.py`.

**Фронтендът показва суров i18n ключ като `modules.my_feature.title`.** Забравили сте английския текст. Добавете го във `frontend/src/app/locales/en` с вграден `defaultValue`. Приложението стартира с `locales/en` и зарежда останалите езици при нужда.

**403 Missing permission: my_module.create.** Декларирали сте ново право, но никоя роля не го има. Редактирайте `backend/app/modules/users/seed_roles.py` и пуснете отново началното зареждане. Администраторът винаги минава; всяка друга роля има нужда от изрично право.

**TypeScript грешка в manifest.ts за маршрутите.** Договорът е в `frontend/src/modules/_types.ts`; импортирайте `ModuleManifest` оттам. Никога не променяйте `_types.ts` или формата на `_registry.ts`; само добавете импорта си към масива `MODULE_REGISTRY`.

**Елементът не се появява в страничната лента.** Проверете, че `defaultEnabled` е true в `manifest.ts` (потребителите пак могат да го изключат по-късно) и че `group` на елемента съвпада със съществуваща група в страничната лента. `advancedOnly: true` скрива елемента, докато потребителят не включи разширения режим в „Настройки“.

---

## Споделяне на модула с други {#sharing-your-module-with-others}

Щом модулът работи локално, пакетирайте го като zip, за да могат други да го инсталират с една команда.

```bash
# 1. Build a zip of the module folder
cd backend/app/modules
zip -r ~/my-module-0.1.0.zip my_module

# 2. Share the zip; recipients install with:
python -m app.cli module install ~/my-module-0.1.0.zip

# 3. Distribute the zip yourself (your own site or package index).
#    There is no central module repository to submit to.
```

Винаги увеличавайте `manifest.version` при всяко издание; инсталаторът го използва, за да реши кога да обнови съществуваща инсталация.

---

## Допълнителна информация {#further-reading}

В хранилището на проекта има `MODULES.md` за API на модулите и `CONTRIBUTING.md` за стила, къмитите и процеса на преглед.
