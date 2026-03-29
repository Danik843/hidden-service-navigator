# Hidden Service Miner

## Что это
`Hidden Service Miner` — это read-only AI-модуль для поиска будущих типовых госуслуг по обращениям граждан и бизнеса.  
Система принимает пакет обращений, обезличивает его, делит широкие темы на конкретные сценарии и отдаёт shortlist услуг в формате `API + JSON`.

Обычная локальная проверка и разработка идут нативно, без Docker.

## Что уже работает
- есть реальный код и тесты
- есть локальный AI-слой: ONNX-эмбеддинги + свой intent classifier
- есть воспроизводимый `API + JSON` сценарий для проверки
- есть дополнительный Streamlit demo layer
- есть архитектурное описание и схема

## Как запустить минимальный working element
### 1. Установить зависимости и локальную AI-модель
```powershell
python -m pip install -e .
python -m hidden_service_miner.train_intent_model
```

### 2. Поднять API в режиме `internal_readonly`
```powershell
$env:HSM_APP_MODE="internal_readonly"
$env:HSM_API_BEARER_TOKEN="demo-token"
uvicorn hidden_service_miner.api:app --host 127.0.0.1 --port 8000
```

### 3. Отправить sample batch и получить shortlist
```powershell
curl.exe -X POST "http://127.0.0.1:8000/api/v1/intake/eotinish-batch" ^
  -H "Authorization: Bearer demo-token" ^
  -F "actor=judge" ^
  -F "file=@samples/api_mwe_request.json;type=application/json"

curl.exe "http://127.0.0.1:8000/api/v1/recommendations"
```

Что должно прийти в JSON:
- `future_service_name`
- `source_theme_name`
- `intent_name`
- `split_method`
- `ai_reason`
- `prototype_titles`
- `representative_requests`
- `matched_services`

## Где архитектура
- Документ: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- Схема: [docs/architecture.svg](docs/architecture.svg)
- Краткий сценарий для проверяющих: [JUDGES.md](JUDGES.md)

## Основной API-контракт
- `POST /api/v1/intake/eotinish-batch`
- `GET /api/v1/recommendations`

`GET /api/v1/recommendations` в screening-сценарии всегда отдаёт первый непустой shortlist:
- сначала устойчивые услуги
- если их ещё нет на маленьком batch, тогда свежие сигналы

Это сделано специально для быстрой проверки минимально работающего элемента.

## Sample files
- request: [samples/api_mwe_request.json](samples/api_mwe_request.json)
- response: [samples/api_mwe_response.json](samples/api_mwe_response.json)
- sample sanitized batch: [samples/sample_sanitized_eotinish_batch.json](samples/sample_sanitized_eotinish_batch.json)

## Локальный AI-слой
- embeddings: [models/embeddings/hsm_chargram_projector.onnx](models/embeddings/hsm_chargram_projector.onnx)
- classifier: [models/intent_split/intent_classifier.joblib](models/intent_split/intent_classifier.joblib)
- metadata: [models/intent_split/intent_classifier.json](models/intent_split/intent_classifier.json)
- eval result: [models/intent_split/eval_runs/latest.json](models/intent_split/eval_runs/latest.json)

Система работает локально, без внешнего AI API.

## Структура репозитория
```text
src/hidden_service_miner/   основная логика
tests/                      unit и integration tests
samples/                    sample input, public snapshot, manifests
models/                     локальные AI-артефакты
docs/                       архитектура и схема
streamlit_app.py            дополнительный demo layer
```

## Проверка перед submission
```powershell
python -m unittest discover -s tests -v
python -m hidden_service_miner.eval_intent_model
python -c "from hidden_service_miner.pipeline import run_pipeline; run_pipeline()"
```

## Docker
Docker оставлен только как дополнительный путь для короткого smoke/demo, не как основной способ проверки.

```powershell
docker compose --profile demo up --build
```

Ручной запуск monitoring runner внутри Docker:
```powershell
docker compose run --rm monitoring-runner
```

Очистка локального docker runtime:
```powershell
powershell -ExecutionPolicy Bypass -File scripts/docker-clean.ps1
```
