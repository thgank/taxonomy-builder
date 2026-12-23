# Taxonomy Builder

Автоматическое / полуавтоматическое построение таксономии предметной области по коллекции документов.

## Архитектура

```
┌─────────────────┐     ┌──────────┐     ┌─────────────────┐
│   API Service   │────▶│ RabbitMQ │────▶│ Worker Service  │
│  (Spring Boot)  │     └──────────┘     │    (Python)     │
│   port: 8080    │                      │  port: 8081     │
└────────┬────────┘                      └────────┬────────┘
         │                                        │
         └──────────┐    ┌────────────────────────┘
                    ▼    ▼
               ┌──────────────┐
               │  PostgreSQL  │
               │  port: 5432  │
               └──────────────┘
```

### Компоненты

| Сервис | Технологии | Описание |
|--------|-----------|----------|
| **api-service** | Java 21, Spring Boot 3.4, JPA, Flyway | REST API, управление коллекциями, документами, задачами, таксономиями |
| **worker-service** | Python 3.11, pika, spaCy, sentence-transformers | Парсинг документов, NLP, извлечение терминов, построение таксономии |
| **PostgreSQL 16** | | Хранение данных |
| **RabbitMQ 3.13** | | Асинхронная очередь задач |

### Пайплайн обработки

```
Upload docs → IMPORT → NLP → TERMS → BUILD → READY
              (parse)  (lang) (noun    (relations in the texts +
                        detect) phrases) word senses → one tree)
```

## Быстрый старт

### Предварительные требования

- Docker и Docker Compose
- (опционально) Java 21 + Maven для локальной разработки API
- (опционально) Python 3.11+ для локальной разработки воркера

### Запуск

```bash
# 1. Клонировать и перейти в директорию
cd taxonomy

# 2. Скопировать конфигурацию
cp .env.example .env

# 3. Запустить все сервисы
docker compose up --build -d

# 4. Проверить статус
docker compose ps
docker compose logs -f
```

### Локальная разработка без постоянного `--build`

Если не хочешь постоянно пересобирать образы, запускай в Docker только инфраструктуру
(`PostgreSQL + RabbitMQ`), а `api-service` и `worker-service` поднимай локально.

```bash
# 1. Поднять только инфраструктуру
docker compose -f docker-compose.dev.yml up -d

# 2. API локально (из api-service)
./mvnw spring-boot:run

# 3. Worker локально (из worker-service, в активном venv)
pip install -r requirements.txt
python -m spacy download en_core_web_sm
python -m spacy download ru_core_news_sm
python -m app.main
```

Модели spaCy нужны для английского и русского: без них термины режутся только по стоп-словам, результат заметно
хуже, а в событиях задачи появляется предупреждение `No spaCy model for ...`. В Docker-образе модели уже есть.

Остановить инфраструктуру:
```bash
docker compose -f docker-compose.dev.yml down
```

### Performance dashboard for k6 trends

Для исторических `k6`-метрик и трендового дашборда в стиле Grafana подними perf-стек
отдельно от основного приложения:

```bash
docker compose -f docker-compose.perf.yml up -d
```

Сервисы будут доступны:

| Сервис | URL |
|--------|-----|
| InfluxDB | http://localhost:8086 |
| Grafana | http://localhost:3000 (`admin` / `admin`) |

Дальше запусти нагрузочные сценарии в InfluxDB:

```bash
./scripts/run_k6_perf.sh
```

Скрипт:

- сначала прогоняет smoke-проверки `core-api-smoke` и `auth-negative-smoke`
- затем гоняет `collections-browse-load`, `job-status-load`, `job-create-burst`, `mixed-workflow-load`
- автоматически вытаскивает `JOB_ID` и `TAXONOMY_ID` из Docker-контейнера PostgreSQL, если ты не передал их вручную
- пишет summary-файлы в `qa/k6-results/<run_label>/`
- отправляет таймсерии в InfluxDB с тегами `env`, `script`, `run_id`, `p95_target`, `failure_target`

Полезные overrides:

```bash
BASE_URL=http://localhost:8080 \
K6_BASE_URL=http://host.docker.internal:8080 \
INFLUXDB_URL=http://localhost:8086 \
K6_INFLUXDB_URL=http://host.docker.internal:8086 \
PERF_ENV=staging \
POSTGRES_CONTAINER=taxonomy-postgres-dev \
./scripts/run_k6_perf.sh
```

Остановить perf-стек:

```bash
docker compose -f docker-compose.perf.yml down
```

Примечание по RabbitMQ:
топология (exchange/queues/bindings) теперь задается через
`infra/rabbitmq/definitions.json` и поднимается автоматически при старте RabbitMQ.
После изменения definitions перезапусти инфраструктуру:
```bash
docker compose -f docker-compose.dev.yml down
docker compose -f docker-compose.dev.yml up -d
```

Сервисы будут доступны:

| Сервис | URL |
|--------|-----|
| API | http://localhost:8080 |
| Swagger UI | http://localhost:8080/swagger-ui.html |
| RabbitMQ UI | http://localhost:15672 (taxonomy/rabbit_secret) |
| Worker Health | http://localhost:8081/health |

## API — Примеры запросов

> Все запросы требуют заголовок `X-API-Key: dev-api-key-change-me`

### 1. Создать коллекцию

```bash
curl -X POST http://localhost:8080/api/collections \
  -H "X-API-Key: dev-api-key-change-me" \
  -H "Content-Type: application/json" \
  -d '{
    "name": "Финансы",
    "description": "Документы по финансовой тематике"
  }'
```

Ответ:
```json
{
  "id": "a1b2c3d4-...",
  "name": "Финансы",
  "description": "Документы по финансовой тематике",
  "createdAt": "2026-02-19T10:00:00Z",
  "documentCount": 0
}
```

### 2. Загрузить документы

```bash
curl -X POST "http://localhost:8080/api/collections/{COLLECTION_ID}/documents:upload" \
  -H "X-API-Key: dev-api-key-change-me" \
  -F "files=@report1.pdf" \
  -F "files=@report2.docx" \
  -F "files=@article.txt"
```

### 3. Запустить полный пайплайн

```bash
curl -X POST "http://localhost:8080/api/collections/{COLLECTION_ID}/jobs" \
  -H "X-API-Key: dev-api-key-change-me" \
  -H "Content-Type: application/json" \
  -d '{
    "type": "FULL_PIPELINE",
    "params": {
      "method_term_extraction": "both",
      "method_taxonomy": "hybrid",
      "max_terms": 200,
      "min_freq": 2,
      "chunk_size": 1000
    }
  }'
```

### 4. Проверить статус задачи

```bash
curl "http://localhost:8080/api/jobs/{JOB_ID}" \
  -H "X-API-Key: dev-api-key-change-me"
```

Ответ:
```json
{
  "id": "...",
  "collectionId": "...",
  "taxonomyVersionId": "...",
  "type": "FULL_PIPELINE",
  "status": "RUNNING",
  "progress": 45,
  "createdAt": "...",
  "startedAt": "..."
}
```

### 5. Посмотреть события задачи

```bash
curl "http://localhost:8080/api/jobs/{JOB_ID}/events" \
  -H "X-API-Key: dev-api-key-change-me"
```

### 6. Получить дерево таксономии

```bash
curl "http://localhost:8080/api/taxonomies/{TAX_VERSION_ID}/tree" \
  -H "X-API-Key: dev-api-key-change-me"
```

Ответ:
```json
{
  "taxonomyVersionId": "...",
  "roots": [
    {
      "conceptId": "...",
      "label": "finance",
      "score": 0.95,
      "children": [
        {
          "conceptId": "...",
          "label": "banking",
          "score": 0.87,
          "children": [...]
        }
      ]
    }
  ]
}
```

### 7. Поиск термина

```bash
curl "http://localhost:8080/api/taxonomies/{TAX_ID}/concepts/search?q=bank" \
  -H "X-API-Key: dev-api-key-change-me"
```

### 8. Карточка термина (с evidence)

```bash
curl "http://localhost:8080/api/taxonomies/{TAX_ID}/concepts/{CONCEPT_ID}" \
  -H "X-API-Key: dev-api-key-change-me"
```

Ответ:
```json
{
  "id": "...",
  "canonical": "commercial bank",
  "surfaceForms": ["commercial bank", "commercial banks"],
  "lang": "en",
  "score": 0.82,
  "parents": [
    {"id": "...", "canonical": "bank", "edgeScore": 0.91}
  ],
  "children": [
    {"id": "...", "canonical": "savings bank", "edgeScore": 0.75}
  ],
  "occurrences": [
    {
      "chunkId": "...",
      "documentId": "...",
      "snippet": "...a commercial bank provides financial services...",
      "confidence": 0.8
    }
  ]
}
```

### 9. Экспорт таксономии

```bash
# JSON
curl "http://localhost:8080/api/taxonomies/{TAX_ID}/export?format=json" \
  -H "X-API-Key: dev-api-key-change-me"

# CSV
curl "http://localhost:8080/api/taxonomies/{TAX_ID}/export?format=csv" \
  -H "X-API-Key: dev-api-key-change-me" \
  -o taxonomy.csv
```

### 10. Ручное редактирование (semi-auto)

```bash
# Добавить ребро
curl -X POST "http://localhost:8080/api/taxonomies/{TAX_ID}/edges" \
  -H "X-API-Key: dev-api-key-change-me" \
  -H "Content-Type: application/json" \
  -d '{
    "parentConceptId": "...",
    "childConceptId": "...",
    "relation": "is_a",
    "score": 1.0
  }'

# Обновить score / пометить approved
curl -X PATCH "http://localhost:8080/api/taxonomies/{TAX_ID}/edges/{EDGE_ID}" \
  -H "X-API-Key: dev-api-key-change-me" \
  -H "Content-Type: application/json" \
  -d '{"score": 0.95, "approved": true}'

# Удалить ребро
curl -X DELETE "http://localhost:8080/api/taxonomies/{TAX_ID}/edges/{EDGE_ID}" \
  -H "X-API-Key: dev-api-key-change-me"
```

## Методы построения таксономии

### Извлечение терминов

Кандидаты: именные группы (до 4 слов) по частям речи из spaCy, для казахского по стоп-словам и окончаниям.
Формы слова, написания через дефис и сокращения сводятся к одному термину: `LLMs` = `large language model`.
Оценка растёт, если термин встречается во многих документах, сосредоточен в части из них (остаточный IDF)
и связан с другими терминами: класс с примерами в тексте важнее случайного слова.

| Метод | Чем измеряется заметность термина |
|-------|----------|
| **tfidf** | Распространённость по документам |
| **textrank** | Место в графе соседних терминов (PageRank) |
| **both** (default) | Среднее двух оценок |

### Построение иерархии

Результат: одно дерево с одним корнем, у каждого термина один родитель.

1. **Связи из текста**: "X such as Y", «X, такие как Y», «Y сияқты X» и др. У каждой хранится предложение-источник.
2. **Главное слово термина**: `neural network` это вид `network`.
3. **Значение термина**. Словарь (85 тысяч значений: WordNet с русскими и казахскими названиями) говорит, что слово
   может значить и к каким классам относится. Значение выбирает модель предложений: она сравнивает фразы вокруг термина
   с определениями. Учитываются также частота значения и термины, которые встречаются рядом.
4. **Дерево**. Промежуточный класс из словаря добавляется, если тексты его называют и он объединяет несколько терминов;
   лучший набор классов находится точным расчётом. Термин, которого нет в словаре, идёт за главным словом или за связью
   из текста.
5. Термины, для которых класс не нашёлся, в дерево не попадают. Они перечислены в событиях задачи.

| Метод | Описание |
|-------|----------|
| **hybrid** (default), **embedding** | Всё описанное выше, два имени одного метода |
| **hearst** | Только связи, прямо названные в тексте: несколько небольших деревьев |

По желанию языковая модель перечитывает наименее надёжные рёбра (`LLM_EDGE_JUDGE_ENABLED`): ребёнок отклонённого ребра
поднимается на класс выше. Каждая сборка сохраняется как новая `taxonomy_version`.

Модель предложений (`EMBEDDING_MODEL_NAME`, по умолчанию `intfloat/multilingual-e5-small`) скачивается при первой сборке,
около 470 МБ. Без неё сборка не остановится, но ошибок будет больше: в событиях задачи появится предупреждение.

Как метод проверялся и где он ошибается: [docs/taxonomy-lexical-tree-20261222.md](docs/taxonomy-lexical-tree-20261222.md).

## Конфигурация

Все параметры передаются через `params` при создании задачи и сохраняются в `taxonomy_versions.parameters`:

| Параметр | Тип | Default | Описание |
|----------|-----|---------|----------|
| `method_term_extraction` | string | `both` | `tfidf` / `textrank` / `both` |
| `method_taxonomy` | string | `hybrid` | `hearst` / `embedding` / `hybrid` |
| `max_terms` | int | `500` | Максимальное число терминов |
| `min_freq` | int | `2` | Минимальная частота термина |
| `similarity_threshold` | float | `0.55` | Больше ни на что не влияет, принимается ради старых клиентов |
| `fuzz_threshold` | int | `85` | Насколько должны совпасть две формы слова, чтобы считаться одним словом. Только для текста без модели spaCy, кроме казахского |
| `chunk_size` | int | `1000` | Размер чанка в символах |
| `max_depth` | int | `6` | Максимальная глубина дерева |

## Структура проекта

```
taxonomy/
├── docker-compose.yml
├── .env.example
├── .gitignore
├── README.md
│
├── api-service/                     # Java Spring Boot API
│   ├── Dockerfile
│   ├── pom.xml
│   └── src/main/
│       ├── java/com/taxonomy/api/
│       │   ├── TaxonomyApiApplication.java
│       │   ├── config/              # Security, RabbitMQ, OpenAPI
│       │   ├── controller/          # REST controllers
│       │   ├── dto/                 # Request/Response DTOs
│       │   ├── entity/              # JPA entities + enums
│       │   ├── exception/           # Error handling
│       │   ├── messaging/           # RabbitMQ publisher
│       │   ├── repository/          # JPA repositories
│       │   └── service/             # Business logic
│       └── resources/
│           ├── application.yml
│           └── db/migration/        # Flyway SQL migrations
│
└── worker-service/                  # Python workers
    ├── Dockerfile
    ├── requirements.txt
    ├── app/
    │   ├── main.py                  # Entry point
    │   ├── config.py                # Configuration
    │   ├── db.py                    # SQLAlchemy models
    │   ├── logger.py                # JSON structured logging
    │   ├── consumer.py              # RabbitMQ consumer
    │   ├── health.py                # FastAPI health endpoint
    │   ├── job_helper.py            # Job status updates
    │   └── pipeline/
    │       ├── ingestion.py         # PDF/DOCX/HTML/TXT → chunks
    │       ├── nlp.py               # Language detection
    │       ├── noun_phrases.py      # Noun phrases of a sentence
    │       ├── relation_patterns.py # Hearst patterns (en, ru, kk)
    │       ├── term_extraction.py   # Terms stage
    │       ├── lexicon.py           # Noun senses and their classes (resources/lexicon.tsv.gz)
    │       ├── word_senses.py       # Which sense a term has in these texts
    │       ├── taxonomy_builder.py  # Build stage
    │       └── taxonomy_build/      # Relations in the texts, the tree, storage
    └── tests/
        ├── test_ingestion.py
        ├── test_lexical_tree.py
        └── test_pipeline_end_to_end.py
```

## Запуск тестов

### Java API

```bash
cd api-service
mvn test
```

### Python Workers

```bash
cd worker-service
pip install -r requirements.txt
pytest tests/ -v
```

## Языковая поддержка

| Язык | NLP (spaCy) | Связи в тексте | Слов в словаре |
|------|-------------|----------------|----------------|
| English | ✅ `en_core_web_sm` | ✅ | 123 тыс. |
| Русский | ✅ `ru_core_news_sm` | ✅ | 28 тыс. |
| Қазақ | ⚠️ модели нет: стоп-слова и окончания | ⚠️ ограниченно | 12 тыс., плюс заимствования из русского |

## Лицензия

Проект разработан в рамках диссертационного исследования.

Словарь `worker-service/app/resources/lexicon.tsv.gz` собран из открытых источников (Open English WordNet, WordNet,
Open Multilingual Wordnet, Wiktionary) и распространяется по лицензии CC BY-SA 4.0:
[источники и условия](worker-service/app/resources/README.md).
# taxonomy-builder
